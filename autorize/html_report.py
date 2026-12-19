"""HTML findings report for autorize.

Shows raw HTTP status codes, request headers/bodies, response bodies for
baseline (victim capture) and attacker (replay), plus a factual body
comparison. JSON bodies and JSON diff entries are syntax-highlighted.
No automatic verdict.
"""
import html
import json
import re


_JSON_TOKEN = re.compile(
    r'(?P<key>"(?:\\.|[^"\\])*")(?P<colon>\s*:)'
    r'|(?P<str>"(?:\\.|[^"\\])*")'
    r'|(?P<num>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)'
    r'|(?P<lit>\b(?:true|false|null)\b)'
)


def _code_class(code):
    text = "" if code is None else str(code).strip()
    if not text:
        return "none"
    try:
        value = int(text)
    except ValueError:
        return "none"
    if 200 <= value < 300:
        return "c2xx"
    if 300 <= value < 400:
        return "c3xx"
    if 400 <= value < 500:
        return "c4xx"
    if 500 <= value < 600:
        return "c5xx"
    return "none"


def _esc(value):
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _pretty_json(value):
    """Return (pretty_text, is_json)."""
    if value is None:
        return "", False
    text = str(value)
    if not text.strip():
        return "", False
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return text, False
    return json.dumps(data, indent=2, ensure_ascii=False), True


def _pretty_body(value):
    pretty, _is_json = _pretty_json(value)
    return pretty


def _highlight_json(text):
    """Escape text and wrap JSON tokens in syntax-highlight spans."""
    out = []
    last = 0
    for match in _JSON_TOKEN.finditer(text):
        out.append(_esc(text[last:match.start()]))
        if match.group("key") is not None:
            out.append(f'<span class="key">{_esc(match.group("key"))}</span>')
            out.append(_esc(match.group("colon")))
        elif match.group("str") is not None:
            out.append(f'<span class="str">{_esc(match.group("str"))}</span>')
        elif match.group("num") is not None:
            out.append(f'<span class="num">{_esc(match.group("num"))}</span>')
        else:
            out.append(f'<span class="lit">{_esc(match.group("lit"))}</span>')
        last = match.end()
    out.append(_esc(text[last:]))
    return "".join(out)


def _body_html(value, truncated=False):
    if value is None:
        return '<span class="none">(capture tidak tersedia)</span>'
    pretty, is_json = _pretty_json(value)
    if not pretty:
        return '<span class="none">(empty)</span>'
    note = '<div class="small">(truncated at max-resp-body)</div>' if truncated else ""
    if is_json:
        return f'{note}<pre class="json">{_highlight_json(pretty)}</pre>'
    return f'{note}<pre>{_esc(pretty)}</pre>'


def _headers_pre(headers):
    if not isinstance(headers, dict) or not headers:
        return '<pre><span class="none">(none)</span></pre>'
    text = "\n".join(f"{name}: {value}" for name, value in headers.items())
    return f"<pre>{_esc(text)}</pre>"


def _request_details(item):
    blocks = []
    for label, headers_key, body_key in (
        ("baseline", "baseline_request_headers", "baseline_request_body"),
        ("attacker", "attacker_request_headers", "attacker_request_body"),
    ):
        blocks.append(f'<div class="block-title">{label} headers</div>')
        blocks.append(_headers_pre(item.get(headers_key)))
        blocks.append(f'<div class="block-title">{label} body</div>')
        blocks.append(_body_html(item.get(body_key)))
    return _details_html("request baseline | attacker", "".join(blocks))


def _response_details(item):
    blocks = []
    for label, ctype_key, body_key, trunc_key in (
        ("baseline", "baseline_resp_content_type", "baseline_resp_body", None),
        ("attacker", "attacker_resp_content_type", "attacker_resp_body",
         "attacker_resp_truncated"),
    ):
        blocks.append(f'<div class="block-title">{label} response</div>')
        ctype = item.get(ctype_key) or ""
        if ctype:
            blocks.append(f'<div class="small">Content-Type: {_esc(ctype)}</div>')
        blocks.append(_body_html(item.get(body_key), bool(item.get(trunc_key))))
    return _details_html("response baseline | attacker", "".join(blocks))


def _details_html(summary, inner_html):
    if not inner_html:
        return '<span class="none">-</span>'
    return (
        f'<details><summary>{_esc(summary)}</summary>'
        f'<div class="details-body">{inner_html}</div></details>'
    )


def _comparison_label(item):
    comparison = item.get("body_comparison") or {}
    if not isinstance(comparison, dict) or not comparison:
        return "-"
    if not comparison.get("attacker_available", True):
        return "attacker replay error"
    if comparison.get("format") == "unavailable":
        return "baseline/attacker body unavailable"
    if comparison.get("equal"):
        return "same"
    if comparison.get("attacker_empty"):
        return "attacker empty"
    if comparison.get("baseline_empty"):
        return "baseline empty"
    if comparison.get("format") == "json":
        return f"different JSON ({len(comparison.get('diff') or [])} entries)"
    return "different text"


