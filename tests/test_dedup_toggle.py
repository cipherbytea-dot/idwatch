"""Tests for per-seed dedup toggle (`d=VALUE` / TUI key `d`)."""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.cli import _state_from_rows
from idwatch_core.grouping import GroupingState
from idwatch_core.matcher import match_event
from idwatch_core.seeds import SeedStore
from idwatch_core.status import group_key_of, key_string
from idwatch_core.tui.app import IdWatchApp
from idwatch_core.tui.data import TUIDataSource


def _json_request(method, path, body):
    return (
        f"{method} {path} HTTP/1.1\r\n"
        "Host: target.test\r\n"
        "Content-Type: application/json\r\n"
        "\r\n"
        f"{body}"
    )


def _event(url, req_text):
    return {
        "timestamp": "2026-01-01T00:00:01Z",
        "method": "POST",
        "url": url,
        "template": "/graphql",
        "http_status": 200,
        "seed": "",
        "tags": "",
        "matched": False,
        "reason": "no-seed",
        "resp_len": 512,
        "source": "proxy",
        "req_text": req_text,
        "resp_text": "HTTP 200  resp_len=512\nContent-Type: application/json\n\n{}",
    }


class TestDedupToggle(unittest.TestCase):
    def test_seed_store_parses_and_persists_d_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            store = SeedStore(ids_file, [])

            added, _kind, _detail = store.add_seed("d=1042")
            self.assertTrue(added)
            self.assertEqual(store.snapshot(), {"1042": "seeder"})
            self.assertTrue(store.is_dedup_off("1042"))
            self.assertFalse(store.is_dedup_off("9999"))
            with open(ids_file, encoding="utf-8") as fh:
                self.assertIn("d=1042", fh.read())

            reloaded = SeedStore(ids_file, [])
            self.assertEqual(reloaded.snapshot(), {"1042": "seeder"})
            self.assertTrue(reloaded.is_dedup_off("1042"))

            cli_store = SeedStore(ids_file, ["d=77"])
            self.assertTrue(cli_store.is_dedup_off("77"))
            self.assertEqual(cli_store.match_str("77"), "seeder")

    def test_matcher_sets_dedup_off_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            store = SeedStore(ids_file, ["d=1042"])
            result = match_event("https://target.test/api/users/1042", None, store)
            self.assertTrue(result.matched)
            self.assertEqual(result.template, "/api/users/{seeder}")
            self.assertTrue(result.dedup_off)
            self.assertIn("dedup-off", result.tags)

            normal = SeedStore(ids_file, ["1042"])
            result = match_event("https://target.test/api/users/1042", None, normal)
            self.assertFalse(result.dedup_off)
            self.assertNotIn("dedup-off", result.tags)

    def test_grouping_separates_different_json_bodies_when_dedup_off(self):
        state = GroupingState()
        body_a = '{"query":"mutation A { x }","variables":{"id":"1042"}}'
        body_b = '{"query":"mutation B { y }","variables":{"id":"1042"}}'
        body_a_reordered = '{"variables":{"id":"1042"},"query":"mutation A { x }"}'

        def add(body, dedup_off=True):
            return state.add_event(
                timestamp="2026-01-01T00:00:01Z",
                method="POST",
                url="https://target.test/graphql",
                http_status=200,
                resp_len=100,
                source="proxy",
                template="/graphql",
                locations={"body"},
                matched_seeds={"1042"},
                body_keys=("variables.id",),
                query_keys=(),
                body_template='{"variables":{"id":"{seeder}"}}',
                example_body=body,
                tags={"BOLA-candidate", "dedup-off"},
                dedup_off=dedup_off,
            )

        add(body_a, True)
        add(body_b, True)
        add(body_a_reordered, True)
        self.assertEqual(len(state.groups), 2)
        keys = [key_string(group_key_of(g)) for g in state.groups.values()]
        self.assertEqual(len(set(keys)), 2)

        # Without the toggle, different bodies still dedup into one row.
        normal = GroupingState()
        for body in (body_a, body_b):
            normal.add_event(
                timestamp="2026-01-01T00:00:01Z",
                method="POST",
                url="https://target.test/graphql",
                http_status=200,
                resp_len=100,
                source="proxy",
                template="/graphql",
                locations={"body"},
                matched_seeds={"1042"},
                body_keys=("variables.id",),
                query_keys=(),
                body_template='{"variables":{"id":"{seeder}"}}',
                example_body=body,
                tags={"BOLA-candidate"},
                dedup_off=False,
            )
        self.assertEqual(len(normal.groups), 1)

    def test_retro_d_seed_separates_graphql_bodies(self):
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            persisted = []
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
                retro_persist=lambda event, row: persisted.append(row),
            )
            source.record_event(_event(
                "https://target.test/graphql",
                _json_request(
                    "POST", "/graphql",
                    '{"query":"query A { user { id } }",'
                    '"variables":{"id":"1042"}}',
                ),
            ))
            source.record_event(_event(
                "https://target.test/graphql",
                _json_request(
                    "POST", "/graphql",
                    '{"query":"query B { order { id } }",'
                    '"variables":{"id":"1042"}}',
                ),
            ))

            source.add_seed("d=1042")

            self.assertEqual(len(state.groups), 2)
            self.assertTrue(all(e["matched"] for e in source._events))
            self.assertEqual(len(persisted), 2)
            for row in persisted:
                self.assertIn("dedup-off", row["tags"])
                self.assertEqual(row["template"], "/graphql")

    def test_normal_retro_seed_still_dedups_bodies(self):
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
            )
            for query in ("query A { x }", "query B { y }"):
                body = '{"variables":{"id":"1042"},"query":"' + query + '"}'
                source.record_event(_event(
                    "https://target.test/graphql",
                    _json_request("POST", "/graphql", body),
                ))

            source.add_seed("1042")

            self.assertEqual(len(state.groups), 1)

    def test_state_from_rows_preserves_dedup_off_groups(self):
        base = {
            "timestamp": "2026-01-01T00:00:01Z",
            "method": "POST",
            "url": "https://target.test/graphql",
            "http_status": "200",
            "resp_len": "100",
            "source": "proxy",
            "template": "/graphql",
            "locations": "body",
            "matched_seed": "1042",
            "body_keys": "variables.id",
            "query_keys": "",
            "body_template": '{"variables":{"id":"{seeder}"}}',
            "tags": "BOLA-candidate;dedup-off",
        }
        rows = []
        for query in ("query A { x }", "query B { y }"):
            row = dict(base)
            row["example_body"] = (
                '{"variables":{"id":"1042"},"query":"' + query + '"}'
            )
            rows.append(row)
        state = _state_from_rows(rows)
        self.assertEqual(len(state.groups), 2)

    def test_tui_key_d_adds_dedup_off_seed(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                ids_file = os.path.join(tmp, "ids.txt")
                open(ids_file, "w").close()
                state = GroupingState()
                seed_store = SeedStore(ids_file, [])
                source = TUIDataSource(
                    "live", state, seed_store=seed_store,
                    worklist_path=os.path.join(tmp, "report.csv"),
                )
                app = IdWatchApp(source)
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.press("d")
                    await pilot.pause()
                    await pilot.press("1", "0", "4", "2")
                    await pilot.press("enter")
                    await pilot.pause()
                self.assertTrue(seed_store.is_dedup_off("1042"))
                self.assertEqual(seed_store.snapshot().get("1042"), "seeder")

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
