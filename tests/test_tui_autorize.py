"""Regression tests for TUI Shift+A autorize path wiring and notifications."""
import asyncio
import csv
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.status import finding_key_of
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.tui.screens import AttackerProfileModal, ProfileEditorModal
from textual.widgets import Checkbox


class _FakeProc:
    def poll(self):
        return None

    def wait(self):
        return 0


class TestAutorizeBackground(unittest.TestCase):
    def test_command_uses_report_bodies_and_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            worklist = os.path.join(tmp, "report.csv")
            with open(worklist, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow([
                    "method", "template", "body_keys", "query_keys",
                    "example_url",
                ])
                writer.writerow([
                    "GET", "/api/orders/{id}", "", "",
                    "http://target.test/api/orders/1042",
                ])
            profiles = os.path.join(tmp, "profiles.yaml")
            with open(profiles, "w", encoding="utf-8") as fh:
                fh.write("profiles: []\n")
            source = TUIDataSource(
                "viewer", GroupingState(),
                worklist_path=worklist,
                profiles_file=profiles,
            )
            app = IdWatchApp(source)
            app._blocked_for_edit_key = lambda: False
            app.notify = lambda *args, **kwargs: None
            app.call_from_thread = lambda *args, **kwargs: None

            with mock.patch(
                "idwatch_core.tui.app.subprocess.Popen",
                return_value=_FakeProc(),
            ) as popen:
                app.run_autorize_background()

            cmd = popen.call_args[0][0]
            self.assertIn("--bodies-dir", cmd)
            self.assertEqual(
                cmd[cmd.index("--bodies-dir") + 1],
                source.get_bodies_dir(),
            )
            self.assertIn("--events", cmd)
            self.assertEqual(
                cmd[cmd.index("--events") + 1],
                source.get_events_path(),
            )
            self.assertIn("--profiles", cmd)
            self.assertEqual(
                cmd[cmd.index("--profiles") + 1],
                profiles,
            )

    def test_done_notification_reports_zero_findings_as_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            html = os.path.join(tmp, "findings.html")
            data = os.path.join(tmp, "findings.json")
            log = os.path.join(tmp, "findings.log")
            with open(html, "w", encoding="utf-8") as fh:
                fh.write("<html></html>")
            with open(data, "w", encoding="utf-8") as fh:
                json.dump({"findings": []}, fh)
            source = TUIDataSource(
                "viewer", GroupingState(),
                worklist_path=os.path.join(tmp, "report.csv"),
            )
            app = IdWatchApp(source)
            messages = []
            app.notify = lambda message, **kwargs: messages.append(
                (message, kwargs)
            )
            app._on_autorize_done(None, 0, html, data, log)
            self.assertTrue(messages)
            message, kwargs = messages[-1]
            self.assertIn("0 findings", message)
            self.assertEqual(kwargs.get("severity"), "warning")

    def test_done_notification_reports_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            html = os.path.join(tmp, "findings.html")
            data = os.path.join(tmp, "findings.json")
            log = os.path.join(tmp, "findings.log")
            with open(html, "w", encoding="utf-8") as fh:
                fh.write("<html></html>")
            with open(data, "w", encoding="utf-8") as fh:
                json.dump({"findings": [{"a": 1}, {"a": 2}]}, fh)
            source = TUIDataSource(
                "viewer", GroupingState(),
                worklist_path=os.path.join(tmp, "report.csv"),
            )
            app = IdWatchApp(source)
            messages = []
            app.notify = lambda message, **kwargs: messages.append(
                (message, kwargs)
            )
            app._on_autorize_done(None, 0, html, data, log)
            self.assertEqual(messages[-1][0], "Findings ready: 2 findings (tab 5)")

    def test_done_merges_preserved_checked_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            worklist = os.path.join(tmp, "report.csv")
            with open(worklist, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow([
                    "method", "template", "body_keys", "query_keys",
                    "example_url",
                ])
                writer.writerow([
                    "GET", "/api/new/{id}", "", "",
                    "http://target.test/api/new/1",
                ])
            html = os.path.join(tmp, "findings.html")
            data = os.path.join(tmp, "findings.json")
            log = os.path.join(tmp, "findings.log")
            with open(html, "w", encoding="utf-8") as fh:
                fh.write("<html></html>")
            new_item = {
                "method": "GET",
                "template": "/api/new/{id}",
                "profile": "Second Account",
                "url": "http://target.test/api/new/1",
                "baseline_resp_body": "new",
            }
            with open(data, "w", encoding="utf-8") as fh:
                json.dump({
                    "meta": {"jobs": 1, "sent": 1},
                    "findings": [new_item],
                }, fh)
            old_item = {
                "method": "POST",
                "template": "/api/old/{id}",
                "profile": "Second Account",
                "url": "http://target.test/api/old/2",
                "baseline_resp_body": "old",
                "body_keys": [],
                "query_keys": [],
            }
            preserved = {finding_key_of(old_item): old_item}
            source = TUIDataSource(
                "viewer", GroupingState(), worklist_path=worklist,
            )
            app = IdWatchApp(source)
            messages = []
            app.notify = lambda message, **kwargs: messages.append(
                (message, kwargs)
            )
            app._on_autorize_done(
                None, 0, html, data, log, preserved,
            )
            with open(data, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            self.assertEqual(len(payload["findings"]), 2)
            self.assertEqual(payload["meta"]["preserved_checked"], 1)
            templates = [f["template"] for f in payload["findings"]]
            self.assertIn("/api/old/{id}", templates)
            self.assertIn("/api/new/{id}", templates)
            self.assertEqual(
                messages[-1][0],
                "Findings ready: 2 findings (1 sudah di-check)",
            )

    def test_checked_missing_data_is_replayed_for_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            worklist = os.path.join(tmp, "report.csv")
            rows = [
                ["GET", "/api/a/{id}", "", "", "http://target.test/api/a/1"],
                ["GET", "/api/b/{id}", "", "", "http://target.test/api/b/2"],
                ["GET", "/api/c/{id}", "", "", "http://target.test/api/c/3"],
            ]
            with open(worklist, "w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow([
                    "method", "template", "body_keys", "query_keys",
                    "example_url",
                ])
                writer.writerows(rows)
            profiles = os.path.join(tmp, "profiles.yaml")
            with open(profiles, "w", encoding="utf-8") as fh:
                fh.write("profiles: []\n")
            old_item = {
                "method": "GET",
                "template": "/api/a/{id}",
                "profile": "Second Account",
                "url": "http://target.test/api/a/1",
            }
            with open(
                os.path.join(tmp, "findings.json"), "w", encoding="utf-8"
            ) as fh:
                json.dump({"meta": {}, "findings": [old_item]}, fh)
            with open(
                os.path.join(tmp, "findings.status.csv"), "w", newline="",
                encoding="utf-8",
            ) as fh:
                writer = csv.writer(fh)
                writer.writerow(["group_key", "checked", "updated_at"])
                writer.writerow([
                    "GET|/api/a/{id}||", "true",
                    "2026-12-20T00:00:00Z",
                ])
                writer.writerow([
                    "GET|/api/b/{id}||", "true",
                    "2026-12-20T00:00:00Z",
                ])
            source = TUIDataSource(
                "viewer", GroupingState(),
                worklist_path=worklist,
                profiles_file=profiles,
            )
            app = IdWatchApp(source)
            app._blocked_for_edit_key = lambda: False
            app.notify = lambda *args, **kwargs: None
            app.call_from_thread = lambda *args, **kwargs: None
            release = threading.Event()

            class _BlockingProc:
                def poll(self):
                    return None

                def wait(self):
                    release.wait(timeout=2)
                    return 0

            with mock.patch(
                "idwatch_core.tui.app.subprocess.Popen",
                return_value=_BlockingProc(),
            ) as popen:
                app.run_autorize_background()
                cmd = popen.call_args[0][0]
                temp_worklist = cmd[cmd.index("--worklist") + 1]
                with open(temp_worklist, newline="", encoding="utf-8") as fh:
                    replayed = list(csv.DictReader(fh))
                release.set()
            templates = [row["template"] for row in replayed]
            # A is checked and its data exists: skip replay.
            self.assertNotIn("/api/a/{id}", templates)
            # B is checked but its data was lost: replay once to restore.
            self.assertIn("/api/b/{id}", templates)
            # C is unchecked: always replay.
            self.assertIn("/api/c/{id}", templates)


class TestProfileEnabled(unittest.TestCase):
    def test_load_and_save_profiles_enabled_default_and_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiles = os.path.join(tmp, "profiles.yaml")
            with open(profiles, "w", encoding="utf-8") as fh:
                fh.write(
                    "profiles:\n"
                    "  - name: legacy\n"
                    "    headers:\n"
                    "      Cookie: a=1\n"
                    "  - name: disabled_profile\n"
                    "    enabled: false\n"
                    "    headers:\n"
                    "      Cookie: b=2\n"
                )
            source = TUIDataSource(
                "viewer", GroupingState(),
                worklist_path=os.path.join(tmp, "report.csv"),
                profiles_file=profiles,
            )
            loaded = source.load_profiles()
            self.assertEqual(
                [(p["name"], p["enabled"]) for p in loaded],
                [("legacy", True), ("disabled_profile", False)],
            )
            loaded[0]["enabled"] = False
            loaded[1]["enabled"] = True
            source.save_profiles(loaded)
            reloaded = source.load_profiles()
            self.assertEqual(
                [(p["name"], p["enabled"]) for p in reloaded],
                [("legacy", False), ("disabled_profile", True)],
            )

    def test_editor_modal_toggles_enabled_checkbox(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                source = TUIDataSource(
                    "viewer", GroupingState(),
                    worklist_path=os.path.join(tmp, "report.csv"),
                    profiles_file=os.path.join(tmp, "profiles.yaml"),
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    results = []
                    modal = ProfileEditorModal(
                        {
                            "name": "att",
                            "headers": {"Cookie": "a=1"},
                            "enabled": True,
                        },
                        "att",
                    )
                    app.push_screen(modal, results.append)
                    await pilot.pause()
                    checkbox = modal.query_one(
                        "#profile-enabled", Checkbox
                    )
                    self.assertTrue(checkbox.value)
                    checkbox.value = False
                    modal.action_save()
                    await pilot.pause()
                    self.assertEqual(results[-1]["enabled"], False)

        asyncio.run(run())

    def test_profile_list_shows_status_and_saves_toggle(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                profiles = os.path.join(tmp, "profiles.yaml")
                with open(profiles, "w", encoding="utf-8") as fh:
                    fh.write(
                        "profiles:\n"
                        "  - name: a\n"
                        "    headers:\n"
                        "      Cookie: a=1\n"
                        "  - name: b\n"
                        "    enabled: false\n"
                        "    headers:\n"
                        "      Cookie: b=2\n"
                    )
                source = TUIDataSource(
                    "viewer", GroupingState(),
                    worklist_path=os.path.join(tmp, "report.csv"),
                    profiles_file=profiles,
                )
                app = IdWatchApp(source)
                app.notify = lambda *args, **kwargs: None
                async with app.run_test(size=(120, 40)) as pilot:
                    modal = AttackerProfileModal()
                    app.push_screen(modal)
                    await pilot.pause()
                    table = modal.query_one("#profiles-table")
                    statuses = [
                        str(table.get_row_at(i)[2])
                        for i in range(table.row_count)
                    ]
                    self.assertEqual(statuses, ["enabled", "disabled"])
                    modal._apply_editor({
                        "name": "a",
                        "headers": {"Cookie": "a=1"},
                        "enabled": False,
                        "original_name": "a",
                    })
                    await pilot.pause()
                    reloaded = source.load_profiles()
                    self.assertEqual(
                        [(p["name"], p["enabled"]) for p in reloaded],
                        [("a", False), ("b", False)],
                    )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
