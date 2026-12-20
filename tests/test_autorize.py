"""Unit tests for autorize: conditional header replacement, status codes,
retry/error handling, and CLI output without automatic verdicts."""
import csv
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autorize import autorize as cli
from autorize.diff import code_pair, compare_bodies, normalize_status
from autorize.replay import (
    build_attacker_headers, candidate_raw_requests, changed_header_names,
    iter_raw_requests, load_baseline_responses, load_profiles,
    make_finding, parse_raw_request, plan_jobs, send_request,
    send_request_with_body, split_archived_response,
)
from idwatch_core.report import EventWriter, RequestWriter


class TestDiff(unittest.TestCase):
    def test_normalize_status(self):
        self.assertEqual(normalize_status(" 200 "), 200)
        self.assertEqual(normalize_status(403), 403)
        self.assertIsNone(normalize_status(None))
        self.assertIsNone(normalize_status(""))
        self.assertEqual(normalize_status("oops"), "oops")

    def test_code_pair_only_raw_codes_no_verdict(self):
        pair = code_pair("200", "403")
        self.assertEqual(pair, {
            "baseline_http_status": 200,
            "attacker_http_status": 403,
        })
        self.assertEqual(set(pair.keys()),
                         {"baseline_http_status", "attacker_http_status"})
        # Code pair never invents verdict/severity/reason fields.
        for forbidden in ("verdict", "reason", "severity", "status"):
            self.assertNotIn(forbidden, pair)


    def test_compare_bodies_equal_json(self):
        result = compare_bodies('{"a": 1, "b": [2]}', '{"b":[2],"a":1}')
        self.assertTrue(result["equal"])
        self.assertEqual(result["format"], "json")
        self.assertEqual(result["diff"], [])
        self.assertFalse(result["baseline_empty"])
        self.assertFalse(result["attacker_empty"])

    def test_compare_bodies_json_diff_and_empty(self):
        result = compare_bodies(
            '{"user_id": 1, "balance": 100}',
            '{"user_id": 2, "balance": 100}',
        )
        self.assertFalse(result["equal"])
        self.assertEqual(result["format"], "json")
        paths = [entry["path"] for entry in result["diff"]]
        self.assertIn("$.user_id", paths)
        empty = compare_bodies('{"data": []}', "")
        self.assertFalse(empty["equal"])
        self.assertTrue(empty["attacker_empty"])
        self.assertEqual(empty["format"], "text")

    def test_compare_bodies_text_and_unavailable(self):
        text = compare_bodies("hello", "hello")
        self.assertTrue(text["equal"])
        self.assertEqual(text["format"], "text")
        missing = compare_bodies(None, "hello")
        self.assertEqual(missing["format"], "unavailable")
        self.assertFalse(missing["equal"])


class TestParseRawRequest(unittest.TestCase):
    def test_crlf_headers_and_body(self):
        raw = parse_raw_request(
            "POST /api/orders?teamId=1 HTTP/1.1\r\n"
            "Host: target.test\r\n"
            "Cookie: session=victim\r\n"
            "Content-Type: application/json\r\n"
            "\r\n"
            "{\"user_id\":1042}"
        )
        self.assertEqual(raw["method"], "POST")
        self.assertEqual(raw["target"], "/api/orders?teamId=1")
        self.assertEqual(raw["headers"], [
            ("Host", "target.test"),
            ("Cookie", "session=victim"),
            ("Content-Type", "application/json"),
        ])
        self.assertEqual(raw["body"], "{\"user_id\":1042}")

    def test_absolute_target_and_malformed(self):
        raw = parse_raw_request(
            "GET https://target.test/a/b?x=1 HTTP/1.1\nHost: target.test\n"
        )
        self.assertEqual(raw["target"], "/a/b?x=1")
        self.assertIsNone(parse_raw_request(""))
        self.assertIsNone(parse_raw_request("garbage"))


