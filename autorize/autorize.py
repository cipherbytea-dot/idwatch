#!/usr/bin/env python3
"""autorize CLI: standalone active BOLA replay using idwatch worklist.

Sends authenticated attacker requests based on credentials from profiles.yaml.
Reports only raw HTTP status codes (baseline vs attacker); no automatic verdict.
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
    iter_raw_requests, load_profiles, load_worklist, make_finding,
    plan_jobs, send_request,
)

FINDINGS_FIELDS = [
    "method", "template", "seed", "profile", "baseline_http_status",
    "attacker_http_status", "replaced_headers", "error", "url",
]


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


def _bodies_dir_for(worklist_path):
    base = worklist_path
    if base.endswith(".csv"):
        base = base[:-4]
    return base + ".bodies"


def _send_with_retry(job, limiter, timeout, retries):
    last_error = None
    for attempt in range(retries + 1):
        limiter.wait()
        status, error = send_request(
            job["raw"], job["headers"], job["url"], timeout=timeout,
        )
        if error is None:
            return make_finding(job, status, None)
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
            writer.writerow([
                "" if item.get(f) is None else item.get(f, "")
                for f in FINDINGS_FIELDS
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
        "--out", default=None,
        help="Base path output findings (default: findings di folder worklist)",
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
    out_base = args.out or _sibling(worklist_path, "findings")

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
    if not profiles:
        print("[autorize] tidak ada profile attacker yang cocok", file=sys.stderr)
        return 1

    raw_requests = list(iter_raw_requests(bodies_dir))
    if not raw_requests:
        print(
            f"[autorize] peringatan: tidak ada raw request di {bodies_dir}; "
            "semua endpoint di-skip",
            file=sys.stderr,
        )
    jobs, skipped = plan_jobs(worklist, raw_requests, profiles)
    limiter = RateLimiter(args.rate)
    findings = []
    if jobs:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = [
                pool.submit(
                    _send_with_retry, job, limiter, args.timeout,
                    max(0, args.retries),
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
        "profiles_used": [p.get("name", "") for p in profiles],
        "jobs": len(jobs),
        "sent": len(findings),
        "skipped_no_raw_request": skipped["no_raw_request"],
        "skipped_no_header_overlap": skipped["no_header_overlap"],
        "note": "Raw HTTP status codes only; no automatic verdict.",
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
