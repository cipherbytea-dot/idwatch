"""Read-only data bridge between idwatch core state and the TUI.

Traffic/report files are never written from here. Permitted runtime writes:
- user-authored status sidecar (BASE.status.csv) via StatusStore
- seed additions to the configured ids-file (TUI key i)
- scope list persistence to BASE.scope.txt (TUI key o)
"""
import asyncio
import csv
import hashlib
import json
import os
from collections import deque
from contextlib import nullcontext

from ..grouping import normalize_template
from ..maxlen import MaxLenConfig
from ..report import split_raw_request, split_raw_response, write_grouped
from ..status import (
    FindingsStatusStore, finding_key_of, group_key_of, key_string, keys_of,
)
from ..utils import truncate

LIVE = "live"
VIEWER = "viewer"


class TUIDataSource:
    def __init__(self, mode, state, seed_store=None, scopes=None, max_events=2000,
                 status_store=None, scope_store=None, ids_file="ids.txt",
                 profiles_file="profiles.yaml", worklist_path="report.csv",
                 maxlen=None, lock=None, retro_persist=None):
        self.mode = mode
        self.state = state
        self.seed_store = seed_store
        self.scopes = list(scopes or [])
        self.scope_store = scope_store
        self.ids_file = ids_file
        self.profiles_file = profiles_file
        self.worklist_path = os.path.abspath(worklist_path or "report.csv")
        self.status_store = status_store
        # Ingest lock shared with cli.process() so retro-match rebuilds cannot
        # race group mutations. Lock order stays CLI -> seed (same as ingest).
        self._lock = lock
        # Optional persistence hook for retroactively matched events. Called
        # with the ingest lock held: (display_event, events_csv_row).
        self._retro_persist = retro_persist

        # Live mode shares the object created by cli._run_server so TUI edits
        # take effect on the next event; viewer mode loads BASE.maxlen itself.
        self.maxlen = (
            maxlen if maxlen is not None
            else MaxLenConfig.load(self.get_maxlen_path())
        )
        self._events = deque(maxlen=max_events)
        # None means show all groups. After a TUI history clear this becomes a
        # set of keys touched by new matched events; old groups stay in state
        # (and final reports) but are hidden from the TUI until hit again.
        self._visible_keys = None
        self.event_count = 0
        self.matched_count = 0
        if self.status_store is not None:
            self.status_store.merge_into_groups(state.groups.values())
        self.findings_status_store = FindingsStatusStore(
            self.get_findings_status_path()
        )
        # Auto-write grouped report every 10s (live mode only)
        self._auto_write_task = None
        self._last_groups_hash = None
        if self.mode == LIVE:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                # No running event loop (e.g., unit tests); auto-write will not run
                pass
            else:
                self._schedule_auto_write()

    # --- ingest thread side (in-memory only) -------------------------------

    def record_event(self, event):
        """Append one display-only event. Never persisted from the TUI."""
        self._events.append(event)
        self.event_count += 1
        if event.get("matched"):
            self.matched_count += 1

    def clear_display_history(self):
        """Clear only TUI history; CSV/sidecar/report state stay intact."""
        self._events.clear()
        self.event_count = 0
        self.matched_count = 0
        self._visible_keys = set()

    def touch_group(self, group):
        """Mark a group as seen again after a display clear."""
        if self._visible_keys is not None:
            self._visible_keys.add(group_key_of(group))

    def _visible_groups(self):
        groups = list(self.state.groups.values())
        if self._visible_keys is not None:
            groups = [g for g in groups if group_key_of(g) in self._visible_keys]
        return groups

    def sync_groups(self):
        """Apply persisted status/notes to groups (including newly arrived ones)."""
        if self.status_store is not None:
            self.status_store.merge_into_groups(self.state.groups.values())

    # --- user-authored status sidecar (allowed runtime write) --------------

    def set_status(self, group, status):
        group.status = status
        if self.status_store is not None:
            self.status_store.set_for(group, status=status)

    def set_notes(self, group, notes):
        group.notes = notes
        if self.status_store is not None:
            self.status_store.set_for(group, notes=notes)

    # --- seed/scope editing (allowed runtime writes) -----------------------

    def scope_items(self, kind=None):
        if self.scope_store is not None:
            return self.scope_store.items(kind)
        if kind == "deny":
            return []
        if kind in ("allow", None):
            return [(scope, "cli") for scope in self.scopes]
        return []

    def scope_values(self):
        if self.scope_store is not None:
            return self.scope_store.raw_values()
        return list(self.scopes)

    def add_seed(self, raw):
        if self.seed_store is None:
            return False, "invalid", "seed store tidak tersedia"
        added, kind, detail = self.seed_store.add_seed(raw)
        if added:
            # After adding new seed, re-match existing events so they
            # can potentially appear in Endpoints now that a new seed exists.
            self._rebuild_groups_from_events()
        return added, kind, detail


    def _rebuild_groups_from_events(self):
        """Re-match existing no-seed events against the updated seed store.

        Only events that were dropped for ``no-seed`` are re-evaluated:
        out-of-scope / filtered / source / small-response rows stay dropped
        (drop-before-store). The request body is recovered from the mirrored
        raw request so body-only seeds match regardless of body length: the
        raw request is already trusted ingest input, so max_body is not applied
        a second time here. Retro-matched rows are persisted through the
        injected hook so events.csv / BASE.bodies stay consistent after a
        restart.
        """
        from ..matcher import match_event

        if self.seed_store is None:
            return 0

        rebuilt = 0
        context = self._lock if self._lock is not None else nullcontext()
        with context:
            for event in self._events:
                if event.get("matched"):
                    continue  # already matched; don't double-count
                # Drop-before-store: only no-seed rows are eligible.
                if event.get("reason") != "no-seed":
                    continue

                url = event.get("url") or ""
                if not url:
                    continue

                content_type, body = split_raw_request(event.get("req_text"))
                # No max_body guard here: the raw request is already trusted
                # input and a user-added seed must match even when the body is
                # larger than the streaming ingest limit.
                try:
                    result = match_event(url, body, self.seed_store)
                except Exception:
                    continue
                if not result.matched:
                    continue

                timestamp = event.get("timestamp") or ""
                method = event.get("method") or ""
                http_status = event.get("http_status") or ""
                resp_len = event.get("resp_len") or ""
                source = event.get("source") or "other"
                resp_content_type, resp_body = split_raw_response(
                    event.get("resp_text")
                )
                seeds_text = ";".join(sorted(result.matched_seeds))
                tags_text = ";".join(sorted(result.tags))
                locs_text = ";".join(sorted(result.locations))
                keys_text = ";".join(result.body_keys)
                qkeys_text = ";".join(result.query_keys)
                example_body = body if body is not None else ""

                try:
                    group = self.state.add_event(
                        timestamp=timestamp,
                        method=method,
                        url=url,
                        http_status=http_status,
                        resp_len=resp_len,
                        source=source,
                        template=result.template,
                        locations=result.locations,
                        matched_seeds=result.matched_seeds,
                        body_keys=result.body_keys,
                        query_keys=result.query_keys,
                        body_template=result.body_template,
                        example_body=example_body,
                        tags=result.tags,
                        dedup_off=result.dedup_off,
                    )
                except Exception:
                    continue

                # Keep the display row in sync with the new match.
                event["matched"] = True
                event["reason"] = ""
                event["seed"] = seeds_text
                event["template"] = result.template
                event["tags"] = tags_text
                self.touch_group(group)

                if self._retro_persist is not None:
                    row = {
                        "timestamp": timestamp,
                        "method": method,
                        "url": url,
                        "http_status": http_status,
                        "resp_len": resp_len,
                        "source": source,
                        "content_type": content_type,
                        "resp_content_type": resp_content_type,
                        "resp_body": resp_body,
                        "id_location": result.id_location,
                        "locations": locs_text,
                        "template": result.template,
                        "matched_seed": seeds_text,
                        "body_keys": keys_text,
                        "query_keys": qkeys_text,
                        "body_template": truncate(result.body_template),
                        "example_body": truncate(example_body),
                        "tags": tags_text,
                    }
                    try:
                        self._retro_persist(event, row)
                    except Exception:
                        # Persistence failure must not break the TUI; the
                        # in-memory match still shows until the next export.
                        pass
                rebuilt += 1

        self.sync_groups()
        return rebuilt


    def scope_add(self, raw, kind="allow"):
        if self.scope_store is None:
            return False, "scope store tidak tersedia"
        return self.scope_store.add(raw, kind=kind)

    def scope_edit(self, index, raw, kind="allow"):
        if self.scope_store is None:
            return False, "scope store tidak tersedia"
        return self.scope_store.edit(index, raw, kind=kind)

    def scope_remove(self, index, kind="allow"):
        if self.scope_store is None:
            return False, "scope store tidak tersedia"
        return self.scope_store.remove(index, kind=kind)

    # --- attacker credential profiles (autorize) ---------------------------

    def load_profiles(self):
        """Read attacker profiles YAML; return [] when file is absent."""
        path = self.profiles_file
        if not path or not os.path.exists(path):
            return []
        try:
            import yaml
        except ImportError as exc:
            raise RuntimeError(
                "pyyaml tidak terinstal; jalankan: pip install pyyaml"
            ) from exc
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        raw_profiles = data.get("profiles") if isinstance(data, dict) else None
        if not isinstance(raw_profiles, list):
            return []
        profiles = []
        for item in raw_profiles:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            raw_headers = item.get("headers")
            headers = {}
            if isinstance(raw_headers, dict):
                for key, value in raw_headers.items():
                    key_text = str(key).strip()
                    if not key_text:
                        continue
                    headers[key_text] = "" if value is None else str(value)
            enabled = item.get("enabled", True)
            if isinstance(enabled, str):
                enabled = enabled.strip().lower() not in ("false", "0", "no", "off")
            else:
                enabled = True if enabled is None else bool(enabled)
            profiles.append({
                "name": name, "headers": headers, "enabled": enabled,
            })
        return profiles

    def save_profiles(self, profiles):
        """Atomically write attacker profiles YAML (user-authored file)."""
        path = self.profiles_file
        if not path:
            raise RuntimeError("path profiles tidak tersedia")
        try:
            import yaml
        except ImportError as exc:
            raise RuntimeError(
                "pyyaml tidak terinstal; jalankan: pip install pyyaml"
            ) from exc
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = {
            "profiles": [
                {
                    "name": p.get("name", ""),
                    "headers": dict(p.get("headers") or {}),
                    "enabled": bool(p.get("enabled", True)),
                }
                for p in profiles
            ]
        }
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            yaml.safe_dump(
                payload, fh, sort_keys=False, allow_unicode=True,
                default_flow_style=False, width=1000000,
            )
        os.replace(tmp, path)

    # --- autorize path resolution (Phase 3) --------------------------------

    def _target_sibling(self, filename):
        parent = os.path.dirname(self.worklist_path)
        return os.path.join(parent, filename) if parent else filename

    def get_worklist_path(self):
        """Worklist CSV read by autorize (BASE.csv beside the report)."""
        return self.worklist_path

    def get_profiles_path(self):
        """Attacker credential profiles YAML written by the TUI modal."""
        return self.profiles_file

    def get_findings_base(self):
        """Base path passed to autorize --out (writes .html/.csv/.json)."""
        return self._target_sibling("findings")

    def get_findings_path(self):
        """HTML findings report path shown in the completion notification."""
        return self._target_sibling("findings.html")

    def get_findings_json_path(self):
        """JSON findings consumed by the Compare screen (key 5)."""
        return self._target_sibling("findings.json")

    def get_findings_status_path(self):
        """Sidecar for Compare-screen checked marks (findings.status.csv)."""
        return self._target_sibling("findings.status.csv")

    def get_events_path(self):
        """Events CSV beside the worklist, holding baseline response bodies."""
        base = self.worklist_path[:-4] if self.worklist_path.endswith(".csv") else self.worklist_path
        return base + ".events.csv"

    def get_maxlen_path(self):
        """Length-limit config beside the worklist (BASE.maxlen)."""
        base = self.worklist_path[:-4] if self.worklist_path.endswith(".csv") else self.worklist_path
        return base + ".maxlen"

    def get_maxlen(self):
        """Current max_body / min_get_resp_len values."""
        return self.maxlen.as_dict()

    def set_maxlen(self, max_body=None, min_get_resp_len=None):
        """Persist new limits and update the live ingest object immediately."""
        return self.maxlen.set(
            max_body=max_body, min_get_resp_len=min_get_resp_len,
        )

    def get_bodies_dir(self):
        """Raw request archive beside the worklist (BASE.bodies)."""
        base = self.worklist_path[:-4] if self.worklist_path.endswith(".csv") else self.worklist_path
        return base + ".bodies"

    def write_worklist(self):
        """Write current Endpoints groups now so autorize sees the latest rows."""
        base = self.worklist_path[:-4] if self.worklist_path.endswith(".csv") else self.worklist_path
        write_grouped(
            base,
            self.state.sorted_groups(),
            self.state.coverage_rows(),
            self.status_store,
        )
        return self.worklist_path

    def _worklist_key_meta(self):
        """Map worklist row identity to (body_keys, query_keys) for old findings."""
        meta = {}
        if not os.path.exists(self.worklist_path):
            return meta
        try:
            with open(self.worklist_path, "r", newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    method = str(row.get("method") or "").upper()
                    template = normalize_template(str(row.get("template") or ""))
                    url = str(row.get("example_url") or "")
                    keys = (
                        keys_of(row.get("body_keys")),
                        keys_of(row.get("query_keys")),
                    )
                    if url:
                        meta[(method, template, url)] = keys
                    meta.setdefault((method, template), keys)
        except (OSError, csv.Error, UnicodeDecodeError):
            return {}
        return meta

    def load_findings(self):
        """Read findings.json + merge persisted checked marks from sidecar."""
        path = self.get_findings_json_path()
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return []
        findings = data.get("findings") if isinstance(data, dict) else None
        if not isinstance(findings, list):
            return []
        self.findings_status_store.load()
        worklist_meta = None
        loaded = []
        for raw in findings:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            if "body_keys" not in item or "query_keys" not in item:
                if worklist_meta is None:
                    worklist_meta = self._worklist_key_meta()
                method = str(item.get("method") or "").upper()
                template = normalize_template(str(item.get("template") or ""))
                url = str(item.get("url") or "")
                keys = worklist_meta.get((method, template, url))
                if keys is None:
                    keys = worklist_meta.get((method, template), ((), ()))
                if "body_keys" not in item:
                    item["body_keys"] = list(keys[0])
                if "query_keys" not in item:
                    item["query_keys"] = list(keys[1])
            key = finding_key_of(item)
            item["checked"] = self.findings_status_store.is_checked(key)
            loaded.append(item)
        return loaded

    def set_finding_checked(self, finding, checked):
        """Persist Compare-screen checked mark immediately to sidecar."""
        self.findings_status_store.load()
        key = finding_key_of(finding)
        entry = self.findings_status_store.set_checked(key, checked)
        finding["checked"] = entry["checked"]
        return entry

    def get_autorize_log_path(self):
        """Stdout/stderr capture path for background autorize runs."""
        return self._target_sibling("findings.log")

    # --- UI side -----------------------------------------------------------

    def groups(self):
        self.sync_groups()
        groups = self._visible_groups()
        return sorted(
            groups,
            key=lambda g: (
                g.method or "",
                g.template or "",
                g.body_keys or (),
                getattr(g, "query_keys", ()) or (),
                getattr(g, "body_hash", "") or "",
            ),
        )

    def coverage(self):
        """seed -> list of (method, template, tags), sorted by template."""
        out = {}
        visible = None if self._visible_keys is None else self._visible_keys
        for seed, endpoints in self.state.coverage.items():
            items = []
            for key in endpoints:
                if visible is not None and key not in visible:
                    continue
                method, template = key[0], key[1]
                group = self.state.groups.get(key)
                tags = group.tags if group is not None else set()
                items.append((method, template, tags))
            if not items:
                continue
            # Dedup identical (method, template) endpoints defensively.
            seen = set()
            unique = []
            for item in sorted(items, key=lambda x: (x[1], x[0])):
                marker = (item[0], item[1])
                if marker in seen:
                    continue
                seen.add(marker)
                unique.append(item)
            out[seed] = unique
        return out

    def events(self):
        return list(self._events)

    def seeds(self):
        if self.seed_store is not None:
            return self.seed_store.snapshot()
        found = set()
        for g in self.state.groups.values():
            found.update(g._seeds)
        return {seed: "id" for seed in sorted(found)}

    def status_counts(self):
        counts = {"TODO": 0, "VULN": 0, "SAFE": 0}
        for g in self._visible_groups():
            status = (getattr(g, "status", "TODO") or "TODO").upper()
            if status not in counts:
                status = "TODO"
            counts[status] += 1
        return counts

    def snapshot(self):
        """Cheap signature used by screens to skip redundant redraws."""
        groups = self._visible_groups()
        hits = sum(g.hits for g in groups)
        counts = self.status_counts()
        return (
            len(groups), hits, len(self._events),
            counts["TODO"], counts["VULN"], counts["SAFE"],
        )

    # --- auto-write grouped report (live mode, every 10s) --------------------

    def _schedule_auto_write(self):
        """Start the background auto-write task."""
        if self._auto_write_task is not None:
            self._auto_write_task.cancel()
        self._auto_write_task = asyncio.create_task(self._auto_write_loop())

    async def _auto_write_loop(self):
        """Periodically write grouped report if groups have changed."""
        try:
            while True:
                await asyncio.sleep(10)
                self._maybe_write_grouped()
        except asyncio.CancelledError:
            pass

    def _maybe_write_grouped(self):
        """Write grouped CSV/XLSX if groups have changed since last write."""
        # Compute hash of current groups for change detection
        groups_data = []
        for g in self.state.groups.values():
            groups_data.append((
                g.method, g.template,
                tuple(sorted(g.body_keys or ())),
                tuple(sorted(getattr(g, "query_keys", ()) or ())),
                g.hits,
            ))
        groups_str = str(sorted(groups_data))
        h = hashlib.md5(groups_str.encode()).hexdigest()
        if h == self._last_groups_hash:
            return
        self._last_groups_hash = h

        # Write grouped report
        try:
            self.write_worklist()
        except Exception:
            # Silently ignore write errors (don't crash TUI)
            pass