def _comparison_details(item):
    comparison = item.get("body_comparison") or {}
    if not isinstance(comparison, dict) or not comparison:
        return ""
    meta = [
        f"format={comparison.get('format', '')}",
        f"equal={comparison.get('equal', '')}",
        f"baseline_len={comparison.get('baseline_len', '')}",
        f"attacker_len={comparison.get('attacker_len', '')}",
        f"baseline_empty={comparison.get('baseline_empty', '')}",
        f"attacker_empty={comparison.get('attacker_empty', '')}",
    ]
    if comparison.get("diff_truncated"):
        meta.append("diff_truncated=True")
    blocks = [f"<pre>{_esc(chr(10).join(meta))}</pre>"]
    diff = comparison.get("diff") or []
    if diff:
        entries = []
        for entry in diff:
            if isinstance(entry, dict):
                kind = str(entry.get("kind", ""))
                css = kind if kind in ("added", "removed", "changed") else ""
            else:
                css = ""
            entries.append(
                f'<pre class="diff {_esc(css)}">'
                f'{_esc(json.dumps(entry, ensure_ascii=False))}</pre>'
            )
        blocks.append("".join(entries))
    return _details_html("body comparison", "".join(blocks))


def render_html(findings, meta=None):
    meta = meta or {}
    rows = []
    for index, item in enumerate(findings, 1):
        baseline = item.get("baseline_http_status")
        attacker = item.get("attacker_http_status")
        changed = item.get("replaced_header_names") or []
        if changed:
            changed_text = "changed headers: " + ", ".join(str(x) for x in changed)
        else:
            changed_text = "changed headers: -"
        rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{_esc(item.get('method'))}</td>"
            f"<td>{_esc(item.get('template'))}</td>"
            f"<td>{_esc(item.get('seed'))}</td>"
            f"<td>{_esc(item.get('profile'))}</td>"
            f"<td class=\"code {_code_class(baseline)}\">{_esc(baseline)}</td>"
            f"<td class=\"code {_code_class(attacker)}\">{_esc(attacker)}</td>"
            f"<td class=\"bodies\">{_request_details(item)}"
            f"<div class=\"small\">{_esc(changed_text)}</div></td>"
            f"<td class=\"bodies\">{_response_details(item)}"
            f"<div class=\"small\">{_esc(_comparison_label(item))}</div></td>"
            f"<td class=\"bodies\">{_comparison_details(item)}</td>"
            f"<td>{_esc(item.get('error'))}</td>"
            f"<td class=\"url\">{_esc(item.get('url'))}</td>"
            "</tr>"
        )
    table_rows = "\n".join(rows) or (
        '<tr><td colspan="12">Tidak ada replay yang dikirim.</td></tr>'
    )
    worklist = _esc(meta.get("worklist", ""))
    profiles = _esc(meta.get("profiles", ""))
    events = _esc(meta.get("events", ""))
    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<title>autorize findings</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 24px; color: #1f2937; }}
h1 {{ font-size: 20px; }}
p.note {{ color: #4b5563; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 16px; }}
th, td {{ border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; font-size: 13px; vertical-align: top; }}
th {{ background: #f3f4f6; }}
td.code {{ font-weight: 700; text-align: center; min-width: 54px; }}
td.url {{ word-break: break-all; font-family: monospace; font-size: 12px; }}
td.bodies {{ min-width: 180px; }}
td.bodies pre {{ margin: 6px 0 0; max-height: 320px; overflow: auto; white-space: pre-wrap; word-break: break-word; font-size: 11px; background: #f9fafb; padding: 6px; border: 1px solid #e5e7eb; }}
.block-title {{ font-weight: 600; font-size: 11px; color: #374151; margin-top: 8px; }}
details summary {{ cursor: pointer; color: #1d4ed8; }}
.details-body {{ margin-top: 4px; }}
.small {{ color: #6b7280; font-size: 11px; margin-top: 4px; }}
.c2xx {{ color: #047857; }}
.c3xx {{ color: #1d4ed8; }}
.c4xx {{ color: #b45309; }}
.c5xx {{ color: #b91c1c; }}
.none {{ color: #6b7280; }}
pre.json .key {{ color: #1d4ed8; }}
pre.json .str {{ color: #047857; }}
pre.json .num {{ color: #b45309; }}
pre.json .lit {{ color: #7c3aed; }}
pre.diff.added {{ color: #047857; background: #ecfdf5; }}
pre.diff.removed {{ color: #b91c1c; background: #fef2f2; }}
pre.diff.changed {{ color: #b45309; background: #fffbeb; }}
</style>
</head>
<body>
<h1>autorize findings</h1>
<p class="note">Tidak ada verdict otomatis. Sistem mencatat HTTP code,
header/body request, response body baseline (hasil capture idwatch) dan
attacker (hasil replay aktif), plus perbandingan body faktual.
Keputusan VULN/SAFE sepenuhnya manual.</p>
<p class="note">Worklist: {worklist}<br>Profiles: {profiles}<br>Events: {events}</p>
<table>
<thead>
<tr>
<th>#</th><th>Method</th><th>Template</th><th>Seed</th><th>Profile</th>
<th>Baseline HTTP</th><th>Attacker HTTP</th>
<th>Request (baseline | attacker)</th>
<th>Response (baseline | attacker)</th>
<th>Body comparison</th>
<th>Error</th><th>URL</th>
</tr>
</thead>
<tbody>
{table_rows}
</tbody>
</table>
</body>
</html>
"""


def write_html(path, findings, meta=None):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render_html(findings, meta=meta))
    return path
