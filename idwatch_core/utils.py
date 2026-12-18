"""Shared constants and tiny helpers."""
import json
import re
from datetime import datetime, timezone

MAX_BODY_DEFAULT = 65536
MAX_JSON_DEPTH = 20
# Keep cells safely below the XLSX per-cell limit (32767) and CSV-friendly.
MAX_CELL_CHARS = 32000

_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def truncate(text, limit=MAX_CELL_CHARS):
    """Cut long text, marking truncation; None becomes empty string."""
    if text is None:
        return ""
    s = str(text)
    if len(s) <= limit:
        return s
    suffix = "...[truncated]"
    return s[: max(0, limit - len(suffix))] + suffix


def clean_cell(value):
    """Make a value safe for CSV and XLSX cells (strip illegal control chars)."""
    if value is None:
        return ""
    return _ILLEGAL_XML.sub("", str(value))


def safe_json_loads(text):
    """Return (data, True) on success, (None, False) on malformed JSON."""
    try:
        return json.loads(text), True
    except (ValueError, TypeError, RecursionError):
        return None, False


def now_iso():
    """Current UTC time in ISO-8601 Z form."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
