"""Regression tests for TUI path resolution and project root lookup."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.tui.app import _project_root
from idwatch_core.tui.data import TUIDataSource


class TestTuiPaths(unittest.TestCase):
    def test_relative_worklist_path_is_absolute(self):
        source = TUIDataSource("live", GroupingState(), worklist_path="report.csv")
        self.assertTrue(os.path.isabs(source.get_worklist_path()))
        self.assertEqual(
            source.get_findings_path(),
            os.path.join(os.path.dirname(os.path.abspath("report.csv")),
                         "findings.html"),
        )

    def test_findings_json_path_and_load(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            worklist = os.path.join(tmp, "report.csv")
            findings = {
                "findings": [
                    {"method": "GET", "template": "/api/x/{id}", "profile": "p"},
                    "broken",
                ]
            }
            with open(os.path.join(tmp, "findings.json"), "w", encoding="utf-8") as fh:
                json.dump(findings, fh)
            source = TUIDataSource(
                "viewer", GroupingState(), worklist_path=worklist,
            )
            self.assertEqual(
                source.get_findings_json_path(),
                os.path.join(tmp, "findings.json"),
            )
            self.assertEqual(
                source.get_bodies_dir(),
                os.path.join(tmp, "report.bodies"),
            )
            self.assertEqual(
                source.get_events_path(),
                os.path.join(tmp, "report.events.csv"),
            )
            loaded = source.load_findings()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["template"], "/api/x/{id}")

    def test_write_worklist_writes_current_groups(self):
        import csv
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            worklist = os.path.join(tmp, "report.csv")
            state = GroupingState()
            state.add_event(
                timestamp="2026-12-20T00:00:00Z",
                method="POST",
                url="http://target.test/api/orders/1042",
                http_status=200,
                resp_len=100,
                source="proxy",
                template="/api/orders/{id}",
                locations={"path"},
                matched_seeds={"1042"},
                body_keys=(),
                query_keys=(),
                body_template="",
                example_body="",
                tags={"BOLA-candidate"},
            )
            source = TUIDataSource(
                "viewer", state, worklist_path=worklist,
            )
            written = source.write_worklist()
            self.assertEqual(written, worklist)
            with open(worklist, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["template"], "/api/orders/{id}")

    def test_project_root_contains_autorize_package(self):
        root = _project_root()
        self.assertTrue(
            os.path.exists(os.path.join(root, "autorize", "autorize.py")),
            root,
        )
        self.assertTrue(
            os.path.exists(os.path.join(root, "idwatch.py")),
            root,
        )


if __name__ == "__main__":
    unittest.main()