class TestConditionalHeaders(unittest.TestCase):
    def test_replace_only_intersection_case_insensitive(self):
        baseline = [
            ("Host", "target.test"),
            ("cookie", "victim=1"),
            ("X-CSRF-Token", "victim-csrf"),
            ("User-Agent", "victim-ua"),
        ]
        profile = {
            "Cookie": "attacker=2",
            "X-CSRF-Token": "attacker-csrf",
            "X-Extra": "must-not-inject",
        }
        headers, replaced = build_attacker_headers(baseline, profile)
        self.assertEqual(replaced, 2)
        result = dict(headers)
        self.assertEqual(result["cookie"], "attacker=2")
        self.assertEqual(result["X-CSRF-Token"], "attacker-csrf")
        self.assertEqual(result["Host"], "target.test")
        self.assertEqual(result["User-Agent"], "victim-ua")
        self.assertNotIn("X-Extra", result)
        names = [name.lower() for name, _ in headers]
        self.assertNotIn("x-extra", names)

    def test_profile_header_absent_from_baseline_never_injected(self):
        baseline = [("Host", "target.test"), ("Cookie", "victim=1")]
        profile = {"Cookie": "attacker=2", "X-CSRF-Token": "attacker-csrf"}
        headers, replaced = build_attacker_headers(baseline, profile)
        self.assertEqual(replaced, 1)
        self.assertNotIn("X-CSRF-Token", dict(headers))

    def test_no_overlap_returns_zero(self):
        baseline = [("Host", "target.test"), ("Cookie", "victim=1")]
        profile = {"Authorization": "Bearer attacker"}
        headers, replaced = build_attacker_headers(baseline, profile)
        self.assertEqual(replaced, 0)
        self.assertEqual(headers, baseline)


class TestPlanJobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.raws = [
            parse_raw_request(
                "GET /api/only-cookie?teamId=t1 HTTP/1.1\n"
                "Host: target.test\nCookie: victim=1\n"
            ),
            parse_raw_request(
                "GET /api/both?teamId=t1 HTTP/1.1\n"
                "Host: target.test\nCookie: victim=1\n"
                "X-CSRF-Token: victim-csrf\n"
            ),
            parse_raw_request(
                "GET /api/no-match HTTP/1.1\nHost: target.test\nX-Other: 1\n"
            ),
        ]
        self.rows = [
            {"method": "GET", "template": "/api/only-cookie",
             "matched_seed": "t1",
             "example_url": "http://target.test/api/only-cookie?teamId=t1",
             "http_status": "200"},
            {"method": "GET", "template": "/api/both", "matched_seed": "t1",
             "example_url": "http://target.test/api/both?teamId=t1",
             "http_status": "404"},
            {"method": "GET", "template": "/api/no-match",
             "matched_seed": "t1",
             "example_url": "http://target.test/api/no-match",
             "http_status": "200"},
        ]
        self.profiles = [
            {"name": "cookie_only", "headers": {"Cookie": "attacker=2"}},
            {"name": "full", "headers": {
                "Cookie": "attacker=2", "X-CSRF-Token": "attacker-csrf",
                "X-Extra": "never",
            }},
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def test_jobs_skip_missing_overlap_and_keep_codes(self):
        jobs, skipped = plan_jobs(self.rows, self.raws, self.profiles)
        self.assertEqual(skipped["no_header_overlap"], 2)
        self.assertEqual(skipped["no_raw_request"], 0)
        # no-match endpoint skipped for both profiles; 2 endpoints x 2 profiles
        self.assertEqual(len(jobs), 4)
        self.assertFalse(any(j["template"] == "/api/no-match" for j in jobs))
        cookie_both = [
            j for j in jobs
            if j["profile"] == "cookie_only" and j["template"] == "/api/both"
        ][0]
        self.assertEqual(cookie_both["replaced_headers"], 1)
        headers = dict(cookie_both["headers"])
        self.assertEqual(headers["Cookie"], "attacker=2")
        # Baseline header absent from profile remains victim value.
        self.assertEqual(headers["X-CSRF-Token"], "victim-csrf")

    def test_full_profile_overlap_and_no_extra_injection(self):
        jobs, _ = plan_jobs(self.rows, self.raws, self.profiles)
        full_only_cookie = [
            j for j in jobs
            if j["profile"] == "full" and j["template"] == "/api/only-cookie"
        ][0]
        self.assertEqual(full_only_cookie["replaced_headers"], 1)
        names = [n.lower() for n, _ in full_only_cookie["headers"]]
        self.assertNotIn("x-extra", names)
        self.assertNotIn("x-csrf-token", names)

    def test_query_param_order_ignored_for_exact_match(self):
        raw_a = parse_raw_request(
            "GET /api/items?b=2&a=1 HTTP/1.1\nHost: target.test\nCookie: v\n"
        )
        raw_b = parse_raw_request(
            "GET /api/items?a=9&b=9 HTTP/1.1\nHost: target.test\nCookie: v\n"
        )
        row = {
            "method": "GET", "template": "/api/items",
            "matched_seed": "1",
            "example_url": "http://target.test/api/items?a=1&b=2",
            "http_status": "200",
        }
        found = candidate_raw_requests(row, [raw_a, raw_b])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["target"], "/api/items?b=2&a=1")

    def test_template_fallback_and_make_finding(self):
        row = {
            "method": "GET", "template": "/api/only-cookie",
            "matched_seed": "t1",
            "example_url": "http://other.test/does-not-match",
            "http_status": "200",
        }
        raws = candidate_raw_requests(row, self.raws)
        self.assertEqual(len(raws), 1)
        job, _ = plan_jobs([row], self.raws, self.profiles[:1])
        finding = make_finding(job[0], 204, None)
        self.assertEqual(finding["baseline_http_status"], 200)
        self.assertEqual(finding["attacker_http_status"], 204)
        self.assertEqual(finding["error"], "")
        self.assertNotIn("verdict", finding)

    def test_iter_raw_requests_archive_separator(self):
        bodies = self.dir / "report.bodies"
        bodies.mkdir()
        (bodies / "v1.txt").write_text(
            "GET /a HTTP/1.1\nHost: t.test\nCookie: v\n---\n"
            "GET /b HTTP/1.1\nHost: t.test\n---\n",
            encoding="utf-8",
        )
        raws = list(iter_raw_requests(str(bodies)))
        self.assertEqual([r["target"] for r in raws], ["/a", "/b"])

    def test_archive_stores_response_without_polluting_request_body(self):
        base = str(self.dir / "report")
        writer = RequestWriter(base)
        event = {
            "method": "GET",
            "url": "http://target.test/api/only-cookie?teamId=t1",
            "raw_request": (
                "GET /api/only-cookie?teamId=t1 HTTP/1.1\r\n"
                "Host: target.test\r\nCookie: v=1\r\n\r\n"
            ),
            "resp_body": '{"user_id": 1}',
            "resp_content_type": "application/json",
        }
        writer.write("https://target.test/api", event)
        raws = list(iter_raw_requests(writer.dir))
        self.assertEqual(len(raws), 1)
        self.assertEqual(raws[0]["body"], "")
        self.assertEqual(raws[0]["archived_response"]["body"], '{"user_id": 1}')
        self.assertEqual(
            raws[0]["archived_response"]["content_type"], "application/json",
        )
        request_text, archived = split_archived_response(
            "GET /a HTTP/1.1\nHost: t\n\nbody\n--- RESPONSE ---\n"
            "Content-Type: application/json\n\n{\"x\": 1}\n"
        )
        self.assertTrue(request_text.startswith("GET /a"))
        self.assertEqual(archived["body"], '{"x": 1}')

    def test_baseline_response_fallback_from_archive(self):
        row = {
            "method": "GET", "template": "/api/only-cookie",
            "matched_seed": "t1",
            "example_url": "http://target.test/api/only-cookie?teamId=t1",
            "http_status": "200",
        }
        raws = [dict(raw) for raw in self.raws]
        raws[0] = dict(raws[0])
        raws[0]["archived_response"] = {
            "body": '{"archived": true}', "content_type": "application/json",
        }
        jobs, _ = plan_jobs([row], raws, self.profiles[:1])
        self.assertEqual(jobs[0]["baseline_resp_body"], '{"archived": true}')
        self.assertEqual(
            jobs[0]["baseline_resp_content_type"], "application/json",
        )

    def test_event_writer_resp_body_and_truncation(self):
        base = str(self.dir / "report")
        writer = EventWriter(base, max_resp_body=100)
        writer.append({
            "timestamp": "2026-01-01T00:00:00Z", "method": "GET",
            "url": "http://t.test/api/x", "http_status": 200,
            "resp_len": 800, "resp_content_type": "application/json",
            "resp_body": "x" * 200,
        })
        writer.close()
        rows = list(csv.DictReader(open(writer.path, encoding="utf-8")))
        self.assertIn("resp_body", rows[0])
        self.assertEqual(len(rows[0]["resp_body"]), 100)
        self.assertTrue(rows[0]["resp_body"].endswith("...[truncated]"))

    def test_cli_has_max_resp_body_flag(self):
        from idwatch_core.cli import _build_main_parser
        args = _build_main_parser().parse_args([
            "--scope", "target.test", "--max-resp-body", "1234",
        ])
        self.assertEqual(args.max_resp_body, 1234)

    def test_baseline_response_and_request_bodies_in_finding(self):
        row = {
            "method": "GET", "template": "/api/only-cookie",
            "matched_seed": "t1",
            "example_url": "http://target.test/api/only-cookie?teamId=t1",
            "http_status": "200",
        }
        job, _ = plan_jobs(
            [row], self.raws, self.profiles[:1],
            baseline_responses={
                ("GET", "/api/only-cookie?teamId=t1"): {
                    "body": '{"user_id": 1}', "content_type": "application/json",
                },
            },
        )
        finding = make_finding(
            job[0], 200, None, attacker_body='{"user_id": 1}',
            attacker_content_type="application/json",
        )
        self.assertEqual(finding["baseline_resp_body"], '{"user_id": 1}')
        self.assertEqual(finding["attacker_resp_body"], '{"user_id": 1}')
        self.assertEqual(finding["baseline_resp_content_type"], "application/json")
        self.assertEqual(finding["replaced_header_names"], ["cookie"])
        self.assertIn("Cookie", finding["baseline_request_headers"])
        self.assertEqual(finding["attacker_request_headers"]["Cookie"], "attacker=2")
        self.assertTrue(finding["body_comparison"]["equal"])
        self.assertNotIn("verdict", finding)

    def test_load_baseline_responses_from_events(self):
        events = self.dir / "report.events.csv"
        events.write_text(
            "timestamp,method,url,resp_len,resp_content_type,resp_body\n"
            '2026-01-01T00:00:00Z,GET,http://t.test/api/x?b=2&a=1,10,application/json,"{""id"":1}"\n',
            encoding="utf-8",
        )
        loaded = load_baseline_responses(str(events))
        self.assertEqual(
            loaded[("GET", "/api/x?a=1&b=2")]["body"], '{"id":1}',
        )

    def test_changed_header_names(self):
        baseline = [("Host", "t"), ("Cookie", "v"), ("X-Token", "v")]
        attacker = [("Host", "t"), ("Cookie", "a"), ("X-Other", "x")]
        self.assertEqual(changed_header_names(baseline, attacker), ["cookie", "x-other", "x-token"])

    def test_load_profiles_yaml(self):
        path = self.dir / "profiles.yaml"
        path.write_text(
            "profiles:\n"
            "  - name: attacker\n"
            "    headers:\n"
            "      Cookie: a=1\n"
            "      X-CSRF-Token: tok\n",
            encoding="utf-8",
        )
        profiles = load_profiles(str(path))
        self.assertEqual(profiles, [{
            "name": "attacker",
            "headers": {"Cookie": "a=1", "X-CSRF-Token": "tok"},
            "enabled": True,
        }])

    def test_load_profiles_enabled_flag_and_string_values(self):
        path = self.dir / "profiles.yaml"
        path.write_text(
            "profiles:\n"
            "  - name: profile_off\n"
            "    enabled: false\n"
            "    headers:\n"
            "      Cookie: b=2\n"
            "  - name: profile_on\n"
            "    enabled: true\n"
            "    headers:\n"
            "      Cookie: c=3\n"
            "  - name: string_off\n"
            "    enabled: 'false'\n"
            "    headers:\n"
            "      Cookie: d=4\n",
            encoding="utf-8",
        )
        profiles = load_profiles(str(path))
        self.assertEqual(
            [(p["name"], p["enabled"]) for p in profiles],
            [("profile_off", False), ("profile_on", True),
             ("string_off", False)],
        )

    def test_plan_jobs_skips_disabled_profile(self):
        disabled = {
            "name": "disabled",
            "headers": {"Cookie": "attacker=9"},
            "enabled": False,
        }
        jobs, _ = plan_jobs(
            self.rows, self.raws, self.profiles + [disabled],
        )
        self.assertEqual(len(jobs), 4)
        self.assertFalse(any(j["profile"] == "disabled" for j in jobs))

    def test_cli_rejects_when_all_profiles_disabled(self):
        worklist = self.dir / "worklist.csv"
        worklist.write_text(
            "method,template,body_keys,query_keys,example_url\n"
            "GET,/api/a,,,http://target.test/api/a\n",
            encoding="utf-8",
        )
        profiles = self.dir / "profiles.yaml"
        profiles.write_text(
            "profiles:\n"
            "  - name: disabled_only\n"
            "    enabled: false\n"
            "    headers:\n"
            "      Cookie: a=1\n",
            encoding="utf-8",
        )
        with mock.patch("sys.stderr"):
            code = cli.main([
                "--worklist", str(worklist),
                "--profiles", str(profiles),
                "--out", str(self.dir / "findings"),
            ])
        self.assertEqual(code, 1)


class TestReplayHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                cls.seen.append((self.path, {
                    k.lower(): v for k, v in self.headers.items()
                }))
                body = b'{"ok": true, "id": 1}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(
            target=cls.server.serve_forever, daemon=True
        ).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_send_request_conditional_headers(self):
        host = f"127.0.0.1:{self.port}"
        raw = parse_raw_request(
            f"GET /check HTTP/1.1\nHost: {host}\nCookie: victim=1\n"
            "User-Agent: ua\n"
        )
        headers, _ = build_attacker_headers(
            raw["headers"], {"Cookie": "attacker=2", "X-Extra": "no"}
        )
        status, error = send_request(
            raw, headers, f"http://{host}/check", timeout=3,
        )
        self.assertEqual(status, 200)
        self.assertIsNone(error)
        path, seen_headers = self.seen[-1]
        self.assertEqual(path, "/check")
        self.assertEqual(seen_headers["cookie"], "attacker=2")
        self.assertEqual(seen_headers["user-agent"], "ua")
        self.assertNotIn("x-extra", seen_headers)

    def test_send_request_with_body_captures_response(self):
        host = f"127.0.0.1:{self.port}"
        raw = parse_raw_request(
            f"GET /check HTTP/1.1\nHost: {host}\nCookie: victim=1\n"
        )
        status, error, body, ctype, truncated = send_request_with_body(
            raw, raw["headers"], f"http://{host}/check", timeout=3,
            max_resp_body=1024,
        )
        self.assertEqual(status, 200)
        self.assertIsNone(error)
        self.assertEqual(body, '{"ok": true, "id": 1}')
        self.assertIn("application/json", ctype)
        self.assertFalse(truncated)

    def test_connection_error_reports_error_not_status(self):
        raw = parse_raw_request(
            "GET /check HTTP/1.1\nHost: 127.0.0.1:1\nCookie: victim=1\n"
        )
        status, error = send_request(
            raw, raw["headers"], "http://127.0.0.1:1/check", timeout=1,
        )
        self.assertIsNone(status)
        self.assertTrue(error)


