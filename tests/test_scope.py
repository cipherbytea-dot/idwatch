"""Tests for allow/deny scope lists and the ScopeOverlay UI."""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.scope import ScopeStore
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.tui.screens import ScopeOverlay


class TestScopeDeny(unittest.TestCase):
    def test_deny_overrides_allow_and_legacy_file_still_allows(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, "report")
            with open(base + ".scope.txt", "w", encoding="utf-8") as fh:
                fh.write(
                    "vercel.com\n"
                    "https://api.target.test/v1\n"
                    "# deny\n"
                    "!staging.vercel.com\n"
                    "!https://api.target.test/v1/internal\n"
                )
            store = ScopeStore(base, [])
            self.assertTrue(store.has_rules())
            self.assertTrue(store.match("https://www.vercel.com/api/x"))
            self.assertFalse(store.match("https://staging.vercel.com/api/x"))
            self.assertTrue(store.match("https://api.target.test/v1/orders"))
            self.assertFalse(
                store.match("https://api.target.test/v1/internal/x")
            )
            self.assertFalse(store.match("https://api.target.test/v1x"))
            self.assertEqual(
                store.match_scope("https://www.vercel.com/api/x"),
                "vercel.com",
            )
            self.assertIsNone(
                store.match_scope("https://staging.vercel.com/api/x")
            )

    def test_add_edit_remove_persist_allow_and_deny(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, "report")
            open(base + ".scope.txt", "w").close()
            store = ScopeStore(base, ["target.test"])
            ok, _ = store.add("good.test")
            self.assertTrue(ok)
            ok, _ = store.add("evil.test", kind="deny")
            self.assertTrue(ok)
            # Leading ! on deny input is accepted and normalized.
            ok, _ = store.add("!bad.test", kind="deny")
            self.assertTrue(ok)

            with open(base + ".scope.txt", encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("good.test", text)
            self.assertIn("# deny", text)
            self.assertIn("!evil.test", text)
            self.assertIn("!bad.test", text)
            self.assertNotIn("!good.test", text)

            reloaded = ScopeStore(base, [])
            self.assertEqual(reloaded.raw_values("allow"), ["good.test"])
            self.assertEqual(
                sorted(reloaded.raw_values("deny")),
                ["bad.test", "evil.test"],
            )
            self.assertFalse(reloaded.match("https://evil.test/x"))
            self.assertTrue(reloaded.match("https://good.test/x"))

            # Edit/remove target the requested section only.
            ok, _ = store.edit(0, "evil2.test", kind="deny")
            self.assertTrue(ok)
            self.assertIn("evil2.test", store.raw_values("deny"))
            ok, _ = store.remove(0, kind="deny")
            self.assertTrue(ok)
            self.assertFalse(store.match("https://evil2.test/x"))

            deny_only_base = os.path.join(tmp, "deny_only")
            with open(deny_only_base + ".scope.txt", "w", encoding="utf-8") as fh:
                fh.write("# deny\n!onlydeny.test\n")
            deny_only = ScopeStore(deny_only_base, [])
            self.assertFalse(deny_only.has_rules())
            self.assertFalse(deny_only.match("https://onlydeny.test/x"))

    def test_scope_overlay_adds_deny_scope_via_tab(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                base = os.path.join(tmp, "report")
                open(base + ".scope.txt", "w").close()
                store = ScopeStore(base, ["target.test"])
                source = TUIDataSource(
                    "live", GroupingState(), scope_store=store,
                    worklist_path=base + ".csv",
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.press("o")
                    await pilot.pause()
                    overlay = app.screen
                    self.assertIsInstance(overlay, ScopeOverlay)
                    self.assertEqual(overlay.focused_section, "allow")

                    await pilot.press("tab")
                    await pilot.pause()
                    self.assertEqual(overlay.focused_section, "deny")

                    await pilot.press("a")
                    await pilot.pause()
                    await pilot.press(
                        "e", "v", "i", "l", ".", "t", "e", "s", "t",
                    )
                    await pilot.press("enter")
                    await pilot.pause()

                    self.assertEqual(store.raw_values("deny"), ["evil.test"])
                    self.assertFalse(store.match("https://evil.test/x"))
                    self.assertTrue(store.match("https://target.test/x"))
                    with open(base + ".scope.txt", encoding="utf-8") as fh:
                        self.assertIn("!evil.test", fh.read())

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
