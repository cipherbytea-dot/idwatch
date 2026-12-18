"""Scope store: union of CLI scopes and persisted BASE.scope.txt.

Scope rules are parsed through matcher.parse_scope so scope semantics stay
identical to ``--scope``. File entries are written atomically on TUI edits.
"""
import os
import threading

from .matcher import parse_scope, url_in_scope


class ScopeStore:
    """Thread-safe active scope list (CLI + file) with persistence."""

    def __init__(self, base_path, cli_scopes=None, warn=None):
        self.path = (base_path or "report") + ".scope.txt"
        self._lock = threading.RLock()
        self._entries = []  # [{"raw": str, "rule": ScopeRule, "source": "cli"|"file"}]
        self._warn = warn

        for raw in cli_scopes or []:
            text = str(raw).strip()
            if not text:
                raise ValueError("empty scope")
            rule = parse_scope(text)
            self._append_entry(text, rule, "cli", dedup=True)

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
        for line in lines:
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            try:
                rule = parse_scope(text)
            except ValueError as exc:
                self._emit_warn(f"ignoring invalid scope in {self.path}: {text!r} ({exc})")
                continue
            self._append_entry(text, rule, "file", dedup=dedup)

    def _emit_warn(self, message):
        if self._warn is not None:
            try:
                self._warn(message)
            except Exception:
                pass

    def _append_entry(self, raw, rule, source, dedup=True):
        if dedup:
            for entry in self._entries:
                if entry["rule"] == rule:
                    return False
        self._entries.append({"raw": raw, "rule": rule, "source": source})
        return True

    # --- read helpers ------------------------------------------------------

    def has_rules(self):
        with self._lock:
            return bool(self._entries)

    def rules_snapshot(self):
        with self._lock:
            return [entry["rule"] for entry in self._entries]

    def items(self):
        """Display list: (raw_scope, source) where source is cli or file."""
        with self._lock:
            return [(entry["raw"], entry["source"]) for entry in self._entries]

    def raw_values(self):
        with self._lock:
            return [entry["raw"] for entry in self._entries]

    def match(self, url):
        return url_in_scope(url, self.rules_snapshot())

    def match_scope(self, url):
        """Return the raw scope string that matched URL, or None."""
        with self._lock:
            entries = list(self._entries)
        for entry in entries:
            if url_in_scope(url, [entry["rule"]]):
                return entry["raw"]
        return None

    # --- edits -------------------------------------------------------------

    def add(self, raw_scope):
        """Add a scope. Returns (ok, message)."""
        text = str(raw_scope or "").strip()
        if not text:
            return False, "scope tidak boleh kosong"
        try:
            rule = parse_scope(text)
        except ValueError as exc:
            return False, f"scope tidak valid: {exc}"
        with self._lock:
            for entry in self._entries:
                if entry["rule"] == rule:
                    return False, "scope sudah ada"
            entry = {"raw": text, "rule": rule, "source": "file"}
            self._entries.append(entry)
            try:
                self._persist()
            except OSError as exc:
                self._entries.remove(entry)
                return False, f"gagal menulis {self.path}: {exc}"
            return True, "ok"

    def edit(self, index, raw_scope):
        """Edit active scope by display index. Returns (ok, message).

        Edited entries become file-sourced and are persisted to BASE.scope.txt.
        Invalid/duplicate values leave the existing entry untouched.
        """
        text = str(raw_scope or "").strip()
        if not text:
            return False, "scope tidak boleh kosong"
        try:
            rule = parse_scope(text)
        except ValueError as exc:
            return False, f"scope tidak valid: {exc}"
        with self._lock:
            if index is None or index < 0 or index >= len(self._entries):
                return False, "tidak ada scope terpilih"
            for i, entry in enumerate(self._entries):
                if i != index and entry["rule"] == rule:
                    return False, "scope sudah ada"
            old = self._entries[index]
            new = {"raw": text, "rule": rule, "source": "file"}
            self._entries[index] = new
            try:
                self._persist()
            except OSError as exc:
                self._entries[index] = old
                return False, f"gagal menulis {self.path}: {exc}"
            return True, "ok"

    def remove(self, index):
        """Remove active scope by display index. Returns (ok, message).

        CLI-sourced scopes are removed from the in-memory session only; the
        persisted file only ever contains file-sourced entries.
        """
        with self._lock:
            if index is None or index < 0 or index >= len(self._entries):
                return False, "tidak ada scope terpilih"
            entry = self._entries[index]
            was_file = entry["source"] == "file"
            self._entries.pop(index)
            if was_file:
                try:
                    self._persist()
                except OSError as exc:
                    self._entries.insert(index, entry)
                    return False, f"gagal menulis {self.path}: {exc}"
            return True, "ok"

    def _persist(self):
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        lines = [entry["raw"] for entry in self._entries if entry["source"] == "file"]
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for line in lines:
                fh.write(line + "\n")
        os.replace(tmp, self.path)
