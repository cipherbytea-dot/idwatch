"""CSV/XLSX writers: live append events.csv and grouped worklist report."""
import csv
import os
import re
import sys
from urllib.parse import unquote, urlsplit

from .grouping import make_group_key
from .sitemap import SITEMAP_FIELDS, build_tree, flatten_rows
from .utils import clean_cell, truncate

EVENTS_FIELDS = [
    "timestamp", "method", "url", "http_status", "resp_len",
    "resp_content_type", "resp_body", "source", "content_type",
    "id_location", "locations", "template", "matched_seed", "body_keys",
    "query_keys", "body_template", "example_body", "tags",
]

GROUPED_FIELDS = [
    "method", "template", "id_location", "matched_seed", "body_keys",
    "query_keys", "body_template", "example_body", "sample_ids", "example_url",
    "http_status", "resp_len", "hits", "status", "notes", "tags", "source",
    "first_seen", "last_seen",
]

COVERAGE_FIELDS = ["seed", "method", "template", "query_keys", "hits"]


class EventWriter:
    """Append-only BASE.events.csv, flushed per row (crash-safe)."""

    def __init__(self, base, max_resp_body=65536):
        self.path = base + ".events.csv"
        self._max_resp_body = max(0, int(max_resp_body or 0))
        parent = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(parent, exist_ok=True)
        need_header = not os.path.exists(self.path) or os.path.getsize(self.path) == 0
        self._fh = open(self.path, "a", newline="", encoding="utf-8")
        self._writer = csv.writer(self._fh)
        if need_header:
            self._writer.writerow(EVENTS_FIELDS)
            self._flush()

    def _flush(self):
        self._fh.flush()
        try:
            os.fsync(self._fh.fileno())
        except OSError:
            pass

    def append(self, row):
        values = []
        for field in EVENTS_FIELDS:
            value = row.get(field, "")
            if field == "resp_body" and isinstance(value, str) and self._max_resp_body:
                value = truncate(value, self._max_resp_body)
            values.append(clean_cell(value))
        self._writer.writerow(values)
        self._flush()

    def close(self):
        try:
            self._flush()
            self._fh.close()
        except Exception:
            pass


