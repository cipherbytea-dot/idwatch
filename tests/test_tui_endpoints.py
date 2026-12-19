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


if __name__ == "__main__":
    unittest.main()
