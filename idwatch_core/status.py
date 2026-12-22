"""Persistent per-candidate status/notes sidecar (BASE.status.csv).

This is user-authored data (not traffic/report), so it is written immediately
whenever a status or note changes, and merged into worklist reports on
export/regeneration and on every TUI load (live & viewer).
"""
import csv
import os

from .grouping import normalize_template
from .utils import now_iso

# Canonical display/cycle order: TODO (top) -> VULN -> SAFE (bottom).
# Used for validation, the `x` cycle, table section headers, and counters.
STATUS_VALUES = ("TODO", "VULN", "SAFE")
STATUS_FIELDS = ["group_key", "status", "notes", "updated_at"]


def group_key_of(group):
    """Readable group key tuple:
    (method, template, body_keys, query_keys[, body_hash])."""
    base = (
        (group.method or "").upper(),
        group.template or "",
        tuple(sorted(group.body_keys or ())),
        tuple(sorted(getattr(group, "query_keys", ()) or ())),
    )
    body_hash = getattr(group, "body_hash", "") or ""
    if body_hash:
        return base + (body_hash,)
    return base


def key_string(group_key):
    """Format a group key tuple as `METHOD|path_template|body_keys|query_keys`.

    Dedup-off groups append `|body_hash` so statuses stay independent per body.
    """
    method, template, body_keys, query_keys = group_key[:4]
    parts = [
        method or "",
        template or "",
        ";".join(body_keys or ()),
        ";".join(query_keys or ()),
    ]
    if len(group_key) > 4 and group_key[4]:
        parts.append(group_key[4])
    return "|".join(parts)


class StatusStore:
    """Read/write BASE.status.csv; entries keyed by readable group_key."""

    def __init__(self, path):
        self.path = path
        self.entries = {}
        self.load()

    def load(self):
        self.entries = {}
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    key = (row.get("group_key") or "").strip()
                    if not key:
                        continue
                    status = (row.get("status") or "TODO").strip().upper()
                    if status not in STATUS_VALUES:
                        status = "TODO"
                    self.entries[key] = {
                        "status": status,
                        "notes": row.get("notes") or "",
                        "updated_at": row.get("updated_at") or "",
                    }
        except (OSError, csv.Error, UnicodeDecodeError):
            self.entries = {}

    def save(self):
        parent = os.path.dirname(os.path.abspath(self.path))
        try:
            os.makedirs(parent, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=STATUS_FIELDS)
                writer.writeheader()
                for key in sorted(self.entries):
                    entry = self.entries[key]
                    writer.writerow({
                        "group_key": key,
                        "status": entry["status"],
                        "notes": entry["notes"],
                        "updated_at": entry["updated_at"],
                    })
            os.replace(tmp, self.path)
        except OSError:
            pass

    def get(self, key):
        return self.entries.get(key)

    def get_for(self, group):
        return self.entries.get(key_string(group_key_of(group)))

    def set_for(self, group, status=None, notes=None):
        """Update one group and persist immediately."""
        key = key_string(group_key_of(group))
        entry = self.entries.setdefault(
            key, {"status": "TODO", "notes": "", "updated_at": ""}
        )
        if status is not None:
            status = status.strip().upper()
            entry["status"] = status if status in STATUS_VALUES else "TODO"
        if notes is not None:
            entry["notes"] = notes
        entry["updated_at"] = now_iso()
        self.save()
        return entry

    def merge_into_groups(self, groups):
        """Apply persisted status/notes to Group objects (default TODO)."""
        for group in groups:
            entry = self.get_for(group)
            if entry:
                group.status = entry["status"]
                group.notes = entry["notes"]
            else:
                group.status = "TODO"
                group.notes = ""


FINDINGS_STATUS_FIELDS = ["group_key", "checked", "updated_at"]


def keys_of(value):
    """Parse stored key lists (CSV `a;b`, JSON list, tuple) into sorted tuple."""
    if value is None:
        return ()
    if isinstance(value, (list, tuple, set)):
        parts = [str(item).strip() for item in value]
    else:
        parts = [part.strip() for part in str(value).split(";")]
    return tuple(sorted(part for part in parts if part))


def finding_key_of(finding):
    """Stable key shared with worklist grouping: METHOD|template|body|query."""
    return key_string((
        str(finding.get("method") or "").upper(),
        normalize_template(str(finding.get("template") or "")),
        keys_of(finding.get("body_keys")),
        keys_of(finding.get("query_keys")),
    ))


def _parse_checked(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {
        "1", "true", "yes", "y", "checked", "\u2713",
    }


class FindingsStatusStore:
    """Read/write findings.status.csv (Compare screen checked marks)."""

    def __init__(self, path):
        self.path = path
        self.entries = {}
        self.load()

    def load(self):
        entries = {}
        if not self.path or not os.path.exists(self.path):
            self.entries = entries
            return
        try:
            with open(self.path, "r", newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    key = (row.get("group_key") or "").strip()
                    if not key:
                        continue
                    entries[key] = {
                        "checked": _parse_checked(row.get("checked")),
                        "updated_at": row.get("updated_at") or "",
                    }
        except (OSError, csv.Error, UnicodeDecodeError):
            entries = {}
        self.entries = entries

    def save(self):
        parent = os.path.dirname(os.path.abspath(self.path))
        try:
            os.makedirs(parent, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=FINDINGS_STATUS_FIELDS)
                writer.writeheader()
                for key in sorted(self.entries):
                    entry = self.entries[key]
                    writer.writerow({
                        "group_key": key,
                        "checked": "true" if entry["checked"] else "false",
                        "updated_at": entry["updated_at"],
                    })
            os.replace(tmp, self.path)
        except OSError:
            pass

    def is_checked(self, key):
        entry = self.entries.get(key)
        return bool(entry and entry["checked"])

    def set_checked(self, key, checked):
        entry = self.entries.setdefault(
            key, {"checked": False, "updated_at": ""}
        )
        entry["checked"] = bool(checked)
        entry["updated_at"] = now_iso()
        self.save()
        return entry
