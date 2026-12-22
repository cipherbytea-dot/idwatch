"""Build a candidate-only Sitemap tree from worklist groups.

The tree is derived purely from worklist rows (grouping + merged status):
host -> path segments -> full template leaf -> method rows. No traffic is
recorded here and no new sidecar is required.
"""
from dataclasses import dataclass, field
from urllib.parse import urlsplit

STATUS_KEYS = ("todo", "tested", "vuln", "safe", "skip")
SITEMAP_FIELDS = [
    "node", "depth", "methods", "endpoints",
    "todo", "tested", "vuln", "safe", "skip",
]


def _blank_counts():
    counts = {"endpoints": 0}
    for key in STATUS_KEYS:
        counts[key] = 0
    return counts


@dataclass
class SitemapNode:
    kind: str                    # host | segment | template | method
    label: str
    depth: int
    path_prefix: str = ""
    template: str = ""
    methods: list = field(default_factory=list)
    counts: dict = field(default_factory=_blank_counts)
    children: list = field(default_factory=list)
    method: str = ""
    status: str = ""
    key: tuple = ()


def _host_of(group):
    url = getattr(group, "example_url", "") or ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "-"
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    if host and port:
        host = f"{host}:{port}"
    if not host:
        host = (parts.netloc or "").lower()
    return host or "-"


def _status_of(group):
    status = (getattr(group, "status", "TODO") or "TODO").upper()
    key = status.lower()
    if key not in STATUS_KEYS:
        return "TODO"
    return status


def _sort_children(node):
    node.children.sort(
        key=lambda n: (n.label.lower(), n.label, n.method, repr(n.key))
    )
    for child in node.children:
        _sort_children(child)


def _rollup(node):
    if node.kind == "method":
        return node.counts
    totals = _blank_counts()
    for child in node.children:
        child_counts = _rollup(child)
        for key in totals:
            totals[key] += child_counts.get(key, 0)
    # Leaf methods are unique methods under this template.
    if node.kind == "template":
        node.methods = sorted({child.method for child in node.children if child.method})
    node.counts = totals
    return totals


def build_tree(groups):
    """Return sorted list of host root SitemapNode objects."""
    hosts = {}  # host -> SitemapNode
    segments = {}  # (host, prefix) -> SitemapNode
    templates = {}  # (host, template) -> SitemapNode

    for group in groups:
        host = _host_of(group)
        host_node = hosts.get(host)
        if host_node is None:
            host_node = SitemapNode(
                kind="host", label=host, depth=0, path_prefix="",
                key=("host", host),
            )
            hosts[host] = host_node

        template = (getattr(group, "template", "") or "/").strip() or "/"
        if not template.startswith("/"):
            template = "/" + template
        segments_list = [seg for seg in template.split("/") if seg]

        parent = host_node
        prefix = ""
        # All but the final segment become directory/segment nodes.
        for seg in segments_list[:-1]:
            prefix += "/" + seg
            seg_key = (host, prefix)
            seg_node = segments.get(seg_key)
            if seg_node is None:
                seg_node = SitemapNode(
                    kind="segment", label="/" + seg, depth=parent.depth + 1,
                    path_prefix=prefix, key=("segment", host, prefix),
                )
                segments[seg_key] = seg_node
                parent.children.append(seg_node)
            parent = seg_node

        leaf_key = (host, template)
        leaf = templates.get(leaf_key)
        if leaf is None:
            leaf = SitemapNode(
                kind="template", label=template, depth=parent.depth + 1,
                path_prefix=template, template=template,
                key=("template", host, template),
            )
            templates[leaf_key] = leaf
            parent.children.append(leaf)

        method = (getattr(group, "method", "") or "").upper()
        status = _status_of(group)
        body_keys = tuple(sorted(getattr(group, "body_keys", ()) or ()))
        query_keys = tuple(sorted(getattr(group, "query_keys", ()) or ()))
        method_key = (
            "method", host, template, method, body_keys, query_keys,
            getattr(group, "body_hash", "") or "",
        )
        method_counts = _blank_counts()
        method_counts["endpoints"] = 1
        method_counts[status.lower()] = 1
        method_node = SitemapNode(
            kind="method", label=method, depth=leaf.depth + 1,
            path_prefix=template, template=template,
            counts=method_counts, method=method, status=status,
            key=method_key,
        )
        leaf.children.append(method_node)

    roots = sorted(hosts.values(), key=lambda n: (n.label.lower(), n.label))
    for root in roots:
        _sort_children(root)
        _rollup(root)
    return roots


def iter_nodes(roots):
    """Pre-order DFS over all nodes (including method rows)."""
    for node in roots:
        yield node
        yield from iter_nodes(node.children)


def flatten_rows(roots):
    """CSV/XLSX rows for structural nodes (host, segment, template leaf)."""
    rows = []
    for node in iter_nodes(roots):
        if node.kind == "method":
            continue
        counts = node.counts
        rows.append({
            "node": node.label,
            "depth": node.depth,
            "methods": ";".join(node.methods) if node.kind == "template" else "",
            "endpoints": counts.get("endpoints", 0),
            "todo": counts.get("todo", 0),
            "tested": counts.get("tested", 0),
            "vuln": counts.get("vuln", 0),
            "safe": counts.get("safe", 0),
            "skip": counts.get("skip", 0),
        })
    return rows


def total_counts(roots):
    totals = _blank_counts()
    for root in roots:
        for key in totals:
            totals[key] += root.counts.get(key, 0)
    return totals


def total_nodes(roots):
    """Number of structural nodes (host, segment, template leaves)."""
    count = 0
    for node in iter_nodes(roots):
        if node.kind != "method":
            count += 1
    return count
