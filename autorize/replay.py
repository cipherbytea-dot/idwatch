"""Replay engine for autorize: parse baseline raw requests, replace only
headers that exist in both baseline and attacker profile, send active HTTP.

No automatic verdict: only baseline (recorded in worklist) and attacker
HTTP status codes are captured. The user decides VULN/SAFE.
"""
import csv
import glob
import http.client
import os
import re
import ssl
from urllib.parse import parse_qsl, urlencode, urlsplit

from .diff import code_pair, normalize_status


def parse_raw_request(text):
    """Parse one raw HTTP request (request line + headers + body)."""
    if not isinstance(text, str):
        return None
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        return None
    head, _, body = normalized.partition("\n\n")
    lines = head.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return None
    request_line = lines[0].strip()
    parts = request_line.split()
    if len(parts) < 2:
        return None
    method = parts[0].upper()
    target = parts[1]
    version = parts[2] if len(parts) >= 3 else "HTTP/1.1"
    headers = []
    for line in lines[1:]:
        if not line.strip():
            continue
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        name = name.strip()
        if not name:
            continue
        headers.append((name, value.lstrip(" ").rstrip()))
    if target.startswith(("http://", "https://")):
        split = urlsplit(target)
        path = split.path or "/"
        if split.query:
            path += "?" + split.query
        target = path
    return {
        "method": method,
        "target": target,
        "version": version,
        "headers": headers,
        "body": body,
    }


def iter_raw_requests(bodies_dir):
    """Yield parsed requests from archive files (entries separated by `---`)."""
    if not bodies_dir or not os.path.isdir(bodies_dir):
        return
    for path in sorted(glob.glob(os.path.join(bodies_dir, "*.txt"))):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for chunk in re.split(r"(?m)^---\s*$", text):
            parsed = parse_raw_request(chunk)
            if parsed:
                parsed["source_file"] = path
                yield parsed


