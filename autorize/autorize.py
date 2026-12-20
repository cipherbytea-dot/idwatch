#!/usr/bin/env python3
"""autorize CLI: standalone active BOLA replay using idwatch worklist.

Sends authenticated attacker requests based on credentials from profiles.yaml.
Captures baseline and attacker request/response bodies and reports a factual
body comparison plus raw HTTP status codes; no automatic verdict.
"""
import argparse
import csv
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autorize.html_report import write_html
from autorize.replay import (
    iter_raw_requests, load_baseline_responses, load_profiles,
    load_worklist, make_finding, plan_jobs, send_request_with_body,
)

FINDINGS_FIELDS = [
    "method", "template", "seed", "profile", "baseline_http_status",
    "attacker_http_status", "replaced_headers", "replaced_header_names",
    "baseline_request_headers", "attacker_request_headers",
    "baseline_request_body", "attacker_request_body",
    "baseline_resp_body", "attacker_resp_body",
    "baseline_resp_content_type", "attacker_resp_content_type",
    "attacker_resp_truncated", "body_equal", "body_format",
    "baseline_empty", "attacker_empty", "body_diff", "error", "url",
]
CSV_BODY_LIMIT = 8000


def _csv_cell(value):
    """Flatten nested display values for CSV; truncate large bodies."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = str(value)
    if len(text) > CSV_BODY_LIMIT:
        return text[: CSV_BODY_LIMIT - 14] + "...[truncated]"
    return text


class RateLimiter:
    def __init__(self, rate):
        self.interval = (1.0 / rate) if rate and rate > 0 else 0.0
        self.lock = threading.Lock()
        self.next_slot = 0.0

    def wait(self):
        if self.interval <= 0:
            return
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot)
            self.next_slot = slot + self.interval
        delay = slot - now
        if delay > 0:
            time.sleep(delay)


def _sibling(path, filename):
    parent = os.path.dirname(os.path.abspath(path))
    return os.path.join(parent, filename)


def _base_for(worklist_path):
    base = worklist_path
    if base.endswith(".csv"):
        base = base[:-4]
    return base


def _bodies_dir_for(worklist_path):
    return _base_for(worklist_path) + ".bodies"


def _events_path_for(worklist_path):
    return _base_for(worklist_path) + ".events.csv"


def _send_with_retry(job, limiter, timeout, retries, max_resp_body=65536):
    last_error = None
    for attempt in range(retries + 1):
        limiter.wait()
        status, error, body, content_type, truncated = send_request_with_body(
            job["raw"], job["headers"], job["url"], timeout=timeout,
            max_resp_body=max_resp_body,
        )
        if error is None:
            return make_finding(
                job, status, None, attacker_body=body,
                attacker_content_type=content_type,
                resp_body_truncated=truncated,
            )
        last_error = error
    return make_finding(job, None, last_error)


def _write_outputs(out_base, findings, meta):
    parent = os.path.dirname(os.path.abspath(out_base))
    if parent:
        os.makedirs(parent, exist_ok=True)
    csv_path = out_base + ".csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(FINDINGS_FIELDS)
        for item in findings:
            comparison = item.get("body_comparison") or {}
            flat = dict(item)
            flat["replaced_header_names"] = ";".join(
                str(v) for v in (item.get("replaced_header_names") or [])
            )
            flat["body_equal"] = comparison.get("equal", "")
            flat["body_format"] = comparison.get("format", "")
            flat["baseline_empty"] = comparison.get("baseline_empty", "")
            flat["attacker_empty"] = comparison.get("attacker_empty", "")
            flat["body_diff"] = comparison.get("diff", [])
            writer.writerow([
                _csv_cell(flat.get(f)) for f in FINDINGS_FIELDS
            ])
    json_path = out_base + ".json"
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(
            {"meta": meta, "findings": findings}, fh, indent=2,
            ensure_ascii=False,
        )
    html_path = out_base + ".html"
    write_html(html_path, findings, meta=meta)
    return csv_path, json_path, html_path


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="autorize.py",
        description=(
            "Active BOLA replay from idwatch worklist. Sends attacker requests "
            "using profiles.yaml; reports raw HTTP status codes only (no verdict)."
        ),
    )
    parser.add_argument(
        "--worklist", required=True,
        help="Path ke BASE.csv (mis. out/vercel/report.csv)",
    )
    parser.add_argument(
        "--profiles", default=None,
        help="Path profiles.yaml (default: profiles.yaml di folder worklist)",
    )
    parser.add_argument(
        "--bodies-dir", default=None,
        help="Folder raw request archive (default: BASE.bodies di sebelah worklist)",
    )
    parser.add_argument(
        "--events", default=None,
        help="Path BASE.events.csv untuk baseline resp_body (default: di sebelah worklist)",
    )
    parser.add_argument(
        "--out", default=None,
        help="Base path output findings (default: findings di folder worklist)",
    )
    parser.add_argument(
        "--max-resp-body", type=int, default=65536, metavar="BYTES",
        help="Batas response body yang disimpan per replay (default: 65536)",
    )
    parser.add_argument(
        "--profile", default=None,
        help="Filter hanya satu nama attacker profile",
    )
    parser.add_argument(
        "--rate", type=float, default=5.0,
        help="Batas request per detik (default: 5)",
    )
    parser.add_argument(
        "--timeout", type=float, default=15.0,
        help="Timeout per request dalam detik (default: 15)",
    )
    parser.add_argument(
        "--retries", type=int, default=1,
        help="Retry untuk error koneksi/timeout (default: 1)",
    )
    parser.add_argument(
        "--workers", type=int, default=4,
        help="Jumlah worker paralel (default: 4)",
    )
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)
    worklist_path = os.path.abspath(args.worklist)
    profiles_path = args.profiles or _sibling(worklist_path, "profiles.yaml")
    bodies_dir = args.bodies_dir or _bodies_dir_for(worklist_path)
    events_path = args.events or _events_path_for(worklist_path)
    out_base = args.out or _sibling(worklist_path, "findings")
    max_resp_body = max(0, int(args.max_resp_body or 0))

    try:
        worklist = load_worklist(worklist_path)
    except OSError as exc:
        print(f"[autorize] gagal baca worklist: {exc}", file=sys.stderr)
        return 1
    try:
        profiles = load_profiles(profiles_path)
    except Exception as exc:
        print(f"[autorize] gagal baca profiles: {exc}", file=sys.stderr)
        return 1
    if args.profile:
        profiles = [p for p in profiles if p.get("name") == args.profile]
    profiles = [p for p in profiles if p.get("enabled", True) is not False]
    if not profiles:
        print("[autorize] tidak ada profile attacker yang cocok/aktif", file=sys.stderr)
        return 1

    raw_requests = list(iter_raw_requests(bodies_dir))
    if not raw_requests:
        print(
            f"[autorize] peringatan: tidak ada raw request di {bodies_dir}; "
            "semua endpoint di-skip",
            file=sys.stderr,
        )
    baseline_responses = load_baseline_responses(events_path)
    if not baseline_responses:
        print(
            f"[autorize] peringatan: baseline resp_body tidak ditemukan di "
            f"{events_path}; baseline response body akan kosong",
            file=sys.stderr,
        )
    jobs, skipped = plan_jobs(
        worklist, raw_requests, profiles,
        baseline_responses=baseline_responses,
    )
    limiter = RateLimiter(args.rate)
    findings = []
    if jobs:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = [
                pool.submit(
                    _send_with_retry, job, limiter, args.timeout,
                    max(0, args.retries), max_resp_body,
                )
                for job in jobs
            ]
            for future in futures:
                findings.append(future.result())

    # Deterministic ordering: method priority then template/profile.
    findings.sort(key=lambda f: (
        f.get("template") or "", f.get("method") or "",
        str(f.get("profile") or ""), str(f.get("seed") or ""),
    ))
    meta = {
        "worklist": worklist_path,
        "profiles": profiles_path,
        "bodies_dir": bodies_dir,
        "events": events_path,
        "max_resp_body": max_resp_body,
        "profiles_used": [p.get("name", "") for p in profiles],
        "jobs": len(jobs),
        "sent": len(findings),
        "skipped_no_raw_request": skipped["no_raw_request"],
        "skipped_no_header_overlap": skipped["no_header_overlap"],
        "note": "Raw HTTP status codes + factual body comparison; no automatic verdict.",
    }
    csv_path, json_path, html_path = _write_outputs(out_base, findings, meta)
    print(
        f"[autorize] jobs={len(jobs)} sent={len(findings)} "
        f"skipped(no_raw_request)={skipped['no_raw_request']} "
        f"skipped(no_header_overlap)={skipped['no_header_overlap']}"
    )
    print(f"[autorize] wrote {csv_path}, {json_path}, {html_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
