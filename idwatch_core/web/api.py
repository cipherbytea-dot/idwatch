"""Web API for idwatch.

Read-only views over the same files used by the TUI (BASE.csv, findings.json,
findings.status.csv, BASE.scope.txt, ids.txt), plus immediate writes for
user-authored data: check status, scope, and seeds.
"""

from __future__ import annotations

import csv
import json
import os
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ..grouping import GroupingState, make_group_key, normalize_template
from ..report import read_events
from ..scope import ScopeStore, parse_scope
from ..seeds import SeedStore
from ..status import (
    FINDINGS_STATUS_FIELDS,
    FindingsStatusStore,
    finding_key_of,
    key_string,
    now_iso,
    StatusStore,
)
from ..tui.data import TUIDataSource, VIEWER


def _sibling(base: str, filename: str) -> str:
    parent = os.path.dirname(os.path.abspath(base))
    return os.path.join(parent, filename)


class WebDataSource:
    """Data access for the web API, backed by the same files as the TUI."""

    def __init__(
        self,
        base: str,
        ids_file: str | None = None,
        profiles_file: str | None = None,
    ):
        self.base = base
        parent = os.path.dirname(os.path.abspath(base))
        self.ids_file = ids_file or os.path.join(parent, "ids.txt")
        self.profiles_file = profiles_file or os.path.join(parent, "profiles.yaml")
        self.events_path = base + ".events.csv"
        self.worklist_path = base + ".csv"
        self.findings_json_path = _sibling(base, "findings.json")
        self.findings_status_path = _sibling(base, "findings.status.csv")
        self.scope_path = base + ".scope.txt"
        self.sitemap_path = base + ".sitemap.csv"

        self._source = self._build_source()

    # ------------------------------------------------------------------ build

    def _build_source(self) -> TUIDataSource:
        state = GroupingState()
        if os.path.exists(self.events_path):
            rows = read_events(self.events_path)
            for row in rows:
                seeds = [s for s in (row.get("matched_seed") or "").split(";") if s]
                if not seeds:
                    continue
                locations = {
                    loc for loc in (row.get("locations") or "").split(";") if loc
                }
                tags = {tag for tag in (row.get("tags") or "").split(";") if tag}
                body_keys = [
                    k for k in (row.get("body_keys") or "").split(";") if k
                ]
                query_keys = [
                    k for k in (row.get("query_keys") or "").split(";") if k
                ]
                raw_status = row.get("http_status") or row.get("status") or ""
                try:
                    http_status = int(raw_status or "")
                except ValueError:
                    http_status = raw_status or ""
                try:
                    resp_len = int(row.get("resp_len") or "")
                except ValueError:
                    resp_len = row.get("resp_len") or ""
                state.add_event(
                    timestamp=row.get("timestamp") or "",
                    method=row.get("method") or "",
                    url=row.get("url") or "",
                    http_status=http_status,
                    resp_len=resp_len,
                    source=row.get("source") or "",
                    template=row.get("template") or "",
                    locations=locations,
                    matched_seeds=seeds,
                    body_keys=body_keys,
                    query_keys=query_keys,
                    body_template=row.get("body_template") or "",
                    example_body=row.get("example_body") or "",
                    tags=tags,
                )

        status_store = StatusStore(self.base + ".status.csv")
        status_store.merge_into_groups(state.groups.values())
        seed_store = SeedStore(self.ids_file, [])
        scope_store = ScopeStore(self.base, [], warn=lambda msg: None)

        return TUIDataSource(
            VIEWER,
            state,
            seed_store=seed_store,
            scope_store=scope_store,
            ids_file=self.ids_file,
            profiles_file=self.profiles_file,
            worklist_path=self.worklist_path,
            status_store=status_store,
        )

    def _refresh(self) -> None:
        """Rebuild the in-memory source so disk changes are visible."""
        self._source = self._build_source()

    # ------------------------------------------------------------------ read

    def endpoints(self) -> list[dict[str, Any]]:
        source = self._source
        out: list[dict[str, Any]] = []
        for g in source.groups():
            out.append(
                {
                    "key": key_string(
                        (
                            g.method or "",
                            g.template or "",
                            tuple(sorted(g.body_keys or ())),
                            tuple(sorted(getattr(g, "query_keys", ()) or ())),
                        )
                    ),
                    "method": g.method,
                    "template": g.template,
                    "id_location": g.id_location,
                    "matched_seed": g.matched_seed,
                    "body_keys": list(g.body_keys or []),
                    "query_keys": list(getattr(g, "query_keys", ()) or []),
                    "body_template": g.body_template,
                    "example_body": g.example_body,
                    "sample_ids": list(g.sample_ids or []),
                    "example_url": g.example_url,
                    "http_status": g.http_status,
                    "resp_len": g.resp_len,
                    "hits": g.hits,
                    "status": g.status,
                    "notes": g.notes,
                    "tags": sorted(g.tags or []),
                    "source": g.source,
                    "first_seen": g.first_seen,
                    "last_seen": g.last_seen,
                }
            )
        return out

    def endpoint_detail(self, key: str) -> dict[str, Any] | None:
        for g in self._source.groups():
            gkey = key_string(
                (
                    g.method or "",
                    g.template or "",
                    tuple(sorted(g.body_keys or ())),
                    tuple(sorted(getattr(g, "query_keys", ()) or ())),
                )
            )
            if gkey == key:
                return {
                    "key": gkey,
                    "method": g.method,
                    "template": g.template,
                    "id_location": g.id_location,
                    "matched_seed": g.matched_seed,
                    "body_keys": list(g.body_keys or []),
                    "query_keys": list(getattr(g, "query_keys", ()) or []),
                    "body_template": g.body_template,
                    "example_body": g.example_body,
                    "sample_ids": list(g.sample_ids or []),
                    "example_url": g.example_url,
                    "http_status": g.http_status,
                    "resp_len": g.resp_len,
                    "hits": g.hits,
                    "status": g.status,
                    "notes": g.notes,
                    "tags": sorted(g.tags or []),
                    "source": g.source,
                    "first_seen": g.first_seen,
                    "last_seen": g.last_seen,
                }
        return None

    def coverage(self) -> list[dict[str, Any]]:
        source = self._source
        out: list[dict[str, Any]] = []
        for seed in sorted(source.state.coverage):
            items = []
            for key_tuple in sorted(source.state.coverage[seed]):
                method, template, _bk, _qk = key_tuple
                hits = source.state.coverage[seed][key_tuple]
                items.append(
                    {
                        "method": method,
                        "template": template,
                        "hits": hits,
                    }
                )
            out.append({"seed": seed, "endpoints": items})
        return out

    def sitemap(self) -> list[dict[str, Any]]:
        path = self.sitemap_path
        if not os.path.exists(path):
            return []
        rows: list[dict[str, Any]] = []
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                rows.append({k: row.get(k) or "" for k in row.keys()})
        return rows

    def events(self) -> list[dict[str, Any]]:
        path = self.events_path
        if not os.path.exists(path):
            return []
        with open(path, newline="", encoding="utf-8") as fh:
            return [dict(r) for r in csv.DictReader(fh)]

    def findings(self) -> list[dict[str, Any]]:
        source = self._source
        findings = source.load_findings()
        out: list[dict[str, Any]] = []
        for item in findings:
            key = finding_key_of(item)
            comparison = item.get("body_comparison") or {}
            out.append(
                {
                    "key": key,
                    "method": item.get("method", ""),
                    "template": item.get("template", ""),
                    "profile": item.get("profile", ""),
                    "url": item.get("url", ""),
                    "seed": item.get("seed", ""),
                    "checked": bool(item.get("checked")),
                    "baseline_http_status": item.get("baseline_http_status"),
                    "attacker_http_status": item.get("attacker_http_status"),
                    "baseline_request_body": item.get("baseline_request_body"),
                    "attacker_request_body": item.get("attacker_request_body"),
                    "baseline_resp_body": item.get("baseline_resp_body"),
                    "attacker_resp_body": item.get("attacker_resp_body"),
                    "baseline_request_headers": item.get(
                        "baseline_request_headers"
                    )
                    or {},
                    "attacker_request_headers": item.get(
                        "attacker_request_headers"
                    )
                    or {},
                    "replaced_header_names": item.get("replaced_header_names")
                    or [],
                    "body_comparison": comparison if comparison else None,
                    "error": item.get("error") or "",
                }
            )
        return out

    def scope_values(self) -> list[str]:
        source = self._source
        return list(source.scope_values())

    def seeds(self) -> list[str]:
        source = self._source
        if source.seed_store is not None:
            return list(source.seed_store.snapshot().keys())
        found: set[str] = set()
        for g in source.state.groups.values():
            found.update(g._seeds)
        return sorted(found)

    # ------------------------------------------------------------------ write

    def toggle_check(self, key: str) -> dict[str, Any]:
        """Toggle the checked flag for a finding. Persists to sidecar."""
        findings = self.findings()
        item = next((f for f in findings if f["key"] == key), None)
        if item is None:
            raise HTTPException(status_code=404, detail="finding not found")

        source = self._source
        source.findings_status_store.load()
        new_value = not bool(item.get("checked"))
        entry = source.findings_status_store.set_checked(key, new_value)
        item["checked"] = entry["checked"]
        return {"key": key, "checked": entry["checked"]}

    def add_scope(self, value: str) -> dict[str, Any]:
        try:
            parse_scope(value)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        source = self._source
        if source.scope_store is None:
            raise HTTPException(status_code=500, detail="scope store unavailable")
        ok, message = source.scope_store.add(value)
        if not ok:
            raise HTTPException(status_code=400, detail=message)
        return {"value": value, "message": message}

    def remove_scope(self, value: str) -> dict[str, Any]:
        source = self._source
        if source.scope_store is None:
            raise HTTPException(status_code=500, detail="scope store unavailable")
        ok, message = source.scope_store.remove(value)
        if not ok:
            raise HTTPException(status_code=400, detail=message)
        return {"value": value, "message": message}

    def add_seed(self, raw: str) -> dict[str, Any]:
        source = self._source
        if source.seed_store is None:
            raise HTTPException(status_code=500, detail="seed store unavailable")
        added, kind, detail = source.seed_store.add_seed(raw)
        if not added:
            severity = 400 if kind in ("duplicate", "invalid") else 500
            raise HTTPException(status_code=severity, detail=detail)
        return {"added": added, "kind": kind, "detail": detail}