def load_worklist(path):
    """Read BASE.csv worklist rows."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, "r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_profiles(path):
    """Read attacker profiles YAML: profiles: [{name, headers}]."""
    import yaml

    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    raw_profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(raw_profiles, list):
        return []
    profiles = []
    for item in raw_profiles:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        raw_headers = item.get("headers")
        headers = {}
        if isinstance(raw_headers, dict):
            for key, value in raw_headers.items():
                key_text = str(key).strip()
                if not key_text:
                    continue
                headers[key_text] = "" if value is None else str(value)
        profiles.append({"name": name, "headers": headers})
    return profiles


def _target_path_query(raw):
    target = raw.get("target") or "/"
    if target.startswith(("http://", "https://")):
        split = urlsplit(target)
        path = split.path or "/"
        return path + ("?" + split.query if split.query else "")
    return target


def _normalize_path_query(value):
    """Normalize path + query for matching: sort query params (order ignored)."""
    text = str(value or "")
    try:
        split = urlsplit(text)
        path = split.path or "/"
        query_items = sorted(parse_qsl(split.query, keep_blank_values=True))
    except ValueError:
        return text
    if query_items:
        return path + "?" + urlencode(query_items)
    return path


def _template_regex(template):
    segments = (template or "/").split("/")
    regex_parts = []
    for segment in segments:
        if segment.startswith("{") and segment.endswith("}"):
            regex_parts.append(r"[^/]+")
        else:
            regex_parts.append(re.escape(segment))
    return re.compile("^" + "/".join(regex_parts) + "$")


def candidate_raw_requests(row, raw_requests):
    """Return raw requests matching worklist row (method + URL/template)."""
    method = str(row.get("method") or "").strip().upper()
    example_url = str(row.get("example_url") or "").strip()
    want_path = ""
    if example_url:
        try:
            split = urlsplit(example_url)
            want_path = split.path or "/"
            if split.query:
                want_path += "?" + split.query
        except ValueError:
            want_path = ""
    template = str(row.get("template") or "").strip()
    template_pat = _template_regex(template) if template else None

    exact = []
    fallback = []
    for raw in raw_requests:
        if method and raw.get("method") != method:
            continue
        target = raw.get("target") or "/"
        path_only = target.split("?", 1)[0]
        if want_path and (
            _normalize_path_query(_target_path_query(raw))
            == _normalize_path_query(want_path)
        ):
            exact.append(raw)
            continue
        if template_pat is not None and template_pat.match(path_only):
            fallback.append(raw)
    return exact or fallback


def _profile_header_map(profile_headers):
    return {str(k).strip().lower(): (str(k).strip(), v)
            for k, v in (profile_headers or {}).items() if str(k).strip()}


def build_attacker_headers(baseline_headers, profile_headers):
    """Replace only headers present in BOTH baseline request and profile.

    Profile headers absent from the baseline are never injected. Baseline
    headers absent from the profile stay unchanged. Returns (headers, count).
    """
    profile_map = _profile_header_map(profile_headers)
    headers = []
    replaced = 0
    for name, value in baseline_headers:
        entry = profile_map.get(name.lower())
        if entry is None:
            headers.append((name, value))
            continue
        headers.append((name, entry[1]))
        replaced += 1
    return headers, replaced


def _host_header(headers):
    for name, value in headers:
        if name.lower() == "host":
            return value.strip()
    return ""


def _parse_host_port(host_value, scheme):
    if not host_value:
        return "", (443 if scheme == "https" else 80)
    if host_value.startswith("["):
        end = host_value.find("]")
        host = host_value[: end + 1] if end != -1 else host_value
        rest = host_value[end + 1:] if end != -1 else ""
        if rest.startswith(":") and rest[1:].isdigit():
            return host, int(rest[1:])
        return host, (443 if scheme == "https" else 80)
    if host_value.count(":") == 1:
        host, port_text = host_value.rsplit(":", 1)
        if port_text.isdigit():
            return host, int(port_text)
    return host_value, (443 if scheme == "https" else 80)


def send_request(raw, headers, example_url, timeout=15.0):
    """Send one active HTTP request; return (status_code_int_or_None, error)."""
    try:
        split = urlsplit(example_url or "")
        scheme = (split.scheme or "https").lower()
    except ValueError:
        scheme = "https"
    host_value = _host_header(headers)
    if not host_value and example_url:
        host_value = urlsplit(example_url).netloc
    if not host_value:
        return None, "baseline request missing Host header"
    host, port = _parse_host_port(host_value, scheme)
    if not host:
        return None, "baseline request missing Host header"

    target = _target_path_query(raw)
    body_bytes = (raw.get("body") or "").encode("utf-8")
    send_headers = list(headers)
    lower_names = {name.lower() for name, _ in send_headers}
    if body_bytes and "content-length" not in lower_names and "transfer-encoding" not in lower_names:
        send_headers.append(("Content-Length", str(len(body_bytes))))
    # Chunked raw bodies are not re-encoded; force plain Content-Length.
    if any(name.lower() == "transfer-encoding" for name, _ in send_headers):
        send_headers = [
            (name, value) for name, value in send_headers
            if name.lower() != "transfer-encoding"
        ]
        if body_bytes:
            send_headers.append(("Content-Length", str(len(body_bytes))))
    if "connection" not in {name.lower() for name, _ in send_headers}:
        send_headers.append(("Connection", "close"))

    conn = None
    try:
        if scheme == "https":
            conn = http.client.HTTPSConnection(
                host, port, timeout=timeout,
                context=ssl.create_default_context(),
            )
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.putrequest(
            raw.get("method") or "GET", target,
            skip_host=True, skip_accept_encoding=True,
        )
        for name, value in send_headers:
            conn.putheader(name, value)
        conn.endheaders(body_bytes if body_bytes else None)
        response = conn.getresponse()
        status = response.status
        try:
            response.read()
        except Exception:
            pass
        return normalize_status(status), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def plan_jobs(worklist_rows, raw_requests, profiles):
    """Build replay jobs with per-request conditional header replacement."""
    jobs = []
    skipped = {"no_raw_request": 0, "no_header_overlap": 0}
    for row in worklist_rows:
        raws = candidate_raw_requests(row, raw_requests)
        if not raws:
            skipped["no_raw_request"] += 1
            continue
        baseline_status = normalize_status(row.get("http_status"))
        for profile in profiles:
            profile_headers = profile.get("headers") or {}
            # Choose the matching baseline raw request with the most profile
            # header overlap; conditional replacement happens on that exact
            # request, so headers not present in it are never injected.
            best = None
            best_count = 0
            for raw in raws:
                headers, replaced = build_attacker_headers(
                    raw.get("headers") or [], profile_headers
                )
                if replaced > best_count:
                    best = (raw, headers, replaced)
                    best_count = replaced
            if best is None or best_count == 0:
                skipped["no_header_overlap"] += 1
                continue
            raw, headers, replaced = best
            jobs.append({
                "method": str(row.get("method") or raw.get("method") or "").upper(),
                "template": str(row.get("template") or ""),
                "seed": str(row.get("matched_seed") or ""),
                "profile": profile.get("name", ""),
                "url": str(row.get("example_url") or ""),
                "baseline_http_status": baseline_status,
                "raw": raw,
                "headers": headers,
                "replaced_headers": replaced,
            })
    return jobs, skipped


def make_finding(job, attacker_status, error=None):
    codes = code_pair(job.get("baseline_http_status"), attacker_status)
    return {
        "method": job.get("method", ""),
        "template": job.get("template", ""),
        "seed": job.get("seed", ""),
        "profile": job.get("profile", ""),
        "url": job.get("url", ""),
        "baseline_http_status": codes["baseline_http_status"],
        "attacker_http_status": codes["attacker_http_status"],
        "replaced_headers": job.get("replaced_headers", 0),
        "error": error or "",
    }


def replay_candidates(worklist_rows, raw_requests, profiles, send_func=send_request):
    """Run replay sequentially (used by tests); raw HTTP codes only."""
    jobs, skipped = plan_jobs(worklist_rows, raw_requests, profiles)
    findings = []
    for job in jobs:
        attacker_status, error = send_func(
            job["raw"], job["headers"], job["url"],
        )
        findings.append(make_finding(job, attacker_status, error))
    return findings, skipped
