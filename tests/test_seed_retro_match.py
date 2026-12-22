"""Test: seed added via TUI re-matches existing no-seed events."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.maxlen import MaxLenConfig
from idwatch_core.tui.data import TUIDataSource
from idwatch_core.seeds import SeedStore


def _event(url, method="POST", req_text=None, resp_text=None, reason="no-seed",
           source="proxy", resp_len=512, http_status=201):
    return {
        "timestamp": "2026-01-01T00:00:01Z",
        "method": method,
        "url": url,
        "template": url.split("://", 1)[-1],
        "http_status": http_status,
        "seed": "",
        "tags": "",
        "matched": False,
        "reason": reason,
        "resp_len": resp_len,
        "source": source,
        "req_text": req_text,
        "resp_text": resp_text or "HTTP 201  resp_len=512\nContent-Type: application/json\n\n{\"ok\": true}",
    }


def _json_request(method, path, body):
    return (
        f"{method} {path} HTTP/1.1\r\n"
        "Host: target.test\r\n"
        "Content-Type: application/json\r\n"
        "\r\n"
        f"{body}"
    )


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
            self.assertIn("{seeder}", get_event["template"])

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


    def test_body_only_seed_retro_matched(self):
        """Seed that only appears in the request JSON body must match."""
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
            )
            source.record_event(_event(
                "https://target.test/api/orders",
                req_text=_json_request(
                    "POST", "/api/orders", '{"order_id":"888"}',
                ),
            ))
            self.assertEqual(len(state.groups), 0)

            added, _kind, _detail = source.add_seed("order=888")
            self.assertTrue(added)

            self.assertEqual(len(state.groups), 1)
            group = next(iter(state.groups.values()))
            self.assertEqual(group.template, "/api/orders")
            self.assertEqual(list(group.body_keys), ["order_id"])
            self.assertEqual(group.source, "proxy")
            self.assertIn("888", group.example_body)
            self.assertIn("body", group._locations)
            self.assertTrue(source._events[0]["matched"])

    def test_out_of_scope_event_not_rematched(self):
        """Drop-before-store: out-of-scope rows never become groups."""
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
            )
            source.record_event(_event(
                "https://evil.example/admin/999",
                method="GET", reason="out-of-scope", resp_len=900,
            ))

            source.add_seed("999")

            self.assertEqual(len(state.groups), 0)
            self.assertFalse(source._events[0]["matched"])
            self.assertEqual(source._events[0]["reason"], "out-of-scope")

    def test_retro_persist_hook_receives_full_row(self):
        """Retro-matched rows are handed to the persistence hook verbatim."""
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
                "https://target.test/api/users/1042",
                method="GET", resp_len=900, http_status=200,
            ))

            source.add_seed("1042")

            self.assertEqual(len(persisted), 1)
            row = persisted[0]
            self.assertEqual(row["source"], "proxy")
            self.assertEqual(row["template"], "/api/users/{seeder}")
            self.assertEqual(row["url"], "https://target.test/api/users/1042")
            self.assertEqual(row["http_status"], 200)
            self.assertEqual(row["content_type"], "")
            self.assertEqual(row["resp_content_type"], "application/json")
            self.assertEqual(row["resp_body"], '{"ok": true}')
            self.assertEqual(row["matched_seed"], "1042")

    def test_body_over_max_body_is_retro_matched(self):
        """Retro-match ignores max_body: any body length must be scannable."""
        with tempfile.TemporaryDirectory() as tmp:
            ids_file = os.path.join(tmp, "ids.txt")
            open(ids_file, "w").close()
            state = GroupingState()
            seed_store = SeedStore(ids_file, [])
            source = TUIDataSource(
                "live", state, seed_store=seed_store,
                worklist_path=os.path.join(tmp, "report.csv"),
                maxlen=MaxLenConfig(os.path.join(tmp, "report.maxlen"), max_body=10),
            )
            source.record_event(_event(
                "https://target.test/api/orders",
                req_text=_json_request(
                    "POST", "/api/orders", '{"order_id":"888"}',
                ),
            ))

            source.add_seed("order=888")

            self.assertEqual(len(state.groups), 1)
            self.assertTrue(source._events[0]["matched"])
            group = next(iter(state.groups.values()))
            self.assertEqual(list(group.body_keys), ["order_id"])


if __name__ == "__main__":
    unittest.main()