def read_events(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------------------
# Per-scope raw HTTP request archive (only matched events that pass TUI filters)
# ---------------------------------------------------------------------------

def _slug(text):
    value = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return value or "scope"


def _scope_identity(raw):
    """Return (file_base, host_prefix) for a raw scope value.

    URL prefix scope https://vercel.com/api/v1 -> base "v1".
    Domain-only scope vercel.com -> base "vercel_com".
    """
    text = (raw or "").strip()
    if "://" in text:
        try:
            parts = urlsplit(text)
        except ValueError:
            parts = None
        if parts is not None:
            host = (parts.hostname or "").lower()
            path = unquote(parts.path or "/")
            segments = [seg for seg in path.split("/") if seg]
            host_slug = _slug(host)
            if segments:
                base = _slug(segments[-1])
                return base, host_slug
            return host_slug or "scope", host_slug
    return _slug(text), _slug(text)


def build_raw_request(event):
    """Return the complete raw HTTP request for a matched event.

    Prefers `raw_request` from IdMirror (request line + headers + body).
    Falls back to reconstructing a minimal request for older extensions.
    """
    raw = event.get("raw_request")
    if isinstance(raw, str) and raw.strip():
        return raw

    method = str(event.get("method") or "GET").strip() or "GET"
    url = str(event.get("url") or "")
    try:
        parts = urlsplit(url)
    except ValueError:
        parts = None
    target = "/"
    host = ""
    if parts is not None:
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        host = parts.netloc
    lines = [f"{method} {target} HTTP/1.1"]
    if host:
        lines.append(f"Host: {host}")
    content_type = event.get("content_type")
    if isinstance(content_type, str) and content_type:
        lines.append(f"Content-Type: {content_type}")
    body = event.get("body")
    lines.append("")
    if isinstance(body, str) and body:
        lines.append(body)
    return "\n".join(lines)


def split_raw_request(raw_text):
    """Split a raw HTTP request into (content_type, body).

    The blank line after the headers is the separator. Both CRLF (IdMirror)
    and LF (fallback reconstruction) are accepted. Returns ("", None) when the
    text is missing or has no body.
    """
    if not isinstance(raw_text, str) or not raw_text:
        return "", None
    parts = re.split(r"\r?\n\r?\n", raw_text, maxsplit=1)
    head = parts[0]
    body = parts[1] if len(parts) > 1 and parts[1] else None
    content_type = ""
    for line in re.split(r"\r?\n", head):
        if line.lower().startswith("content-type:"):
            content_type = line.split(":", 1)[1].strip()
            break
    return content_type, body


def split_raw_request_body(raw_text):
    """Body of a raw HTTP request, or None when absent."""
    return split_raw_request(raw_text)[1]


def split_raw_response(text):
    """Split mirrored response text into (content_type, body)."""
    if not isinstance(text, str) or not text:
        return "", ""
    parts = re.split(r"\r?\n\r?\n", text, maxsplit=1)
    head = parts[0]
    body = parts[1] if len(parts) > 1 else ""
    content_type = ""
    for line in re.split(r"\r?\n", head):
        if line.lower().startswith("content-type:"):
            content_type = line.split(":", 1)[1].strip()
            break
    return content_type, body



class RequestWriter:
    """Append full HTTP requests per scope under BASE.bodies/<scope>.txt.

    Each entry is one complete raw HTTP request followed by a `---` delimiter
    on its own line. Only matched events (scope + seed + resp_len >=
    configured minimum GET length, default 700, and other ingest filters)
    are written.
    """

    def __init__(self, base):
        self.dir = (base or "report") + ".bodies"
        self._names = {}   # raw scope -> file basename
        self._used = {}    # basename -> raw scope

    def _name_for(self, scope_raw):
        cached = self._names.get(scope_raw)
        if cached:
            return cached
        base_name, host_slug = _scope_identity(scope_raw)
        name = base_name
        if name in self._used and self._used[name] != scope_raw:
            candidate = f"{host_slug}_{base_name}" if host_slug else base_name
            name = candidate
            counter = 2
            while name in self._used and self._used[name] != scope_raw:
                name = f"{candidate}_{counter}"
                counter += 1
        self._names[scope_raw] = name
        self._used[name] = scope_raw
        return name

    def write(self, scope_raw, event):
        raw_request = build_raw_request(event)
        if not raw_request:
            return None
        name = self._name_for(str(scope_raw or ""))
        os.makedirs(self.dir, exist_ok=True)
        path = os.path.join(self.dir, name + ".txt")
        parts = [raw_request.rstrip("\r\n")]
        resp_body = event.get("resp_body")
        if isinstance(resp_body, str):
            # Response is stored after the raw request, separated by a marker
            # that cannot be confused with the `---` entry delimiter.
            parts.append("--- RESPONSE ---")
            resp_ctype = event.get("resp_content_type")
            if isinstance(resp_ctype, str) and resp_ctype:
                parts.append(f"Content-Type: {resp_ctype}")
            parts.append("")
            if resp_body:
                parts.append(resp_body)
        entry = "\n".join(parts).rstrip("\n") + "\n---\n"
        with open(path, "a", encoding="utf-8", errors="replace", newline="\n") as fh:
            fh.write(entry)
            fh.flush()
        return path


def group_row(group):
    return [
        group.method,
        group.template,
        group.id_location,
        group.matched_seed,
        ";".join(group.body_keys),
        ";".join(getattr(group, "query_keys", ()) or ()),
        truncate(group.body_template),
        truncate(group.example_body),
        ";".join(group.sample_ids[:10]),
        group.example_url,
        group.http_status,
        group.resp_len,
        group.hits,
        getattr(group, "status", "TODO") or "TODO",
        getattr(group, "notes", ""),
        ";".join(sorted(group.tags)),
        group.source,
        group.first_seen,
        group.last_seen,
    ]


def _dedup_groups(groups):
    """Defensive worklist dedup: exactly one row per unique candidate."""
    unique = {}
    order = []
    for group in groups:
        key = make_group_key(
            group.method, group.template, group.body_keys,
            getattr(group, "query_keys", ()) or (),
            body_hash=getattr(group, "body_hash", "") or "",
        )
        existing = unique.get(key)
        if existing is None:
            unique[key] = group
            order.append(key)
            continue
        # Merge duplicate group objects without losing hits/samples.
        existing.hits += group.hits
        for seed in group.sample_ids:
            if seed not in existing.sample_ids and len(existing.sample_ids) < 10:
                existing.sample_ids.append(seed)
        existing._seeds.update(group._seeds)
        existing.matched_seed = ";".join(sorted(existing._seeds))
        existing.tags.update(group.tags)
        if group.last_seen and (not existing.last_seen or group.last_seen > existing.last_seen):
            existing.last_seen = group.last_seen
    return [unique[key] for key in order]


def write_sitemap_csv(path, rows):
    """Write BASE.sitemap.csv (one row per structural sitemap node)."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(SITEMAP_FIELDS)
        for row in rows:
            writer.writerow([clean_cell(row.get(f, "")) for f in SITEMAP_FIELDS])


def write_grouped(base, groups, coverage_rows, status_store=None):
    """Write BASE.csv always; BASE.xlsx when openpyxl is available."""
    parent = os.path.dirname(os.path.abspath(base + ".csv"))
    os.makedirs(parent, exist_ok=True)

    groups = _dedup_groups(groups)
    if status_store is not None:
        status_store.merge_into_groups(groups)

    csv_path = base + ".csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(GROUPED_FIELDS)
        for group in groups:
            writer.writerow([clean_cell(v) for v in group_row(group)])

    sitemap_rows = flatten_rows(build_tree(groups))
    write_sitemap_csv(base + ".sitemap.csv", sitemap_rows)
    write_xlsx(base + ".xlsx", groups, coverage_rows, sitemap_rows=sitemap_rows)
    return csv_path


def write_xlsx(path, groups, coverage_rows, sitemap_rows=None):
    try:
        from openpyxl import Workbook
    except ImportError:
        print(
            f"[warn] openpyxl not installed; XLSX not written ({path}). CSV is still available.",
            file=sys.stderr,
        )
        return False

    workbook = Workbook()
    endpoints = workbook.active
    endpoints.title = "endpoints"
    endpoints.append(GROUPED_FIELDS)
    for group in groups:
        endpoints.append([clean_cell(v) for v in group_row(group)])

    coverage = workbook.create_sheet("coverage")
    coverage.append(COVERAGE_FIELDS)
    for row in coverage_rows:
        coverage.append([clean_cell(v) for v in row])

    sitemap_sheet = workbook.create_sheet("sitemap")
    sitemap_sheet.append(SITEMAP_FIELDS)
    for row in (sitemap_rows or []):
        sitemap_sheet.append([clean_cell(row.get(f, "")) for f in SITEMAP_FIELDS])

    workbook.save(path)
    return True
