"""Filter, sort, and formatting helpers for the TUI (pure functions)."""
from ..status import STATUS_VALUES

SORT_MODES = ["method-grouped", "priority", "hits", "method", "path"]
TAG_MODES = ["all", "MT", "BULK"]
METHOD_MODES = ["all", "DELETE", "PUT", "PATCH", "POST", "GET"]
# Fixed method-group order in the default Endpoints view.
METHOD_ORDER = ["DELETE", "PUT", "PATCH", "POST", "GET", "HEAD"]

_PRIORITY = {
    "DELETE": 0, "PUT": 0, "PATCH": 0,
    "POST": 1,
    "GET": 2, "HEAD": 2,
}


def priority(method):
    return _PRIORITY.get((method or "").upper(), 3)


def method_rank(method):
    m = (method or "").upper()
    try:
        return METHOD_ORDER.index(m)
    except ValueError:
        return len(METHOD_ORDER)


def next_status(current):
    try:
        idx = STATUS_VALUES.index((current or "TODO").upper())
    except ValueError:
        return STATUS_VALUES[0]
    return STATUS_VALUES[(idx + 1) % len(STATUS_VALUES)]


def template_matches_prefix(template, prefix):
    """Segment-boundary path prefix match for sitemap -> endpoints filter."""
    if not prefix:
        return True
    p = str(prefix).strip()
    if not p or p == "/":
        return True
    if len(p) > 1:
        p = p.rstrip("/")
    t = template or "/"
    if len(t) > 1:
        t = t.rstrip("/")
    return t == p or t.startswith(p + "/")


def sort_groups(groups, mode):
    """Sort groups by the active mode. Default groups by fixed method order,
    then alphabetical path inside each method group."""
    mode = mode or "method-grouped"
    if mode == "method-grouped":
        return sorted(
            groups,
            key=lambda g: (method_rank(g.method), (g.template or "").lower(),
                           g.template or "", g.method or ""),
        )
    if mode == "hits":
        return sorted(groups, key=lambda g: (-g.hits, priority(g.method), g.template))
    if mode == "method":
        return sorted(groups, key=lambda g: ((g.method or ""), g.template or ""))
    if mode in ("path", "template"):
        return sorted(groups, key=lambda g: (g.template or "", g.method or ""))
    return sorted(groups, key=lambda g: (priority(g.method), g.method or "", g.template or ""))


def group_matches_text(group, text):
    if not text:
        return True
    needle = text.lower()
    haystack = " ".join([
        group.method or "",
        group.template or "",
        group.matched_seed or "",
        " ".join(sorted(getattr(group, "query_keys", ()) or ())),
        " ".join(sorted(group.body_keys or ())),
        group.notes or "",
        " ".join(sorted(group.tags or ())),
    ]).lower()
    return needle in haystack


def group_matches_tag(group, tag_mode):
    if tag_mode in (None, "", "all"):
        return True
    tags = group.tags or set()
    if tag_mode == "MT":
        return "mismatch-test" in tags
    if tag_mode == "BULK":
        return "bulk" in tags
    return True


def group_matches_method(group, method_mode):
    if method_mode in (None, "", "all"):
        return True
    return (group.method or "").upper() == method_mode.upper()


def group_matches_status(group, status_mode):
    if status_mode in (None, "", "all"):
        return True
    return (getattr(group, "status", "TODO") or "TODO").upper() == status_mode.upper()


def filter_groups(groups, text="", tag_mode="all", method_mode="all", status_mode="all"):
    return [
        g for g in groups
        if group_matches_text(g, text)
        and group_matches_tag(g, tag_mode)
        and group_matches_method(g, method_mode)
        and group_matches_status(g, status_mode)
    ]


def next_value(values, current):
    try:
        idx = values.index(current)
    except ValueError:
        return values[0]
    return values[(idx + 1) % len(values)]


def format_coverage(seed, items):
    """Copy-friendly coverage block for one seed (no tag badges)."""
    lines = [f"Seed: {seed} ({len(items)} endpoints)"]
    for method, template, _tags in items:
        lines.append(f"  {method:<6} {template}")
    return "\n".join(lines)


def format_event(event):
    """Copy-friendly one-line event representation."""
    result = "match" if event.get("matched") else (event.get("reason") or "skip")
    return (
        f"{event.get('timestamp', '')} {event.get('method', ''):<6} "
        f"{event.get('template', '')} seed={event.get('seed', '') or '-'} "
        f"http_status={event.get('http_status', '')} result={result}"
    )
