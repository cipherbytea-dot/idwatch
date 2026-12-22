"""CLI: argparse, export subcommand, SIGINT finalization, live feed."""
import argparse
import os
import re
import signal
import sys
import threading
from urllib.parse import urlsplit

from .grouping import GroupingState
from .ingest import create_ingest_server
from .matcher import match_event, path_allowed
from .maxlen import MaxLenConfig
from .report import (
    EventWriter, RequestWriter, build_raw_request, read_events, truncate,
    write_grouped,
)
from .scope import ScopeStore
from .seeds import SeedStore
from .status import StatusStore
from .utils import now_iso


def _sibling_path(base, filename):
    """Default file beside the report base (i.e. inside the target folder)."""
    parent = os.path.dirname(base)
    return os.path.join(parent, filename) if parent else filename


def _build_main_parser():
    parser = argparse.ArgumentParser(
        prog="idwatch.py",
        description=(
            "Passive BOLA discovery from Burp-mirrored HTTP traffic. "
            "Never sends requests to targets."
        ),
        epilog=(
            "Subcommands: python idwatch.py export --out BASE  "
            "(rebuild BASE.csv + BASE.xlsx + BASE.sitemap.csv from BASE.events.csv);  "
            "python idwatch.py tui --out BASE  (viewer TUI over an existing report)."
        ),
    )
    parser.add_argument(
        "--scope", action="append", default=[], metavar="VALUE",
        help=(
            "Repeatable (OR). Domain like vercel.com (host or subdomain) or URL "
            "prefix like https://vercel.com/api. Union with BASE.scope.txt at startup."
        ),
    )
    parser.add_argument("--include", metavar="REGEX", help="Keep only paths matching REGEX.")
    parser.add_argument("--exclude", metavar="REGEX", help="Drop paths matching REGEX.")
    parser.add_argument(
        "--ids-file", default=None, metavar="PATH",
        help=(
            "Seed file, one full ID per line, hot-reloaded "
            "(default: ids.txt beside --out)."
        ),
    )
    parser.add_argument(
        "--profiles-file", default=None, metavar="PATH",
        help=(
            "Attacker credential profiles for autorize (default: "
            "profiles.yaml beside --out)."
        ),
    )
    parser.add_argument(
        "--id", action="append", default=[], metavar="[label=]VALUE",
        help=(
            "Extra seed (repeatable). Optional label gives placeholder {label}; "
            "without label placeholder is {seeder}. Prefix d= disables dedup "
            "across different JSON bodies for that seed."
        ),
    )
    parser.add_argument(
        "--out", default="report", metavar="BASE",
        help=(
            "Output base path (default: report) -> BASE.events.csv, BASE.csv, "
            "BASE.xlsx, BASE.sitemap.csv."
        ),
    )
    parser.add_argument("--port", type=int, default=9000, help="Ingest port (default: 9000).")
    parser.add_argument(
        "--max-body", type=int, default=None, metavar="BYTES",
        help=(
            "Max JSON body bytes to scan. Overrides BASE.maxlen for this run "
            "(default: BASE.maxlen, else 65536)."
        ),
    )
    parser.add_argument(
        "--min-get-resp-len", type=int, default=None, metavar="BYTES",
        help=(
            "Minimum GET response length to keep. Overrides BASE.maxlen for "
            "this run (default: BASE.maxlen, else 700)."
        ),
    )
    parser.add_argument(
        "--max-resp-body", type=int, default=65536, metavar="BYTES",
        help="Max response body bytes stored per event (default: 65536).",
    )
    parser.add_argument(
        "--proxy-only", action="store_true",
        help="Only keep events whose source is proxy.",
    )
    parser.add_argument(
        "--learn", action="store_true",
        help="Reserved positional learning flag (default OFF; no-op in MVP).",
    )
    parser.add_argument(
        "--tui", action="store_true",
        help="Open the interactive TUI (requires: pip install textual).",
    )
    return parser


