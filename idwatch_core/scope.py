"""Scope store: union of CLI scopes and persisted BASE.scope.txt.

Allow rules are inclusive (any allow matches); deny rules exclude afterwards
(any(allow) and not any(deny)). File format: plain lines are allow, lines
prefixed with ``!`` are deny, optional ``# allow`` / ``# deny`` headers.
File entries are written atomically on TUI edits.
"""
import os
import threading

from .matcher import parse_scope, url_in_scope

SCOPE_KINDS = ("allow", "deny")


def _check_kind(kind):
    if kind not in SCOPE_KINDS:
        raise ValueError(f"unknown scope kind: {kind!r}")


class ScopeStore:
    """Thread-safe active scope lists (allow + deny) with persistence."""

    def __init__(self, base_path, cli_scopes=None, warn=None):
        self.path = (base_path or "report") + ".scope.txt"
        self._lock = threading.RLock()
        self._allow = []  # [{"raw": str, "rule": ScopeRule, "source": "cli"|"file"}]
        self._deny = []
        self._warn = warn

        for raw in cli_scopes or []:
            text = str(raw).strip()
            if not text:
                raise ValueError("empty scope")
            kind = "allow"
            if text.startswith("!"):
                text = text[1:].strip()
                kind = "deny"
                if not text:
                    raise ValueError("empty scope")
            rule = parse_scope(text)
            self._append_entry(text, rule, "cli", kind, dedup=True)

        self._load_file(dedup=True)

    # --- loading -----------------------------------------------------------

    def _load_file(self, dedup=True):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            self._emit_warn(f"cannot read {self.path}: {exc}")
            return
        mode = "allow"
        for line in lines:
            text = line.strip()
            if not text:
                continue
            if text.startswith("#"):
                marker = text[1:].strip().lower()
                if marker in ("deny", "!deny", "exclude"):
                    mode = "deny"
                elif marker in ("allow", "include"):
                    mode = "allow"
                continue
            kind = mode
            raw = text
            if raw.startswith("!"):
                raw = raw[1:].strip()
                kind = "deny"
            if not raw:
                continue
            try:
                rule = parse_scope(raw)
            except ValueError as exc:
                self._emit_warn(
                    f"ignoring invalid scope in {self.path}: {text!r} ({exc})"
                )
                continue
            self._append_entry(raw, rule, "file", kind, dedup=dedup)

    def _emit_warn(self, message):
        if self._warn is not None:
            try:
                self._warn(message)
            except Exception:
                pass

    def _list_for(self, kind):
        return self._allow if kind == "allow" else self._deny

    def _append_entry(self, raw, rule, source, kind="allow", dedup=True):
        _check_kind(kind)
        entries = self._list_for(kind)
        if dedup:
            for entry in entries:
                if entry["rule"] == rule:
                    return False
        entries.append({"raw": raw, "rule": rule, "source": source})
        return True

    # --- read helpers ------------------------------------------------------

    def has_rules(self):
        """Default deny: at least one ALLOW rule is required (deny alone = off)."""
        with self._lock:
            return bool(self._allow)

    def rules_snapshot(self):
        """Allow rules only (kept for backward compatibility)."""
        with self._lock:
            return [entry["rule"] for entry in self._allow]

    def items(self, kind=None):
        """Display list: (raw_scope, source) filtered by kind or combined."""
        with self._lock:
            if kind in SCOPE_KINDS:
                return [(e["raw"], e["source"]) for e in self._list_for(kind)]
            out = [(e["raw"], e["source"]) for e in self._allow]
            out.extend(("!" + e["raw"], e["source"]) for e in self._deny)
            return out

    def raw_values(self, kind=None):
        with self._lock:
            if kind in SCOPE_KINDS:
                return [e["raw"] for e in self._list_for(kind)]
            out = [e["raw"] for e in self._allow]
            out.extend("!" + e["raw"] for e in self._deny)
            return out

    def _matches(self, url, entries):
        return bool(entries) and url_in_scope(
            url, [entry["rule"] for entry in entries]
        )

    def match(self, url):
        with self._lock:
            allow = list(self._allow)
            deny = list(self._deny)
        if not self._matches(url, allow):
            return False
        return not self._matches(url, deny)

    def match_scope(self, url):
        """Return the raw allow scope that matched URL, or None (incl. denied)."""
        with self._lock:
            allow = list(self._allow)
            deny = list(self._deny)
        if self._matches(url, deny):
            return None
        for entry in allow:
            if url_in_scope(url, [entry["rule"]]):
                return entry["raw"]
        return None

    # --- edits -------------------------------------------------------------

    def add(self, raw_scope, kind="allow"):
        """Add a scope rule. Returns (ok, message)."""
        text = str(raw_scope or "").strip()
        if not text:
            return False, "scope tidak boleh kosong"
        if text.startswith("!"):
            text = text[1:].strip()
            kind = "deny"
            if not text:
                return False, "scope tidak boleh kosong"
        if kind not in SCOPE_KINDS:
            return False, f"jenis scope tidak valid: {kind}"
        try:
            rule = parse_scope(text)
        except ValueError as exc:
            return False, f"scope tidak valid: {exc}"
        with self._lock:
            entries = self._list_for(kind)
            for entry in entries:
                if entry["rule"] == rule:
                    return False, "scope sudah ada"
            entry = {"raw": text, "rule": rule, "source": "file"}
            entries.append(entry)
            try:
                self._persist()
            except OSError as exc:
                entries.remove(entry)
                return False, f"gagal menulis {self.path}: {exc}"
            return True, "ok"

    def edit(self, index, raw_scope, kind="allow"):
        """Edit active scope by section and display index. Returns (ok, message).

        Edited entries become file-sourced and are persisted to BASE.scope.txt.
        Invalid/duplicate values leave the existing entry untouched.
        """
        if kind not in SCOPE_KINDS:
            return False, f"jenis scope tidak valid: {kind}"
        text = str(raw_scope or "").strip()
        if not text:
            return False, "scope tidak boleh kosong"
        if text.startswith("!"):
            if kind == "allow":
                return False, "gunakan section DENY untuk aturan exclude"
            text = text[1:].strip()
            if not text:
                return False, "scope tidak boleh kosong"
        try:
            rule = parse_scope(text)
        except ValueError as exc:
            return False, f"scope tidak valid: {exc}"
        with self._lock:
            entries = self._list_for(kind)
            if index is None or index < 0 or index >= len(entries):
                return False, "tidak ada scope terpilih"
            for i, entry in enumerate(entries):
                if i != index and entry["rule"] == rule:
                    return False, "scope sudah ada"
            old = entries[index]
            new = {"raw": text, "rule": rule, "source": "file"}
            entries[index] = new
            try:
                self._persist()
            except OSError as exc:
                entries[index] = old
                return False, f"gagal menulis {self.path}: {exc}"
            return True, "ok"

    def remove(self, index, kind="allow"):
        """Remove active scope by section and display index.

        CLI-sourced scopes are removed from the in-memory session only; the
        persisted file only ever contains file-sourced entries.
        """
        if kind not in SCOPE_KINDS:
            return False, f"jenis scope tidak valid: {kind}"
        with self._lock:
            entries = self._list_for(kind)
            if index is None or index < 0 or index >= len(entries):
                return False, "tidak ada scope terpilih"
            entry = entries[index]
            was_file = entry["source"] == "file"
            entries.pop(index)
            if was_file:
                try:
                    self._persist()
                except OSError as exc:
                    entries.insert(index, entry)
                    return False, f"gagal menulis {self.path}: {exc}"
            return True, "ok"

    def _persist(self):
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        allow = [e["raw"] for e in self._allow if e["source"] == "file"]
        deny = [e["raw"] for e in self._deny if e["source"] == "file"]
        lines = list(allow)
        if deny:
            lines.append("# deny")
            lines.extend("!" + raw for raw in deny)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for line in lines:
                fh.write(line + "\n")
        os.replace(tmp, self.path)
