"""HTML findings report for autorize.

Reports only raw HTTP status codes (baseline victim capture vs attacker
replay) plus request metadata. No automatic verdict.
"""
import html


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


def render_html(findings, meta=None):
    meta = meta or {}
    rows = []
    for index, item in enumerate(findings, 1):
        baseline = item.get("baseline_http_status")
        attacker = item.get("attacker_http_status")
        rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{_esc(item.get('method'))}</td>"
            f"<td>{_esc(item.get('template'))}</td>"
            f"<td>{_esc(item.get('seed'))}</td>"
            f"<td>{_esc(item.get('profile'))}</td>"
            f"<td class=\"code {_code_class(baseline)}\">{_esc(baseline)}</td>"
            f"<td class=\"code {_code_class(attacker)}\">{_esc(attacker)}</td>"
            f"<td>{_esc(item.get('error'))}</td>"
            f"<td class=\"url\">{_esc(item.get('url'))}</td>"
            "</tr>"
        )
    table_rows = "\n".join(rows) or (
        '<tr><td colspan="9">Tidak ada replay yang dikirim.</td></tr>'
    )
    worklist = _esc(meta.get("worklist", ""))
    profiles = _esc(meta.get("profiles", ""))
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
.c2xx {{ color: #047857; }}
.c3xx {{ color: #1d4ed8; }}
.c4xx {{ color: #b45309; }}
.c5xx {{ color: #b91c1c; }}
.none {{ color: #6b7280; }}
</style>
</head>
<body>
<h1>autorize findings</h1>
<p class="note">Tidak ada verdict otomatis. Sistem hanya mencatat HTTP code
baseline (hasil capture idwatch) dan attacker (hasil replay aktif).
Keputusan VULN/SAFE sepenuhnya manual.</p>
<p class="note">Worklist: {worklist}<br>Profiles: {profiles}</p>
<table>
<thead>
<tr>
<th>#</th><th>Method</th><th>Template</th><th>Seed</th><th>Profile</th>
<th>Baseline HTTP</th><th>Attacker HTTP</th><th>Error</th><th>URL</th>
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
