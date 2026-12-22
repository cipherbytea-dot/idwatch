"""Seed store: load ids.txt, --id flags, labels, and hot-reload."""
import os
import re
import threading
import time
from decimal import Decimal, InvalidOperation

# Numeric-like seeds: plain integers/decimals without leading zeros (except "0").
# Leading-zero strings stay pure string seeds so IDs like "0123" stay exact.
_NUM_RE = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")


def _parse_decimal(value):
    if not isinstance(value, str) or not _NUM_RE.match(value):
        return None
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError):
        return None


def _parse_seed_input(raw):
    """Parse ``value``, ``label=value``, or ``d=value`` (dedup-off toggle).

    Returns (value, label, dedup_off) or None when empty/invalid.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "=" in text:
        label, value = text.split("=", 1)
        label = label.strip()
        value = value.strip()
        if not value:
            return None
        if label == "d":
            if "=" in value:
                sub_label, sub_value = value.split("=", 1)
                sub_label = sub_label.strip()
                sub_value = sub_value.strip()
                if sub_label and sub_value:
                    return sub_value, sub_label, True
            return value, "seeder", True
        return value, (label or "seeder"), False
    if text.startswith("d:"):
        value = text[2:].strip()
        if value:
            return value, "seeder", True
    return text, "seeder", False


def _parse_file_line(line):
    """Parse one ids-file line, preserving legacy raw value lines.

    File lines may use ``label=value`` (persisted by TUI add) and ``d=value``
    for the dedup-off toggle. ``d:value`` is also accepted. Base64-like values
    whose post-'=' text is only padding are kept as raw values.
    """
    text = line.strip()
    if "=" in text:
        label, value = text.split("=", 1)
        label = label.strip()
        value = value.strip()
        if label == "d" and value and value.strip("="):
            if "=" in value:
                sub_label, sub_value = value.split("=", 1)
                sub_label = sub_label.strip()
                sub_value = sub_value.strip()
                if sub_label and sub_value:
                    return sub_value, sub_label, True
            return value, "seeder", True
        if label and value and value.strip("="):
            return value, label, False
    elif text.startswith("d:"):
        value = text[2:].strip()
        if value:
            return value, "seeder", True
    return text, "seeder", False


class SeedStore:
    """Holds seed value -> placeholder name mapping with internal locking."""

    def __init__(self, ids_file="ids.txt", cli_ids=None):
        self.ids_file = ids_file
        self._lock = threading.RLock()
        self.cli_labels = {}   # value -> placeholder (from --id)
        self.cli_dedup_off = set()  # values flagged dedup-off via --id d=...
        self.seeds = {}        # value -> placeholder (file + CLI combined)
        self.dedup_off = set()  # seed values that disable body dedup
        self._numeric = {}     # Decimal -> (seed_value, placeholder)
        self._sig = None

        for raw in cli_ids or []:
            self._add_cli(raw)
        self._reload(initial=True)

    def _add_cli(self, raw):
        parsed = _parse_seed_input(raw)
        if parsed is None:
            return
        value, label, dedup_off = parsed
        if label == "seeder":
            self.cli_labels.setdefault(value, "seeder")
        else:
            self.cli_labels[value] = label
        if dedup_off:
            self.cli_dedup_off.add(value)

    def _file_sig(self):
        try:
            st = os.stat(self.ids_file)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _read_file_stable(self):
        """Atomic-ish read: retry when the file changes mid-read."""
        text = ""
        for _ in range(4):
            try:
                st = os.stat(self.ids_file)
                with open(self.ids_file, "r", encoding="utf-8") as fh:
                    text = fh.read()
                st2 = os.stat(self.ids_file)
            except FileNotFoundError:
                return ""
            except (OSError, UnicodeDecodeError):
                time.sleep(0.05)
                continue
            same_size = len(text.encode("utf-8")) == st2.st_size
            same_sig = (st.st_mtime_ns, st.st_size) == (st2.st_mtime_ns, st2.st_size)
            if same_size and same_sig:
                return text
            time.sleep(0.05)
        return text

    def _reload(self, initial=False):
        with self._lock:
            old = set(self.seeds)
            text = self._read_file_stable()
            file_entries = []
            file_labels = {}
            file_dedup_off = set()
            for line in text.splitlines():
                value_line = line.strip()
                if not value_line or value_line.startswith("#"):
                    continue
                value, label, dedup_off = _parse_file_line(value_line)
                if value in file_labels:
                    if dedup_off:
                        file_dedup_off.add(value)
                    continue
                file_labels[value] = label
                if dedup_off:
                    file_dedup_off.add(value)
                file_entries.append((value, label))

            combined = {}
            for value, label in file_entries:
                combined[value] = label
            for value, label in self.cli_labels.items():
                combined[value] = label
            dedup_off = set(file_dedup_off) | set(self.cli_dedup_off)

            self.seeds = combined
            self.dedup_off = dedup_off
            self._rebuild_numeric()
            self._sig = self._file_sig()

            if not initial:
                added = sorted(set(combined) - old)
                removed = sorted(old - set(combined))
                if added:
                    print(f"[seeds] added: {', '.join(added)}", flush=True)
                if removed:
                    print(f"[seeds] removed: {', '.join(removed)}", flush=True)

    def _rebuild_numeric(self):
        numeric = {}
        for value, placeholder in self.seeds.items():
            num = _parse_decimal(value)
            if num is not None:
                numeric[num] = (value, placeholder)
        self._numeric = numeric

    def refresh(self):
        """Hot-reload ids.txt if mtime or size changed."""
        with self._lock:
            sig = self._file_sig()
            if sig != self._sig:
                self._reload(initial=False)
                return True
            return False

    def snapshot(self):
        """Return a copy of value -> placeholder mapping."""
        with self._lock:
            return dict(self.seeds)

    # --- TUI editing -------------------------------------------------------

    def add_seed(self, raw):
        """Add a seed from the TUI (memory + append to ids file).

        Returns (added, kind, detail):
        - (True, "added", value) on success
        - (False, "duplicate", "seed sudah ada, tidak ditambah")
        - (False, "invalid", message) / (False, "error", message)
        """
        with self._lock:
            self.refresh()
            parsed = _parse_seed_input(raw)
            if parsed is None:
                return False, "invalid", "seed tidak valid"
            value, label, dedup_off = parsed
            if value in self.seeds:
                # Allow upgrading an existing seed to dedup-off via d=value.
                if not (dedup_off and value not in self.dedup_off):
                    return False, "duplicate", "seed sudah ada, tidak ditambah"

            if dedup_off:
                line = (
                    f"d={value}" if label == "seeder"
                    else f"d={label}={value}"
                )
            else:
                line = value if label == "seeder" else f"{label}={value}"
            try:
                parent = os.path.dirname(os.path.abspath(self.ids_file))
                if parent:
                    os.makedirs(parent, exist_ok=True)
                needs_newline = False
                if os.path.exists(self.ids_file) and os.path.getsize(self.ids_file) > 0:
                    with open(self.ids_file, "rb") as fh:
                        fh.seek(-1, os.SEEK_END)
                        needs_newline = fh.read(1) != b"\n"
                with open(self.ids_file, "ab") as fh:
                    if needs_newline:
                        fh.write(b"\n")
                    fh.write((line + "\n").encode("utf-8"))
                self._reload(initial=True)
            except (OSError, UnicodeError) as exc:
                return False, "error", f"gagal menulis {self.ids_file}: {exc}"
            return True, "added", value

    # --- matching helpers ---

    def is_dedup_off(self, value):
        """True when the seed value was declared with the dedup-off toggle."""
        with self._lock:
            return value in self.dedup_off

    def match_str(self, value):
        """Exact whole-value string match (path segment / query value)."""
        with self._lock:
            return self.seeds.get(value)

    def match_json_string(self, value):
        """Exact string match; numeric-like seeds also match numerically."""
        with self._lock:
            placeholder = self.seeds.get(value)
            if placeholder is not None:
                return value, placeholder
            num = _parse_decimal(value)
            if num is not None:
                hit = self._numeric.get(num)
                if hit is not None:
                    return hit
            return None

    def match_json_number(self, value):
        """Number leaf match. Booleans never reach here (guarded by caller)."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            return None
        try:
            num = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
        with self._lock:
            return self._numeric.get(num)