def _as_int_or_blank(value):
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value == value:
        return int(value)
    return ""


def _raw_response_text(event):
    """Response status line + Content-Type + raw body from live mirrored data."""
    status = event.get("status")
    if status in (None, ""):
        status = event.get("http_status")
    status_text = "" if status in (None, "") else str(status)
    resp_len = event.get("resp_len")
    ctype = event.get("resp_content_type")
    if not isinstance(ctype, str):
        ctype = ""
    line = f"HTTP {status_text or '?'}"
    if resp_len not in (None, ""):
        line += f"  resp_len={resp_len}"
    lines = [line]
    if ctype:
        lines.append(f"Content-Type: {ctype}")
    lines.append("")
    body = event.get("resp_body")
    if isinstance(body, str) and body:
        lines.append(body)
    return "\n".join(lines)


def _request_text_for_row(row):
    """Rebuild raw request display from an events.csv row (viewer mode)."""
    return build_raw_request({
        "method": row.get("method"),
        "url": row.get("url"),
        "content_type": row.get("content_type"),
        "body": row.get("example_body") or row.get("body"),
        "raw_request": row.get("raw_request") or "",
    })


def _state_from_rows(rows, seed_store=None):
    """Rebuild grouping state from BASE.events.csv rows (export)."""
    state = GroupingState()
    for row in rows:
        seeds = [s for s in (row.get("matched_seed") or "").split(";") if s]
        if not seeds:
            continue
        locations = {loc for loc in (row.get("locations") or "").split(";") if loc}
        tags = {tag for tag in (row.get("tags") or "").split(";") if tag}
        dedup_off = "dedup-off" in tags
        if not dedup_off and seed_store is not None:
            dedup_off = any(seed_store.is_dedup_off(seed) for seed in seeds)
        body_keys = [k for k in (row.get("body_keys") or "").split(";") if k]
        query_keys = [k for k in (row.get("query_keys") or "").split(";") if k]
        raw_status = row.get("http_status")
        if raw_status is None:
            raw_status = row.get("status") or ""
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
            dedup_off=dedup_off,
        )
    return state


def _run_export(argv):
    parser = argparse.ArgumentParser(
        prog="idwatch.py export",
        description="Rebuild BASE.csv and BASE.xlsx from BASE.events.csv.",
    )
    parser.add_argument(
        "--out", default="report", metavar="BASE",
        help="Output base path (default: report).",
    )
    args = parser.parse_args(argv)
    base = args.out
    events_path = base + ".events.csv"
    if not os.path.exists(events_path):
        print(f"[error] {events_path} not found", file=sys.stderr)
        return 2
    rows = read_events(events_path)
    seed_store = SeedStore(_sibling_path(base, "ids.txt"), [])
    state = _state_from_rows(rows, seed_store)
    grouped = state.sorted_groups()
    status_store = StatusStore(base + ".status.csv")
    write_grouped(base, grouped, state.coverage_rows(), status_store=status_store)
    print(
        f"[export] {len(rows)} events, {len(grouped)} groups -> "
        f"{base}.csv, {base}.xlsx, {base}.sitemap.csv"
    )
    return 0


