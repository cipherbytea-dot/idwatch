"""Persistent per-candidate status/notes sidecar (BASE.status.csv).

This is user-authored data (not traffic/report), so it is written immediately
whenever a status or note changes, and merged into worklist reports on
export/regeneration and on every TUI load (live & viewer).
"""
import csv
import os

from .utils import now_iso

# Canonical display/cycle order: TODO (top) -> VULN -> SAFE -> TESTED -> SKIP (bottom).
# Used for validation, the `x` cycle, table section headers, and counters.
STATUS_VALUES = ("TODO", "VULN", "SAFE", "TESTED", "SKIP")
STATUS_FIELDS = ["group_key", "status", "notes", "updated_at"]


def group_key_of(group):
    """Readable group key tuple: (method, template, body_keys, query_keys)."""
    return (
        (group.method or "").upper(),
        group.template or "",
        tuple(sorted(group.body_keys or ())),
        tuple(sorted(getattr(group, "query_keys", ()) or ())),
    )


def key_string(group_key):
    """Format a group key tuple as `METHOD|path_template|body_keys|query_keys`."""
    method, template, body_keys, query_keys = group_key
    return "|".join([
        method or "",
        template or "",
        ";".join(body_keys or ()),
        ";".join(query_keys or ()),
    ])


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
