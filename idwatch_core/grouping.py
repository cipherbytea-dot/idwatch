"""Grouping, tagging, priority ordering, sample IDs, and coverage view."""
import hashlib
import json
from dataclasses import dataclass, field

WRITE_METHODS = {"DELETE", "PUT", "PATCH"}


def impact_priority(method):
    """Report ordering only (never a filter):
    DELETE/PUT/PATCH > POST > GET/HEAD > everything else."""
    m = (method or "").upper()
    if m in WRITE_METHODS:
        return 0
    if m == "POST":
        return 1
    if m in ("GET", "HEAD"):
        return 2
    return 3


def normalize_template(template):
    """Canonical path template: collapse duplicate slashes, strip trailing slash."""
    text = (template or "/")
    while "//" in text:
        text = text.replace("//", "/")
    if text.startswith("/") is False and text:
        text = "/" + text
    if len(text) > 1:
        text = text.rstrip("/")
    return text or "/"


def body_hash_of(body):
    """Stable short hash of a JSON body; empty for non-JSON/empty bodies.

    Canonical JSON (sorted keys, compact separators) means formatting-only
    differences collapse into the same group, while different payloads split.
    """
    if not isinstance(body, str) or not body.strip():
        return ""
    try:
        data = json.loads(body)
    except (ValueError, TypeError, RecursionError):
        return ""
    try:
        canonical = json.dumps(
            data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    except (TypeError, ValueError):
        canonical = body
    return hashlib.sha256(
        canonical.encode("utf-8", "ignore")
    ).hexdigest()[:12]


def make_group_key(method, template, body_keys, query_keys=(), body_hash=""):
    """Canonical group key:
    (METHOD, normalized path, sorted body_keys, sorted query_keys[, body_hash]).

    body_hash is only appended for dedup-off candidates so existing keys stay
    4-tuples and normal traffic keeps its historical dedup behavior.
    """
    key = (
        (method or "").upper(),
        normalize_template(template),
        tuple(sorted(body_keys or ())),
        tuple(sorted(query_keys or ())),
    )
    if body_hash:
        return key + (body_hash,)
    return key


@dataclass
class Group:
    method: str
    template: str
    body_keys: tuple
    query_keys: tuple = ()
    id_location: str = ""
    matched_seed: str = ""
    body_template: str = ""
    example_body: str = ""
    sample_ids: list = field(default_factory=list)
    example_url: str = ""
    http_status: object = ""
    resp_len: object = ""
    hits: int = 0
    status: str = "TODO"        # worklist tracking status (sidecar)
    notes: str = ""
    tags: set = field(default_factory=set)
    source: str = ""
    first_seen: str = ""
    last_seen: str = ""
    body_hash: str = ""
    _locations: set = field(default_factory=set)
    _seeds: set = field(default_factory=set)


class GroupingState:
    """Collects matched events into unique worklist candidates keyed by
    (METHOD, normalized path_template, sorted body_keys, sorted query_keys)."""

    def __init__(self):
        self.groups = {}
        # seed -> {group_key: hits} (unique endpoints per seed)
        self.coverage = {}

    def add_event(self, *, timestamp, method, url, http_status, resp_len, source,
                  template, locations, matched_seeds, body_keys,
                  body_template, example_body, tags, query_keys=(),
                  dedup_off=False):
        keys = tuple(sorted(body_keys or ()))
        qkeys = tuple(sorted(query_keys or ()))
        method_up = (method or "").upper()
        template_norm = normalize_template(template)
        body_hash = body_hash_of(example_body) if dedup_off else ""
        key = make_group_key(
            method_up, template_norm, keys, qkeys, body_hash=body_hash
        )
        group = self.groups.get(key)
        if group is None:
            group = Group(
                method=method_up,
                template=template_norm,
                body_keys=keys,
                query_keys=qkeys,
                body_hash=body_hash,
            )
            self.groups[key] = group

        group.hits += 1
        if not group.first_seen:
            group.first_seen = timestamp
        group.last_seen = timestamp
        group.http_status = http_status
        group.resp_len = resp_len
        group.source = source

        if example_body:
            # Keep example_url and example_body from the same real event.
            group.example_url = url
            group.example_body = example_body
            if body_template:
                group.body_template = body_template
        elif not group.example_url:
            group.example_url = url

        group._locations.update(locations)
        group._seeds.update(matched_seeds)
        for seed in sorted(matched_seeds):
            if seed not in group.sample_ids and len(group.sample_ids) < 10:
                group.sample_ids.append(seed)
        group.tags.update(tags)
        group.tags.add("BOLA-candidate")

        if len(group._locations) > 1:
            group.id_location = "mixed"
        elif group._locations:
            group.id_location = next(iter(group._locations))
        group.matched_seed = ";".join(sorted(group._seeds))

        for seed in matched_seeds:
            endpoints = self.coverage.setdefault(seed, {})
            endpoints[key] = endpoints.get(key, 0) + 1

        return group

    def sorted_groups(self):
        return sorted(
            self.groups.values(),
            key=lambda g: (impact_priority(g.method), g.method, g.template,
                           g.body_keys, g.query_keys,
                           getattr(g, "body_hash", "")),
        )

    def coverage_rows(self):
        # Coverage is per unique seed endpoint: body-hash variants of one
        # dedup-off endpoint collapse back to a single coverage row.
        aggregated = {}
        for seed in sorted(self.coverage):
            for key in sorted(self.coverage[seed]):
                method, template, _body_keys, query_keys = key[:4]
                marker = (seed, method, template, query_keys)
                aggregated[marker] = (
                    aggregated.get(marker, 0) + self.coverage[seed][key]
                )
        rows = []
        for marker in sorted(aggregated):
            seed, method, template, query_keys = marker
            rows.append([
                seed, method, template, ";".join(query_keys),
                aggregated[marker],
            ])
        return rows
