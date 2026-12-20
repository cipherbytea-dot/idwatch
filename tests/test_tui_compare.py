"""Compare screen tests: check marks, sidecar persistence, selectable text."""
import asyncio
import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.status import finding_key_of
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.tui.screens import CompareScreen
from textual.selection import SELECT_ALL
from textual.widgets import Static


def _write_fixture(tmp):
    worklist = os.path.join(tmp, "report.csv")
    with open(worklist, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "method", "template", "body_keys", "query_keys", "example_url",
        ])
        writer.writerow([
            "GET", "/api/orders/{id}", "user_id", "teamId",
            "http://target.test/api/orders/1042?teamId=7",
        ])
    finding = {
        "method": "GET",
        "template": "/api/orders/{id}",
        "seed": "1042",
        "profile": "attacker_full",
        "url": "http://target.test/api/orders/1042?teamId=7",
        "baseline_http_status": 200,
        "attacker_http_status": 200,
        "baseline_request_headers": {"Cookie": "victim-cookie"},
        "attacker_request_headers": {"Cookie": "attacker-cookie"},
        "baseline_request_body": "",
        "attacker_request_body": "",
        "baseline_resp_body": json.dumps({"owner": "victim"}),
        "attacker_resp_body": json.dumps({"owner": "attacker"}),
        "baseline_resp_content_type": "application/json",
        "attacker_resp_content_type": "application/json",
        "replaced_header_names": ["cookie"],
        "body_comparison": {
            "equal": False, "format": "json",
            "baseline_empty": False, "attacker_empty": False,
            "diff": [{"path": "$.owner", "kind": "changed",
                      "baseline": "victim", "attacker": "attacker"}],
            "attacker_available": True,
        },
        "error": "",
    }
    with open(os.path.join(tmp, "findings.json"), "w", encoding="utf-8") as fh:
        json.dump({"meta": {}, "findings": [finding]}, fh)
    return worklist, finding