def _run_tui_viewer(argv):
    """Viewer TUI over an existing report (no ingest server)."""
    parser = argparse.ArgumentParser(
        prog="idwatch.py tui",
        description="Browse an existing idwatch report in a viewer TUI.",
    )
    parser.add_argument(
        "--out", default="report", metavar="BASE",
        help="Output base path to read (default: report).",
    )
    parser.add_argument(
        "--ids-file", default=None, metavar="PATH",
        help="Seed file written by TUI seed edits (default: ids.txt beside --out).",
    )
    parser.add_argument(
        "--profiles-file", default=None, metavar="PATH",
        help="Attacker credential profiles file (default: profiles.yaml beside --out).",
    )
    args = parser.parse_args(argv)
    base = args.out
    ids_file = args.ids_file or _sibling_path(base, "ids.txt")
    profiles_file = args.profiles_file or _sibling_path(base, "profiles.yaml")
    events_path = base + ".events.csv"
    if not os.path.exists(events_path):
        print(f"[error] {events_path} not found", file=sys.stderr)
        return 2

    try:
        from .tui.app import IdWatchApp
        from .tui.data import TUIDataSource, VIEWER
    except ImportError:
        print(
            "TUI requires 'textual'. Install with: pip install textual",
            file=sys.stderr,
        )
        return 1

    rows = read_events(events_path)
    seed_store = SeedStore(ids_file, [])
    state = _state_from_rows(rows, seed_store)
    status_store = StatusStore(base + ".status.csv")
    status_store.merge_into_groups(state.groups.values())
    scope_store = ScopeStore(
        base, [], warn=lambda msg: print(f"[warn] {msg}", file=sys.stderr)
    )
    source = TUIDataSource(
        VIEWER, state, seed_store=seed_store, scope_store=scope_store,
        ids_file=ids_file, profiles_file=profiles_file,
        worklist_path=base + ".csv",
        status_store=status_store,
    )
    for row in rows:
        seeds = row.get("matched_seed") or ""
        raw_status = row.get("http_status")
        if raw_status is None:
            raw_status = row.get("status") or ""
        source.record_event({
            "timestamp": row.get("timestamp") or "",
            "method": row.get("method") or "",
            "template": row.get("template") or "",
            "url": row.get("url") or "",
            "http_status": raw_status,
            "seed": seeds,
            "tags": row.get("tags") or "",
            "matched": bool(seeds),
            "reason": "" if seeds else "skip",
            "resp_len": row.get("resp_len") or "",
            "req_text": _request_text_for_row(row),
            "resp_text": _raw_response_text(row),
        })
    IdWatchApp(source).run()
    return 0


