"""Scope filtering and seed matching for path, query, and JSON body."""
import json
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

from .utils import MAX_JSON_DEPTH, safe_json_loads


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------

@dataclass
class ScopeRule:
    kind: str                 # "domain" or "prefix"
    scheme: str = ""
    host: str = ""
    port: int = None
    path_prefix: str = "/"


def _split_host_port(text):
    text = text.strip().lower()
    if ":" in text and text.count(":") == 1:
        host, port_text = text.rsplit(":", 1)
        if port_text.isdigit():
            return host, int(port_text)
    return text, None


def parse_scope(value):
    """Parse --scope: domain (no ://) or URL prefix (has ://)."""
    text = (value or "").strip()
    if not text:
        raise ValueError("empty scope")
    if "://" in text:
        parts = urlsplit(text)
        scheme = parts.scheme.lower()
        hostname = (parts.hostname or "").lower()
        if not scheme or not hostname:
            raise ValueError(f"bad URL prefix scope: {value!r}")
        try:
            port = parts.port
        except ValueError:
            raise ValueError(f"bad port in scope: {value!r}")
        prefix = unquote(parts.path or "/")
        if not prefix.startswith("/"):
            prefix = "/" + prefix
        if prefix != "/":
            # Trailing slash normalized: /api/ == /api
            prefix = prefix.rstrip("/") or "/"
        return ScopeRule("prefix", scheme, hostname, port, prefix)

    host, port = _split_host_port(text)
    if not host:
        raise ValueError(f"bad domain scope: {value!r}")
    return ScopeRule("domain", "", host, port, "/")


def _port_is_default(scheme, port):
    return (scheme == "http" and port == 80) or (scheme == "https" and port == 443)


def _effective_host(scheme, hostname, port):
    if port is None or _port_is_default(scheme, port):
        return hostname
    return f"{hostname}:{port}"


def url_in_scope(url, rules):
    """Check URL against union (OR) of scope rules."""
    try:
        parts = urlsplit(url)
        hostname = (parts.hostname or "").lower()
        scheme = parts.scheme.lower()
        port = parts.port
    except ValueError:
        return False
    if not hostname:
        return False
    path = unquote(parts.path or "/")

    for rule in rules:
        if rule.kind == "domain":
            if hostname == rule.host or hostname.endswith("." + rule.host):
                if rule.port is None or port == rule.port:
                    return True
        else:
            if scheme != rule.scheme:
                continue
            if _effective_host(scheme, hostname, port) != _effective_host(scheme, rule.host, rule.port):
                continue
            prefix = rule.path_prefix
            if prefix == "/" or path == prefix or path.startswith(prefix + "/"):
                return True
    return False


def path_allowed(url, include_re, exclude_re):
    """Optional --include/--exclude regex check on decoded path."""
    try:
        path = unquote(urlsplit(url).path or "/")
    except ValueError:
        return False
    if include_re is not None and not include_re.search(path):
        return False
    if exclude_re is not None and exclude_re.search(path):
        return False
    return True


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

@dataclass
class MatchResult:
    matched: bool
    template: str
    locations: set = field(default_factory=set)
    matched_seeds: set = field(default_factory=set)
    body_keys: list = field(default_factory=list)
    query_keys: list = field(default_factory=list)
    body_template: str = ""
    tags: set = field(default_factory=set)
    id_location: str = ""
    dedup_off: bool = False


def _walk_json(node, key_path, depth, seed_store, in_array=False):
    """Recursively replace matched JSON leaf values with placeholders.

    Returns (new_node, matches), where each match is
    {"key": key_path, "seed": seed_value, "in_array": bool}.
    Booleans, null, and object keys are never matched.
    """
    if depth > MAX_JSON_DEPTH:
        return node, []

    if isinstance(node, dict):
        new_node = {}
        matches = []
        for key, value in node.items():
            child_path = f"{key_path}.{key}" if key_path else str(key)
            new_value, child_matches = _walk_json(
                value, child_path, depth + 1, seed_store, in_array
            )
            new_node[key] = new_value
            matches.extend(child_matches)
        return new_node, matches

    if isinstance(node, list):
        # Array indexes normalize to []: items[].item_id
        elem_path = key_path + "[]"
        new_list = []
        matches = []
        for item in node:
            new_item, child_matches = _walk_json(
                item, elem_path, depth + 1, seed_store, True
            )
            new_list.append(new_item)
            matches.extend(child_matches)
        return new_list, matches

    # Leaves: only non-empty strings and numbers participate.
    if node is None or isinstance(node, bool):
        return node, []
    if isinstance(node, str):
        hit = seed_store.match_json_string(node)
    elif isinstance(node, (int, float)):
        hit = seed_store.match_json_number(node)
    else:
        return node, []

    if hit is not None:
        seed_value, placeholder = hit
        return "{" + placeholder + "}", [{
            "key": key_path,
            "seed": seed_value,
            "in_array": in_array,
        }]
    return node, []


def match_event(url, body, seed_store):
    """Match seeds in URL path, query values, and JSON request body."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return MatchResult(False, template="")

    # --- path: whole segment, URL-decoded, exact match ---
    raw_path = parts.path or "/"
    decoded_path = unquote(raw_path)
    segments = decoded_path.split("/")
    path_seeds = []
    locations = set()
    for i, segment in enumerate(segments):
        if not segment:
            continue
        placeholder = seed_store.match_str(segment)
        if placeholder is not None:
            segments[i] = "{" + placeholder + "}"
            path_seeds.append(segment)
            locations.add("path")
    template = "/".join(segments)

    # --- query: whole decoded value, exact match, repeated params handled ---
    query_seeds = []
    query_keys = []
    if parts.query:
        parsed_query = parse_qs(parts.query, keep_blank_values=True)
        for key, values in parsed_query.items():
            for value in values:
                if seed_store.match_str(value) is not None:
                    query_seeds.append(value)
                    query_keys.append(key)
                    locations.add("query")
    query_keys = sorted(set(query_keys))

    # --- body: recursive JSON leaf matching ---
    body_seeds = []
    body_keys = []
    body_template = ""
    is_bulk = False
    if isinstance(body, str) and body.strip():
        data, ok = safe_json_loads(body)
        if ok:
            new_data, body_matches = _walk_json(data, "", 0, seed_store)
            if body_matches:
                locations.add("body")
                for m in body_matches:
                    body_seeds.append(m["seed"])
                    body_keys.append(m["key"])
                    if m["in_array"]:
                        is_bulk = True
                body_keys = sorted(set(body_keys))
                try:
                    body_template = json.dumps(
                        new_data, separators=(",", ":"), ensure_ascii=False
                    )
                except (TypeError, ValueError):
                    body_template = ""

    matched_seeds = set(path_seeds) | set(query_seeds) | set(body_seeds)
    if not matched_seeds:
        return MatchResult(False, template=template)

    tags = {"BOLA-candidate"}
    # mismatch-test: same seed value appears in path and in body.
    if set(path_seeds) & set(body_seeds):
        tags.add("mismatch-test")
    if is_bulk:
        tags.add("bulk")
    dedup_off = any(
        seed_store.is_dedup_off(seed) for seed in matched_seeds
    )
    if dedup_off:
        tags.add("dedup-off")

    if len(locations) > 1:
        id_location = "mixed"
    elif locations:
        id_location = next(iter(locations))
    else:
        id_location = ""

    return MatchResult(
        matched=True,
        template=template,
        locations=locations,
        matched_seeds=matched_seeds,
        body_keys=body_keys,
        query_keys=query_keys,
        body_template=body_template,
        tags=tags,
        id_location=id_location,
        dedup_off=dedup_off,
    )
