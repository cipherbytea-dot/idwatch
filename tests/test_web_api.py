"""Regression tests for idwatch web API."""
import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from idwatch_core.web.api import create_app


def _write_fixture(tmp):
    """Write a minimal idwatch report fixture."""
    base = os.path.join(tmp, "report")
    # events.csv
    with open(base + ".events.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([
            "timestamp", "method", "url", "http_status", "resp_len",
            "source", "content_type", "resp_content_type", "id_location",
            "locations", "template", "matched_seed", "body_keys",
            "query_keys", "body_template", "example_body", "tags",
            "example_url",
        ])
        w.writerow([
            "2026-12-20T00:00:00Z", "GET",
            "http://target.test/api/orders/1042?teamId=7", "200", "120",
            "proxy", "application/json", "application/json", "query",
            "query", "/api/orders/{id}", "1042", "", "teamId", "",
            "", "BOLA-candidate",
            "http://target.test/api/orders/1042?teamId=7",
        ])
        w.writerow([
            "2026-12-20T00:00:01Z", "POST",
            "http://target.test/api/items/42", "201", "80",
            "proxy", "application/json", "application/json", "path",
            "path", "/api/items/{id}", "42", "", "", "",
            "", "BOLA-candidate",
            "http://target.test/api/items/42",
        ])
    # findings.json
    findings = [
        {
            "method": "GET",
            "template": "/api/orders/{id}",
            "profile": "Second Account",
            "url": "http://target.test/api/orders/1042?teamId=7",
            "seed": "1042",
            "checked": False,
            "baseline_http_status": 200,
            "attacker_http_status": 200,
            "baseline_request_headers": {},
            "attacker_request_headers": {},
            "baseline_request_body": "",
            "attacker_request_body": "",
            "baseline_resp_body": '{"owner": "victim"}',
            "attacker_resp_body": '{"owner": "attacker"}',
            "replaced_header_names": [],
            "body_comparison": {
                "equal": False, "format": "json",
                "baseline_empty": False, "attacker_empty": False,
                "diff": [{"path": "$.owner", "kind": "changed",
                          "baseline": "victim", "attacker": "attacker"}],
                "attacker_available": True,
            },
            "error": "",
        },
        {
            "method": "POST",
            "template": "/api/items/{id}",
            "profile": "Second Account",
            "url": "http://target.test/api/items/42",
            "seed": "42",
            "checked": True,
            "baseline_http_status": 201,
            "attacker_http_status": 201,
            "baseline_request_headers": {},
            "attacker_request_headers": {},
            "baseline_request_body": "",
            "attacker_request_body": "",
            "baseline_resp_body": '{"id": 42}',
            "attacker_resp_body": '{"id": 42}',
            "replaced_header_names": [],
            "body_comparison": {"equal": True, "format": "json",
                                "baseline_empty": False, "attacker_empty": False,
                                "diff": [], "attacker_available": True},
            "error": "",
        },
    ]
    with open(_sibling(base, "findings.json"), "w", encoding="utf-8") as fh:
        json.dump({"meta": {}, "findings": findings}, fh)
    # findings.status.csv
    with open(_sibling(base, "findings.status.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group_key", "checked", "updated_at"])
        w.writerow(["POST|/api/items/{id}||", "true", "2026-12-20T00:00:00Z"])
    # scope.txt
    with open(base + ".scope.txt", "w", encoding="utf-8") as fh:
        fh.write("target.test\n")
    # ids.txt
    with open(os.path.join(os.path.dirname(base), "ids.txt"), "w", encoding="utf-8") as fh:
        fh.write("1042\n42\n")
    # sitemap.csv
    with open(base + ".sitemap.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["node", "depth", "methods", "endpoints", "todo", "tested", "vuln", "safe", "skip"])
        w.writerow(["api", 1, "", "", "", "", "", "", ""])
    return base


def _sibling(base, filename):
    parent = os.path.dirname(os.path.abspath(base))
    return os.path.join(parent, filename)


class TestWebAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = _write_fixture(self.tmp.name)
        self.app = create_app(self.base)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_index_serves_html(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers.get("content-type", ""))

    def test_endpoints_list(self):
        r = self.client.get("/api/endpoints")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["method"], "GET")
        self.assertEqual(data[0]["template"], "/api/orders/{id}")
        self.assertEqual(data[0]["matched_seed"], "1042")
        self.assertIn("key", data[0])

    def test_endpoint_detail(self):
        r = self.client.get("/api/endpoints")
        key = r.json()[0]["key"]
        r = self.client.get("/api/endpoint", params={"key": key})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["template"], "/api/orders/{id}")

    def test_endpoint_detail_not_found(self):
        r = self.client.get("/api/endpoint", params={"key": "INVALID|KEY"})
        self.assertEqual(r.status_code, 404)

    def test_findings_list(self):
        r = self.client.get("/api/findings")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(len(data), 2)
        checked = [f for f in data if f["checked"]]
        unchecked = [f for f in data if not f["checked"]]
        self.assertEqual(len(checked), 1)
        self.assertEqual(len(unchecked), 1)

    def test_toggle_check(self):
        r = self.client.get("/api/findings")
        unchecked = [f for f in r.json() if not f["checked"]][0]
        key = unchecked["key"]

        r = self.client.post("/api/findings/check", params={"key": key})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["checked"])

        r = self.client.get("/api/findings")
        item = next(f for f in r.json() if f["key"] == key)
        self.assertTrue(item["checked"])

    def test_toggle_check_not_found(self):
        r = self.client.post("/api/findings/check", params={"key": "INVALID|KEY"})
        self.assertEqual(r.status_code, 404)

    def test_scope_list(self):
        r = self.client.get("/api/scope")
        self.assertEqual(r.status_code, 200)
        self.assertIn("target.test", r.json()["scope"])

    def test_seeds_list(self):
        r = self.client.get("/api/seeds")
        self.assertEqual(r.status_code, 200)
        self.assertIn("1042", r.json()["seeds"])
        self.assertIn("42", r.json()["seeds"])

    def test_coverage(self):
        r = self.client.get("/api/coverage")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.json()), 1)

    def test_sitemap(self):
        r = self.client.get("/api/sitemap")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json(), list)

    def test_events(self):
        r = self.client.get("/api/events")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 2)


if __name__ == "__main__":
    unittest.main()
