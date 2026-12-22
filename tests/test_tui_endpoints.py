"""TUI Endpoints screen regression tests: Notes column replaces HTTP."""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.tui.widgets import BolaTable
from textual.widgets import Static


def _add_group(state, index, method="GET"):
    return state.add_event(
        timestamp="2026-01-01T00:00:00Z", method=method,
        url=f"http://target.test/api/items/{index}",
        http_status=200, resp_len=800, source="proxy",
        template=f"/api/items/{index}", locations={"path"},
        matched_seeds={"1"}, body_keys=(), query_keys=(),
        body_template="", example_body="", tags=set(),
    )


class TestEndpointsScreen(unittest.TestCase):
    def test_notes_column_replaces_http(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                state = GroupingState()
                group = state.add_event(
                    timestamp="2026-01-01T00:00:00Z", method="GET",
                    url="http://target.test/api/items/1",
                    http_status=200, resp_len=800, source="proxy",
                    template="/api/items/{id}", locations={"path"},
                    matched_seeds={"1"}, body_keys=(), query_keys=(),
                    body_template="", example_body="", tags=set(),
                )
                group.notes = "cek BOLA manual"
                source = TUIDataSource(
                    "live", state,
                    worklist_path=os.path.join(tmp, "report.csv"),
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    table = app.screen.query_one("#table", BolaTable)
                    columns = [str(c.label) for c in table.columns.values()]
                    self.assertEqual(
                        columns,
                        ["#", "Method", "Path", "Loc", "Seeds", "Notes"],
                    )
                    self.assertNotIn("HTTP", columns)
                    row = [str(cell) for cell in table.get_row_at(1)]
                    self.assertIn("GET", row)
                    self.assertTrue(
                        any("cek BOLA" in cell for cell in row), row,
                    )

        asyncio.run(run())

    def test_shift_arrow_multiselect_and_bulk_status(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                state = GroupingState()
                for index in (1, 2, 3):
                    _add_group(state, index)
                source = TUIDataSource(
                    "live", state,
                    worklist_path=os.path.join(tmp, "report.csv"),
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    screen = app.screen
                    table = screen.query_one("#table", BolaTable)
                    # rows: header + 3 group rows; cursor starts on first group.
                    self.assertEqual(table.row_count, 4)
                    self.assertEqual(table.cursor_row, 1)

                    await pilot.press("shift+down")
                    await pilot.pause()
                    selected = table.get_selected_groups()
                    self.assertEqual(len(selected), 2)
                    footer = str(screen.query_one("#footer-msg", Static).content)
                    self.assertIn("Selected: 2", footer)

                    await pilot.press("x")
                    await pilot.pause()
                    # StatusSelectModal starts on current TODO; move to VULN.
                    await pilot.press("down")
                    await pilot.press("enter")
                    await pilot.pause()

                    statuses = sorted(g.status for g in state.groups.values())
                    self.assertEqual(statuses, ["TODO", "VULN", "VULN"])
                    self.assertEqual(table.get_selected_groups(), [])

        asyncio.run(run())

    def test_shift_up_and_escape_clear_selection(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                state = GroupingState()
                for index in (1, 2, 3):
                    _add_group(state, index)
                source = TUIDataSource(
                    "live", state,
                    worklist_path=os.path.join(tmp, "report.csv"),
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    table = app.screen.query_one("#table", BolaTable)
                    await pilot.press("down")
                    await pilot.pause()
                    self.assertEqual(table.cursor_row, 2)
                    await pilot.press("shift+up")
                    await pilot.pause()
                    self.assertEqual(len(table.get_selected_groups()), 2)

                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertEqual(table.get_selected_groups(), [])

        asyncio.run(run())

    def test_ctrl_a_home_end_selection_and_highlight(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                state = GroupingState()
                for index in (1, 2, 3):
                    _add_group(state, index)
                source = TUIDataSource(
                    "live", state,
                    worklist_path=os.path.join(tmp, "report.csv"),
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    table = app.screen.query_one("#table", BolaTable)

                    await pilot.press("shift+end")
                    await pilot.pause()
                    self.assertEqual(len(table.get_selected_groups()), 3)

                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertEqual(table.get_selected_groups(), [])

                    await pilot.press("up")
                    await pilot.pause()
                    await pilot.press("shift+home")
                    await pilot.pause()
                    self.assertEqual(len(table.get_selected_groups()), 2)

                    await pilot.press("escape")
                    await pilot.pause()
                    await pilot.press("ctrl+a")
                    await pilot.pause()
                    self.assertEqual(len(table.get_selected_groups()), 3)
                    styles = " ".join(
                        str(span.style)
                        for cell in table.get_row_at(1)
                        for span in getattr(cell, "spans", [])
                    )
                    self.assertIn("3a3f5a", styles)

                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertEqual(table.get_selected_groups(), [])

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
