"""CSV/XLSX writers: live append events.csv and grouped worklist report."""
import csv
import os
import sys

from .grouping import make_group_key
from .sitemap import SITEMAP_FIELDS, build_tree, flatten_rows
from .utils import clean_cell, truncate

EVENTS_FIELDS = [
    "timestamp", "method", "url", "http_status", "resp_len", "source",
    "content_type", "id_location", "locations", "template",
    "matched_seed", "body_keys", "query_keys", "body_template",
    "example_body", "tags",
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

    def __init__(self, base):
        self.path = base + ".events.csv"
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
        self._writer.writerow([clean_cell(row.get(f, "")) for f in EVENTS_FIELDS])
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
