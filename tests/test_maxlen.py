"""Tests for configurable length limits (BASE.maxlen) and TUI key `l`."""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.maxlen import (
    MIN_GET_RESP_LEN_DEFAULT, MaxLenConfig,
)
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.utils import MAX_BODY_DEFAULT
from textual.widgets import Input


class TestMaxLenConfig(unittest.TestCase):
    def test_missing_file_uses_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.maxlen")
            config = MaxLenConfig.load(path)
            self.assertEqual(config.max_body, MAX_BODY_DEFAULT)
            self.assertEqual(
                config.min_get_resp_len, MIN_GET_RESP_LEN_DEFAULT,
            )
            self.assertEqual(config.min_get_resp_len, 700)

    def test_set_persists_and_reloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.maxlen")
            config = MaxLenConfig.load(path)
            saved = config.set(max_body=12345, min_get_resp_len=900)
            self.assertEqual(
                saved, {"max_body": 12345, "min_get_resp_len": 900},
            )
            reloaded = MaxLenConfig.load(path)
            self.assertEqual(reloaded.max_body, 12345)
            self.assertEqual(reloaded.min_get_resp_len, 900)

    def test_invalid_values_rejected_without_changing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.maxlen")
            config = MaxLenConfig.load(path)
            with self.assertRaises(ValueError):
                config.set(max_body=0)
            with self.assertRaises(ValueError):
                config.set(min_get_resp_len=-1)
            self.assertEqual(config.max_body, MAX_BODY_DEFAULT)
            self.assertEqual(config.min_get_resp_len, 700)

    def test_malformed_file_keys_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.maxlen")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# comment\nmax_body=abc\nmin_get_resp_len=850\n")
            config = MaxLenConfig.load(path)
            self.assertEqual(config.max_body, MAX_BODY_DEFAULT)
            self.assertEqual(config.min_get_resp_len, 850)


class TestTuiMaxLen(unittest.TestCase):
    def test_datasource_edits_base_maxlen(self):
        with tempfile.TemporaryDirectory() as tmp:
            worklist = os.path.join(tmp, "report.csv")
            source = TUIDataSource(
                "viewer", GroupingState(), worklist_path=worklist,
            )
            self.assertEqual(
                source.get_maxlen_path(),
                os.path.join(tmp, "report.maxlen"),
            )
            self.assertEqual(
                source.get_maxlen(),
                {"max_body": 65536, "min_get_resp_len": 700},
            )
            source.set_maxlen(max_body=10000, min_get_resp_len=950)
            self.assertTrue(os.path.exists(source.get_maxlen_path()))
            reloaded = MaxLenConfig.load(source.get_maxlen_path())
            self.assertEqual(reloaded.max_body, 10000)
            self.assertEqual(reloaded.min_get_resp_len, 950)

    def test_modal_key_l_saves_limits(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                worklist = os.path.join(tmp, "report.csv")
                source = TUIDataSource(
                    "live", GroupingState(), worklist_path=worklist,
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.press("l")
                    await pilot.pause()
                    body_input = app.screen.query_one(
                        "#maxlen-body", Input,
                    )
                    get_input = app.screen.query_one(
                        "#maxlen-get", Input,
                    )
                    self.assertEqual(body_input.value, "65536")
                    self.assertEqual(get_input.value, "700")
                    body_input.value = "20480"
                    get_input.value = "1200"
                    await pilot.press("enter")
                    await pilot.pause()
                    self.assertEqual(
                        source.get_maxlen(),
                        {"max_body": 20480, "min_get_resp_len": 1200},
                    )
                    reloaded = MaxLenConfig.load(source.get_maxlen_path())
                    self.assertEqual(reloaded.max_body, 20480)
                    self.assertEqual(reloaded.min_get_resp_len, 1200)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