def _run_server(argv):
    parser = _build_main_parser()
    args = parser.parse_args(argv)

    if args.max_body is not None and args.max_body <= 0:
        parser.error("--max-body must be greater than 0")
    if args.min_get_resp_len is not None and args.min_get_resp_len < 0:
        parser.error("--min-get-resp-len must be 0 or greater")
    if args.max_resp_body < 0:
        parser.error("--max-resp-body must be 0 or greater")
    # --learn accepted; positional learning is intentionally inactive by default.

    # Length limits: CLI flags win for this run, otherwise BASE.maxlen, else
    # the historical defaults (65536 / 700). The TUI mutates this same object.
    maxlen = MaxLenConfig.load(args.out + ".maxlen")
    if args.max_body is not None:
        maxlen.max_body = args.max_body
    if args.min_get_resp_len is not None:
        maxlen.min_get_resp_len = args.min_get_resp_len

    try:
        scope_store = ScopeStore(
            args.out, args.scope,
            warn=lambda msg: print(f"[warn] {msg}", file=sys.stderr),
        )
    except ValueError as exc:
        parser.error(str(exc))
    if not scope_store.has_rules():
        parser.error(
            "at least one --scope or non-empty BASE.scope.txt is required "
            "(default deny)"
        )
    try:
        include_re = re.compile(args.include) if args.include else None
        exclude_re = re.compile(args.exclude) if args.exclude else None
    except re.error as exc:
        parser.error(f"invalid regex: {exc}")

    ids_file = args.ids_file or _sibling_path(args.out, "ids.txt")
    profiles_file = args.profiles_file or _sibling_path(args.out, "profiles.yaml")
    seed_store = SeedStore(ids_file, args.id)
    events_path = args.out + ".events.csv"
    if os.path.exists(events_path):
        existing_rows = read_events(events_path)
        state = _state_from_rows(existing_rows, seed_store)
    else:
        state = GroupingState()
    lock = threading.Lock()
    writer = EventWriter(args.out, max_resp_body=args.max_resp_body)
    request_writer = RequestWriter(args.out)
    status_store = StatusStore(args.out + ".status.csv")
    stats = {"received": 0, "matched": 0}

    def _persist_retro(event, row):
        """Persist a retroactively matched event (ingest lock already held).

        Only rows that now pass scope + seed are written, so drop-before-store
        still holds. Archive bodies keep autorize baselines intact.
        """
        writer.append(row)
        scope_raw = scope_store.match_scope(event.get("url") or "")
        raw_request = event.get("req_text") or ""
        if scope_raw is None or not raw_request:
            return
        try:
            request_writer.write(scope_raw, {
                "raw_request": raw_request,
                "resp_body": row.get("resp_body") or "",
                "resp_content_type": row.get("resp_content_type") or "",
            })
        except OSError:
            pass

    # TUI bridge (in-memory only, never persisted). Created even before the
    # textual import so the ingest callback can stay identical in both modes.
    tui_source = None
    if getattr(args, "tui", False):
        from .tui.data import LIVE, TUIDataSource
        tui_source = TUIDataSource(
            LIVE, state, seed_store=seed_store, scope_store=scope_store,
            ids_file=ids_file, profiles_file=profiles_file,
            worklist_path=args.out + ".csv",
            status_store=status_store,
            maxlen=maxlen,
            lock=lock,
            retro_persist=_persist_retro,
        )

    def process(event):
        with lock:
            stats["received"] += 1
            seed_store.refresh()

            method = event.get("method")
            url = event.get("url")
            if not isinstance(method, str) or not isinstance(url, str):
                return
            method = method.strip()
            if not method or not url:
                return

            timestamp = event.get("timestamp")
            if not isinstance(timestamp, str) or not timestamp:
                timestamp = now_iso()
            status = _as_int_or_blank(event.get("status"))
            try:
                path_only = urlsplit(url).path or "/"
            except ValueError:
                path_only = "/"

            def record(matched, template=None, seed="", tags="", reason=""):
                if tui_source is None:
                    return
                tui_source.record_event({
                    "timestamp": timestamp, "method": method,
                    "template": template or path_only, "url": url,
                    "http_status": status, "seed": seed, "tags": tags,
                    "matched": matched, "reason": reason,
                    "source": source,
                    "resp_len": _as_int_or_blank(event.get("resp_len")),
                    "req_text": build_raw_request(event),
                    "resp_text": _raw_response_text(event),
                })

            source = event.get("source")
            if not isinstance(source, str) or not source:
                source = "other"
            if args.proxy_only and source != "proxy":
                record(False, reason="source")
                return

            # Drop-before-store: out-of-scope / filtered traffic is never written.
            if not scope_store.match(url):
                record(False, reason="out-of-scope")
                return
            if not path_allowed(url, include_re, exclude_re):
                record(False, reason="filtered")
                return

            # Small responses carry no useful object data; drop before matching.
            # Only apply to GET; non-GET (POST, PUT, PATCH, DELETE, etc.)
            # can have meaningful empty responses (204, 304, etc.).
            resp_len = _as_int_or_blank(event.get("resp_len"))
            method_upper = (method or "").upper()
            if method_upper == "GET" and (
                not isinstance(resp_len, int)
                or resp_len < maxlen.min_get_resp_len
            ):
                record(False, reason="small-response")
                return

            content_type = event.get("content_type")
            if not isinstance(content_type, str):
                content_type = ""

            body = event.get("body")
            if body is not None and not isinstance(body, str):
                body = None
            if isinstance(body, str) and maxlen.max_body > 0:
                if len(body.encode("utf-8", "ignore")) > maxlen.max_body:
                    body = None
            resp_body = event.get("resp_body")
            if resp_body is not None and not isinstance(resp_body, str):
                resp_body = None
            if isinstance(resp_body, str) and args.max_resp_body >= 0:
                encoded = resp_body.encode("utf-8", "ignore")
                limit = args.max_resp_body
                if limit == 0:
                    resp_body = ""
                elif len(encoded) > limit:
                    resp_body = encoded[:limit].decode("utf-8", "ignore")
            resp_content_type = event.get("resp_content_type")
            if not isinstance(resp_content_type, str):
                resp_content_type = ""

            try:
                result = match_event(url, body, seed_store)
            except Exception:
                record(False, reason="error")
                return
            if not result.matched:
                record(False, reason="no-seed")
                return

            stats["matched"] += 1
            seeds_text = ";".join(sorted(result.matched_seeds))
            tags_text = ";".join(sorted(result.tags))
            locs_text = ";".join(sorted(result.locations))
            keys_text = ";".join(result.body_keys)
            qkeys_text = ";".join(result.query_keys)
            example_body = body if body is not None else ""

            group = state.add_event(
                timestamp=timestamp, method=method, url=url, http_status=status,
                resp_len=resp_len, source=source, template=result.template,
                locations=result.locations, matched_seeds=result.matched_seeds,
                body_keys=result.body_keys, query_keys=result.query_keys,
                body_template=result.body_template,
                example_body=example_body, tags=result.tags,
                dedup_off=result.dedup_off,
            )
            if tui_source is not None:
                tui_source.touch_group(group)
            writer.append({
                "timestamp": timestamp,
                "method": method,
                "url": url,
                "http_status": status,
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
            })
            # Full raw HTTP request goes to a per-scope file only for events
            # that passed every ingest filter (scope, path, size, seed, source).
            scope_raw = scope_store.match_scope(url)
            if scope_raw is not None:
                try:
                    request_writer.write(scope_raw, event)
                except OSError:
                    pass
            print(
                f"[{timestamp}] {method} {result.template} "
                f"seed={seeds_text} loc={result.id_location} "
                f"http_status={status} tags={tags_text} hits={group.hits}",
                flush=True,
            )
            record(True, result.template, seeds_text, tags_text)

    def _handle_term(signum, frame):
        raise KeyboardInterrupt()

    try:
        signal.signal(signal.SIGTERM, _handle_term)
    except (ValueError, OSError):
        pass

    server = create_ingest_server(args.port, process)
    scope_display = ", ".join(scope_store.raw_values()) or "-"
    print(
        f"[idwatch] listening on http://127.0.0.1:{args.port}/ingest | "
        f"scopes={scope_display} | seeds={len(seed_store.snapshot())} | "
        f"out={args.out}",
        flush=True,
    )

    tui_app = None
    if tui_source is not None:
        try:
            from .tui.app import IdWatchApp
        except ImportError:
            print(
                "[warn] TUI requires 'textual'. Install with: pip install textual",
                file=sys.stderr,
            )
            print("[warn] falling back to plain CLI mode", file=sys.stderr)
            tui_source = None
        else:
            tui_app = IdWatchApp(tui_source)

    if tui_app is not None:
        # Ingest keeps running in a background thread while the TUI owns stdin.
        server_thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.25},
            daemon=True,
            name="idwatch-ingest",
        )
        server_thread.start()
        try:
            tui_app.run()
        finally:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
            with lock:
                grouped = state.sorted_groups()
                write_grouped(
                    args.out, grouped, state.coverage_rows(),
                    status_store=status_store,
                )
                writer.close()
                print(
                    f"[idwatch] summary: received={stats['received']} "
                    f"matched={stats['matched']} groups={len(grouped)}"
                )
        return 0

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        with lock:
            grouped = state.sorted_groups()
            write_grouped(
                args.out, grouped, state.coverage_rows(),
                status_store=status_store,
            )
            writer.close()
            print(
                f"[idwatch] summary: received={stats['received']} "
                f"matched={stats['matched']} groups={len(grouped)}"
            )
            print(
                f"[idwatch] wrote {args.out}.events.csv, {args.out}.csv, "
                f"{args.out}.sitemap.csv "
                f"(+ {args.out}.xlsx if openpyxl is installed)"
            )
    return 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "export":
        return _run_export(argv[1:])
    if argv and argv[0] == "tui":
        return _run_tui_viewer(argv[1:])
    return _run_server(argv)
