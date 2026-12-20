"""Test: seed added via TUI re-matches existing no-seed events."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.seeds import SeedStore


class TestSeedRetroMatch(unittest.TestCase):
    def test_new_seed_matches_existing_no_seed_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            with open(ids_file, "w") as fh:
                fh.write("")

            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
            )

            # Event recorded before seed existed - shows no-seed
            source.record_event({
                "timestamp": "2026-01-01T00:00:01Z",
                "method": "GET",
                "url": "https://target.test/api/users/1042",
                "template": "/api/users/1042",
                "http_status": 200,
                "seed": "",
                "tags": "",
                "matched": False,
                "reason": "no-seed",
                "resp_len": 900,
            })
            source.record_event({
                "timestamp": "2026-01-01T00:00:02Z",
                "method": "POST",
                "url": "https://target.test/api/orders",
                "template": "/api/orders",
                "http_status": 201,
                "seed": "",
                "tags": "",
                "matched": False,
                "reason": "no-seed",
                "resp_len": 512,
            })

            self.assertEqual(len(state.groups), 0)

            # Add new seed via TUI add_seed
            added, kind, detail = source.add_seed("1042")
            self.assertTrue(added)

            # The GET event should now be matched - it appears in groups
            self.assertEqual(len(state.groups), 1)

            # The GET event dict should be updated
            get_event = source._events[0]
            self.assertTrue(get_event["matched"])
            self.assertEqual(get_event["seed"], "1042")
            self.assertIn("{id}", get_event["template"])

            # The POST event should remain no-seed (seed not in its URL)
            post_event = source._events[1]
            self.assertFalse(post_event["matched"])
            self.assertEqual(post_event["reason"], "no-seed")

    def test_already_matched_events_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            with open(ids_file, "w") as fh:
                fh.write("1042\n")

            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
            )

            # Event already matched at ingest time
            source.record_event({
                "timestamp": "2026-01-01T00:00:01Z",
                "method": "GET",
                "url": "https://target.test/api/users/1042",
                "template": "/api/users/{id}",
                "http_status": 200,
                "seed": "1042",
                "tags": "BOLA-candidate",
                "matched": True,
                "reason": "",
                "resp_len": 900,
            })

            # Add a new seed
            state.add_event(
                timestamp="2026-01-01T00:00:01Z",
                method="GET",
                url="https://target.test/api/users/1042",
                http_status=200,
                resp_len=900,
                source="proxy",
                template="/api/users/{id}",
                locations={"path"},
                matched_seeds={"1042"},
                body_keys=(),
                query_keys=(),
                body_template="",
                example_body="",
                tags={"BOLA-candidate"},
            )
            initial_groups = len(state.groups)
            initial_hits = sum(g.hits for g in state.groups.values())

            # Add a new seed that won't match any event
            source.add_seed("9999")

            # Groups should remain unchanged - already matched events
            # must not be double-counted
            self.assertEqual(len(state.groups), initial_groups)
            self.assertEqual(
                sum(g.hits for g in state.groups.values()),
                initial_hits,
            )


if __name__ == "__main__":
    unittest.main()