class TestRetryAndOutputs(unittest.TestCase):
    def test_send_with_retry_retries_then_records_error(self):
        job = {
            "method": "GET", "template": "/api/x", "seed": "1",
            "profile": "attacker", "url": "http://t.test/api/x",
            "baseline_http_status": 200, "raw": {}, "headers": [],
            "replaced_headers": 1,
        }
        calls = []

        def fake_send(*args, **kwargs):
            calls.append(1)
            return None, "TimeoutError: timed out", None, "", False

        limiter = cli.RateLimiter(0)
        with mock.patch.object(cli, "send_request_with_body", side_effect=fake_send):
            finding = cli._send_with_retry(job, limiter, 1.0, retries=2)
        self.assertEqual(len(calls), 3)
        self.assertIsNone(finding["attacker_http_status"])
        self.assertEqual(finding["error"], "TimeoutError: timed out")
        self.assertNotIn("verdict", finding)

    def test_retry_succeeds_after_error(self):
        job = {
            "method": "GET", "template": "/api/x", "seed": "1",
            "profile": "attacker", "url": "http://t.test/api/x",
            "baseline_http_status": 200, "raw": {}, "headers": [],
            "replaced_headers": 1,
        }
        responses = [
            (None, "ConnectionError: down", None, "", False),
            (403, None, '{"error": "forbidden"}', "application/json", False),
        ]

        with mock.patch.object(cli, "send_request_with_body", side_effect=responses):
            finding = cli._send_with_retry(job, cli.RateLimiter(0), 1.0, 1)
        self.assertEqual(finding["attacker_http_status"], 403)
        self.assertEqual(finding["error"], "")
        self.assertEqual(finding["attacker_resp_body"], '{"error": "forbidden"}')

    def test_write_outputs_codes_only_and_html_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, "findings")
            findings = [{
                "method": "GET", "template": "/api/<script>",
                "seed": "1", "profile": "attacker",
                "url": "http://t.test/api/1",
                "baseline_http_status": 200,
                "attacker_http_status": 403,
                "replaced_headers": 1, "replaced_header_names": ["cookie"],
                "baseline_resp_body": '{"id": 1}',
                "attacker_resp_body": '{"id": 2}',
                "body_comparison": {
                    "equal": False, "format": "json",
                    "baseline_empty": False, "attacker_empty": False,
                    "baseline_len": 9, "attacker_len": 9,
                    "diff": [{"path": "$.id", "kind": "changed"}],
                },
                "error": "",
            }]
            csv_path, json_path, html_path = cli._write_outputs(
                base, findings, {"note": "codes only"}
            )
            with open(csv_path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["baseline_http_status"], "200")
            self.assertEqual(rows[0]["attacker_http_status"], "403")
            self.assertEqual(rows[0]["body_equal"], "False")
            self.assertIn("baseline_resp_body", rows[0])
            with open(json_path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertNotIn("verdict", data["findings"][0])
            with open(html_path, encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn("&lt;script&gt;", html)
            self.assertNotIn("<script>", html)
            self.assertIn("Tidak ada verdict otomatis", html)
            self.assertIn("Baseline HTTP", html)
            self.assertIn("Request (baseline | attacker)", html)


if __name__ == "__main__":
    unittest.main()