def create_app(base: str, ids_file: str | None = None,
               profiles_file: str | None = None) -> FastAPI:
    """Create the FastAPI application for the web GUI."""
    ds = WebDataSource(base, ids_file=ids_file, profiles_file=profiles_file)

    app = FastAPI(
        title="idwatch Web GUI",
        description="Passive BOLA discovery web interface.",
    )

    # Static frontend (served at / and /static/...).
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    if os.path.isdir(static_dir):
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

        @app.get("/")
        def index():
            from fastapi.responses import FileResponse
            return FileResponse(os.path.join(static_dir, "index.html"))

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/endpoints")
    def list_endpoints():
        return ds.endpoints()

    @app.get("/api/endpoint")
    def get_endpoint(key: str = Query(..., description="Endpoint group key")):
        detail = ds.endpoint_detail(key)
        if detail is None:
            raise HTTPException(status_code=404, detail="endpoint not found")
        return detail

    @app.get("/api/coverage")
    def list_coverage():
        return ds.coverage()

    @app.get("/api/sitemap")
    def list_sitemap():
        return ds.sitemap()

    @app.get("/api/events")
    def list_events():
        return ds.events()

    @app.get("/api/findings")
    def list_findings():
        return ds.findings()

    @app.post("/api/findings/check")
    def toggle_check(key: str = Query(..., description="Finding group key")):
        return ds.toggle_check(key)

    @app.get("/api/scope")
    def list_scope():
        return {"scope": ds.scope_values()}

    @app.post("/api/scope")
    def add_scope(value: str = Query(..., description="Scope domain or URL prefix")):
        return ds.add_scope(value)

    @app.delete("/api/scope")
    def remove_scope(value: str = Query(..., description="Scope domain or URL prefix")):
        return ds.remove_scope(value)

    @app.get("/api/seeds")
    def list_seeds():
        return {"seeds": ds.seeds()}

    @app.post("/api/seeds")
    def add_seed(raw: str = Query(..., description="Seed value or label=value")):
        return ds.add_seed(raw)

    return app