class TestCompareCheckAndSelection(unittest.TestCase):
    def test_enter_toggles_check_and_persists_sidecar(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                worklist, finding = _write_fixture(tmp)
                source = TUIDataSource(
                    "viewer", GroupingState(), worklist_path=worklist,
                )
                loaded = source.load_findings()
                self.assertEqual(loaded[0]["body_keys"], ["user_id"])
                self.assertEqual(loaded[0]["query_keys"], ["teamId"])
                self.assertFalse(loaded[0]["checked"])
                expected_key = finding_key_of({
                    "method": "GET", "template": "/api/orders/{id}",
                    "body_keys": ["user_id"], "query_keys": ["teamId"],
                })

                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.press("5")
                    await pilot.pause()
                    screen = app.screen
                    self.assertIsInstance(screen, CompareScreen)
                    table = screen.query_one("#compare-table")
                    columns = [str(c.label) for c in table.columns.values()]
                    self.assertEqual(
                        columns,
                        ["#", "Method", "Template", "Profile",
                         "Base", "Atk", "Check", "Body"],
                    )
                    row = [str(cell) for cell in table.get_row_at(0)]
                    self.assertEqual(row[6], "\u2610")
                    await pilot.press("enter")
                    await pilot.pause()
                    row = [str(cell) for cell in table.get_row_at(0)]
                    self.assertEqual(row[6], "\u2713")

                    status_path = source.get_findings_status_path()
                    self.assertEqual(
                        status_path,
                        os.path.join(tmp, "findings.status.csv"),
                    )
                    with open(status_path, newline="", encoding="utf-8") as fh:
                        rows = list(csv.DictReader(fh))
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]["group_key"], expected_key)
                    self.assertEqual(rows[0]["checked"], "true")
                    self.assertTrue(rows[0]["updated_at"])

                    # Selection works on rendered baseline/diff Text widgets.
                    left = screen.query_one("#compare-baseline", Static)
                    selected = left.get_selection(SELECT_ALL)
                    self.assertIsNotNone(selected)
                    self.assertIn("victim-cookie", selected[0])
                    self.assertIn("victim", selected[0])
                    diff = screen.query_one("#compare-diff", Static)
                    diff_selected = diff.get_selection(SELECT_ALL)
                    self.assertIsNotNone(diff_selected)
                    self.assertIn("BODY COMPARISON", diff_selected[0])

                    # Ctrl+C copies active selection instead of quitting.
                    screen.selections = {left: SELECT_ALL}
                    copied = []
                    quits = []
                    app.copy_to_clipboard = lambda text: copied.append(text)
                    app.action_quit_app = lambda: quits.append(True)
                    await pilot.press("ctrl+c")
                    await pilot.pause()
                    self.assertEqual(len(copied), 1)
                    self.assertIn("victim-cookie", copied[0])
                    self.assertEqual(quits, [])
                    self.assertTrue(app.is_running)

                    # Enter again unchecks and persists false.
                    await pilot.press("enter")
                    await pilot.pause()
                    row = [str(cell) for cell in table.get_row_at(0)]
                    self.assertEqual(row[6], "\u2610")
                    with open(status_path, newline="", encoding="utf-8") as fh:
                        rows = list(csv.DictReader(fh))
                    self.assertEqual(rows[0]["checked"], "false")

                # Re-open a fresh session: check mark auto-loads from sidecar.
                source2 = TUIDataSource(
                    "viewer", GroupingState(), worklist_path=worklist,
                )
                source2.set_finding_checked(source2.load_findings()[0], True)
                source3 = TUIDataSource(
                    "viewer", GroupingState(), worklist_path=worklist,
                )
                reloaded = source3.load_findings()
                self.assertTrue(reloaded[0]["checked"])
                # Check key matches the original finding even though older
                # findings.json lacked body_keys/query_keys.
                self.assertEqual(
                    finding_key_of(reloaded[0]), expected_key,
                )

        asyncio.run(run())

    def test_divider_between_unchecked_and_checked(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                worklist = os.path.join(tmp, "report.csv")
                with open(worklist, "w", newline="", encoding="utf-8") as fh:
                    writer = csv.writer(fh)
                    writer.writerow([
                        "method", "template", "body_keys", "query_keys",
                        "example_url",
                    ])
                    writer.writerow([
                        "GET", "/api/unchecked/{id}", "", "",
                        "http://target.test/api/unchecked/1",
                    ])
                    writer.writerow([
                        "GET", "/api/checked/{id}", "", "",
                        "http://target.test/api/checked/2",
                    ])
                findings = {
                    "meta": {},
                    "findings": [
                        {
                            "method": "GET",
                            "template": "/api/checked/{id}",
                            "profile": "p",
                            "url": "http://target.test/api/checked/2",
                            "baseline_http_status": 200,
                            "attacker_http_status": 200,
                            "baseline_resp_body": "checked",
                            "attacker_resp_body": "checked",
                        },
                        {
                            "method": "GET",
                            "template": "/api/unchecked/{id}",
                            "profile": "p",
                            "url": "http://target.test/api/unchecked/1",
                            "baseline_http_status": 200,
                            "attacker_http_status": 200,
                            "baseline_resp_body": "unchecked",
                            "attacker_resp_body": "unchecked",
                        },
                    ],
                }
                with open(
                    os.path.join(tmp, "findings.json"), "w",
                    encoding="utf-8",
                ) as fh:
                    json.dump(findings, fh)
                source = TUIDataSource(
                    "viewer", GroupingState(), worklist_path=worklist,
                )
                loaded = source.load_findings()
                checked = next(
                    item for item in loaded
                    if item["template"] == "/api/checked/{id}"
                )
                source.set_finding_checked(checked, True)

                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.press("5")
                    await pilot.pause()
                    screen = app.screen
                    table = screen.query_one("#compare-table")
                    self.assertEqual(table.row_count, 3)
                    row0 = [str(cell) for cell in table.get_row_at(0)]
                    row1 = [str(cell) for cell in table.get_row_at(1)]
                    row2 = [str(cell) for cell in table.get_row_at(2)]
                    self.assertEqual(row0[1], "GET")
                    self.assertIn("SUDAH DI-CHECK", row1[2])
                    self.assertEqual(row2[6], "\u2713")

                    # j/k skip the divider row.
                    await pilot.press("j")
                    await pilot.pause()
                    self.assertEqual(table.cursor_row, 2)
                    await pilot.press("k")
                    await pilot.pause()
                    self.assertEqual(table.cursor_row, 0)

        asyncio.run(run())

    def test_enter_preserves_scroll_position(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                worklist = os.path.join(tmp, "report.csv")
                findings = []
                with open(worklist, "w", newline="", encoding="utf-8") as fh:
                    writer = csv.writer(fh)
                    writer.writerow([
                        "method", "template", "body_keys", "query_keys",
                        "example_url",
                    ])
                    for i in range(14):
                        template = f"/api/x/{i}"
                        url = f"http://target.test/api/x/{i}"
                        writer.writerow(["GET", template, "", "", url])
                        findings.append({
                            "method": "GET",
                            "template": template,
                            "profile": "p",
                            "url": url,
                            "baseline_http_status": 200,
                            "attacker_http_status": 200,
                            "baseline_resp_body": "a",
                            "attacker_resp_body": "a",
                        })
                with open(
                    os.path.join(tmp, "findings.json"), "w",
                    encoding="utf-8",
                ) as fh:
                    json.dump({"meta": {}, "findings": findings}, fh)
                source = TUIDataSource(
                    "viewer", GroupingState(), worklist_path=worklist,
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.press("5")
                    await pilot.pause()
                    screen = app.screen
                    table = screen.query_one("#compare-table")
                    table.move_cursor(row=10, animate=False)
                    await pilot.pause()
                    before_scroll = table.scroll_y
                    before_cursor = table.cursor_row
                    self.assertGreater(before_scroll, 0)

                    await pilot.press("enter")
                    await pilot.pause()
                    self.assertEqual(table.scroll_y, before_scroll)
                    self.assertGreater(table.cursor_row, before_cursor)
                    self.assertEqual(
                        str(table.get_row_at(table.cursor_row)[6]),
                        "\u2713",
                    )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
