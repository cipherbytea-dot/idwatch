"""Events screen regression tests: cursor stays put + reason detail panel."""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.cli import _raw_response_text
from idwatch_core.grouping import GroupingState
from idwatch_core.report import build_raw_request
from idwatch_core.seeds import SeedStore
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.tui.widgets import EventLog
from textual.containers import VerticalScroll
from textual.widgets import Static


def _event(row, matched=True, reason="", seed="1042", resp_len=900):
    return {
        "timestamp": f"2026-01-01T00:00:{row:02d}Z",
        "method": "GET",
        "template": f"/api/items/{row}",
        "url": f"https://target.test/api/items/{row}",
        "http_status": 200,
        "seed": seed if matched else "",
        "tags": "",
        "matched": matched,
        "reason": reason,
        "resp_len": resp_len,
        "req_text": f"GET /api/items/{row} HTTP/1.1\nHost: target.test",
        "resp_text": (
            f"HTTP 200  resp_len={resp_len}\n"
            f"Content-Type: application/json\n\n{{\"ok\": true}}"
        ),
    }


class TestEventsScreen(unittest.TestCase):
    def _source(self, tmp):
        state = GroupingState()
        return TUIDataSource(
            "live", state,
            scopes=["https://target.test/api"],
            seed_store=SeedStore(os.path.join(tmp, "ids.txt"), ["1042"]),
            worklist_path=os.path.join(tmp, "report.csv"),
        )

    def test_cursor_not_yanked_to_bottom(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                source = self._source(tmp)
                for i in range(5):
                    source.record_event(_event(i))
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    app.action_show_events()
                    await pilot.pause()
                    screen = app.screen
                    log = screen.query_one("#events", EventLog)
                    self.assertEqual(log.row_count, 5)

                    # Simulate user click / arrow moving the cursor.
                    log.move_cursor(row=1)
                    await pilot.pause()
                    self.assertFalse(screen.follow)

                    # Idle refresh ticks must not move the cursor.
                    for _ in range(3):
                        screen.refresh_from_source()
                        await pilot.pause()
                    self.assertEqual(log.cursor_row, 1)

                    # New event while paused must not move the cursor either.
                    source.record_event(_event(9))
                    screen.refresh_from_source()
                    await pilot.pause()
                    self.assertEqual(log.cursor_row, 1)

                    # Re-enable follow; next new event snaps to bottom.
                    await pilot.press("f")
                    await pilot.pause()
                    self.assertTrue(screen.follow)
                    source.record_event(_event(10))
                    screen.refresh_from_source()
                    await pilot.pause()
                    self.assertEqual(log.cursor_row, log.row_count - 1)

        asyncio.run(run())

    def test_detail_toggle_enter_and_reasons(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                source = self._source(tmp)
                source.record_event(_event(1, matched=False, reason="out-of-scope"))
                source.record_event(_event(2, matched=False, reason="small-response", resp_len=512))
                source.record_event(_event(3, matched=False, reason="no-seed"))
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    app.action_show_events()
                    await pilot.pause()
                    screen = app.screen
                    log = screen.query_one("#events", EventLog)
                    wrap = screen.query_one("#event-detail-wrap")
                    detail = screen.query_one("#event-detail", Static)
                    self.assertTrue(wrap.has_class("hidden"))

                    # Enter shows the panel for the selected event.
                    await pilot.press("enter")
                    await pilot.pause()
                    self.assertFalse(wrap.has_class("hidden"))
                    log.move_cursor(row=0)
                    await pilot.pause()
                    text = str(detail.content)
                    self.assertIn("out-of-scope", text)
                    self.assertIn("https://target.test/api", text)

                    log.move_cursor(row=1)
                    await pilot.pause()
                    text = str(detail.content)
                    self.assertIn("small-response", text)
                    self.assertIn("512 byte", text)

                    log.move_cursor(row=2)
                    await pilot.pause()
                    text = str(detail.content)
                    self.assertIn("no-seed", text)
                    self.assertIn("1042", text)
                    self.assertIn("https://target.test/api/items/3", text)

                    # Enter again hides the panel.
                    await pilot.press("enter")
                    await pilot.pause()
                    self.assertTrue(wrap.has_class("hidden"))

        asyncio.run(run())

    def test_detail_shows_raw_request_response_and_scrolls(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                source = self._source(tmp)
                raw_req = (
                    'POST /api/items HTTP/1.1\r\nHost: target.test\r\n'
                    'Content-Type: application/json\r\n\r\n'
                    '{"id": 1,   "raw": true}'
                )
                raw_resp = (
                    "HTTP 201  resp_len=20000\n"
                    "Content-Type: application/json\n\n"
                    '{"data":"' + ("x" * 4000) + '"}'
                )
                event = _event(1)
                event["req_text"] = raw_req
                event["resp_text"] = raw_resp
                source.record_event(event)
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    app.action_show_events()
                    await pilot.pause()
                    await pilot.press("enter")
                    await pilot.pause()
                    screen = app.screen
                    req_static = screen.query_one("#event-req-body", Static)
                    resp_static = screen.query_one("#event-resp-body", Static)
                    # Raw, complete, not pretty-printed or truncated.
                    self.assertEqual(
                        str(req_static.content), raw_req.replace("\r\n", "\n"),
                    )
                    self.assertEqual(str(resp_static.content), raw_resp)

                    resp_pane = screen.query_one("#event-resp-pane", VerticalScroll)
                    self.assertGreater(resp_pane.max_scroll_y, 0)
                    await pilot.press("right")
                    await pilot.pause()
                    self.assertEqual(app.focused, resp_pane)
                    before = resp_pane.scroll_y
                    await pilot.press("pagedown")
                    await pilot.pause()
                    self.assertGreater(resp_pane.scroll_y, before)

        asyncio.run(run())

    def test_live_raw_text_helpers_keep_body_verbatim(self):
        body = '{"x": "' + ("y" * 5000) + '"}'
        event = {
            "status": 200, "resp_len": 5000,
            "resp_content_type": "application/json", "resp_body": body,
        }
        text = _raw_response_text(event)
        self.assertIn(body, text)
        self.assertIn("resp_len=5000", text)
        raw = "POST /x HTTP/1.1\r\nHost: t\r\n\r\n" + body
        self.assertEqual(
            build_raw_request({"raw_request": raw}), raw,
        )


if __name__ == "__main__":
    unittest.main()
