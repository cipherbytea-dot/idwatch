"""Main Textual application for idwatch."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import threading

from textual.app import App
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Input

from .screens import (
    AttackerProfileModal, CompareScreen, CoverageScreen, EndpointsScreen,
    EventsScreen, HelpScreen, InputModal, MaxLenModal, ScopeOverlay,
    SitemapScreen,
)
from .themes import IDWATCH_THEME
from ..status import finding_key_of


def _project_root():
    """Locate project root by finding the autorize package marker.

    More robust than counting directory levels from this file, so moving
    TUI modules around does not break the background subprocess cwd.
    """
    start = os.path.dirname(os.path.abspath(__file__))
    current = start
    while True:
        if os.path.exists(os.path.join(current, "autorize", "autorize.py")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return os.path.dirname(os.path.dirname(start))


def _worklist_group_key(row):
    """Compute group key from worklist CSV row (same format as findings.status.csv)."""
    method = (row.get("method") or "").upper().strip()
    template = (row.get("template") or "").strip()
    body_keys = tuple(sorted(k.strip() for k in (row.get("body_keys") or "").split(";") if k.strip()))
    query_keys = tuple(sorted(k.strip() for k in (row.get("query_keys") or "").split(";") if k.strip()))
    return "|".join([method, template, ";".join(body_keys), ";".join(query_keys)])


def _load_checked_keys(status_path):
    """Load checked keys from findings.status.csv."""
    checked = set()
    if not os.path.exists(status_path):
        return checked
    try:
        with open(status_path, "r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if (row.get("checked") or "").strip().lower() == "true":
                    checked.add((row.get("group_key") or "").strip())
    except Exception:
        pass
    return checked


APP_CSS = """
Screen {
    background: #1a1b26;
    color: #c0caf5;
}
#session {
    height: 2;
    width: 1fr;
    padding: 0 1;
    background: #1a1b26;
}
#session-line1, #session-line2 {
    height: 1;
    width: 1fr;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}
#keys {
    height: 1;
    padding: 0 1;
    background: #1a1b26;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}
#panel {
    height: 1fr;
    width: 1fr;
    background: #1a1b26;
    border: round #414868;
    border-title-align: center;
    padding: 0 1;
}
#table, #events, #coverage, #sitemap, #compare-table {
    height: 1fr;
    width: 1fr;
    background: #1a1b26;
}
#compare-table {
    height: 30%;
    min-height: 6;
}
#compare-panes {
    height: 1fr;
    width: 1fr;
    layout: horizontal;
}
.compare-pane {
    width: 1fr;
    height: 1fr;
    border: round #414868;
    border-title-align: center;
    padding: 0 1;
    margin-right: 1;
    overflow-y: auto;
}
#compare-baseline, #compare-attacker {
    height: auto;
    width: 1fr;
}
#compare-diff {
    height: 10;
    min-height: 5;
    width: 1fr;
    border-top: solid #414868;
    overflow-y: auto;
    padding: 0 1;
}
#detail {
    height: 40%;
    min-height: 10;
    width: 1fr;
    border-top: solid #414868;
    border-title-align: center;
    padding: 0;
    overflow-y: auto;
}
#event-detail-wrap {
    height: auto;
    max-height: 60%;
    width: 1fr;
}
#event-detail {
    height: auto;
    max-height: 6;
    width: 1fr;
    border-top: solid #414868;
    border-title-align: left;
    padding: 0 1;
    overflow-y: auto;
    background: #1a1b26;
}
#event-bodies {
    height: 12;
    width: 1fr;
    layout: horizontal;
}
.event-pane {
    width: 1fr;
    height: 1fr;
    border: round #414868;
    border-title-align: center;
    padding: 0 1;
    margin-right: 1;
    overflow-y: auto;
    background: #1a1b26;
}
#event-req-body, #event-resp-body {
    height: auto;
    width: 1fr;
}
#help {
    padding: 0 1;
    height: 1fr;
    width: 1fr;
    overflow-y: auto;
}
#filter {
    display: none;
    height: 3;
    border: tall #7aa2f7;
    padding: 0 1;
}
#filter.visible {
    display: block;
}
#footer {
    height: 1;
    width: 1fr;
    background: #24283b;
    layout: horizontal;
}
#screen-pill {
    height: 1;
    width: auto;
    background: #7aa2f7;
    color: #1a1b26;
    text-style: bold;
    padding: 0 1;
}
#global-keys {
    height: 1;
    width: auto;
    color: #565f89;
    padding: 0 1;
}
#footer-msg {
    height: 1;
    width: 1fr;
    color: #565f89;
    text-align: center;
    text-wrap: nowrap;
    text-overflow: ellipsis;
    padding: 0 1;
}
#clock {
    height: 1;
    width: auto;
    color: #565f89;
    padding: 0 1;
}
.hidden {
    display: none;
}
NotesModal {
    align: center middle;
}
#notes-dialog {
    width: 70%;
    height: auto;
    background: #24283b;
    border: thick #7aa2f7;
    padding: 1 2;
}
#notes-title {
    text-style: bold;
    color: #c0caf5;
}
#notes-input {
    margin: 1 0;
}
#notes-hint {
    color: #565f89;
}
.maxlen-label {
    color: #565f89;
    margin: 1 0 0 0;
}
#maxlen-body, #maxlen-get {
    margin: 0 0 1 0;
}
#status-options {
    height: auto;
    max-height: 10;
    margin: 1 0;
}
ScopeOverlay {
    align: center middle;
}
#scope-dialog {
    width: 80%;
    height: 70%;
    background: #24283b;
    border: thick #7aa2f7;
    padding: 1 2;
}
#scope-title {
    text-style: bold;
    color: #c0caf5;
}
#allow-title, #deny-title {
    height: 1;
    margin: 0 0 0 0;
}
#allow-table, #deny-table {
    height: 1fr;
    margin: 0 0 1 0;
}
#scope-hint {
    color: #565f89;
}
AttackerProfileModal {
    align: center middle;
}
#profile-list-dialog {
    width: 85%;
    height: 80%;
    background: #24283b;
    border: thick #7aa2f7;
    padding: 1 2;
}
#profiles-table {
    height: 1fr;
    margin: 1 0;
}
#profile-detail {
    height: auto;
    max-height: 40%;
    overflow-y: auto;
    color: #c0caf5;
}
ProfileEditorModal {
    align: center middle;
}
#profile-editor-dialog {
    width: 90%;
    height: 85%;
    background: #24283b;
    border: thick #7aa2f7;
    padding: 1 2;
}
#profile-name {
    margin-bottom: 1;
}
#profile-rows {
    height: 1fr;
    overflow-y: auto;
}
.profile-row {
    height: auto;
    margin-bottom: 1;
}
.profile-row Input {
    width: 1fr;
}
.profile-row .prof-del {
    width: auto;
    min-width: 8;
    margin-left: 1;
}
#profile-actions {
    height: auto;
    margin-top: 1;
}
#profile-actions Button {
    margin-right: 1;
}
#profile-error {
    color: #f7768e;
    height: auto;
    margin-top: 1;
}
"""


class IdWatchApp(App):
    """Read-only TUI over the passive BOLA engine state."""

    CSS = APP_CSS
    TITLE = "idwatch"
    SUB_TITLE = "passive BOLA discovery"

    SCREENS = {
        "endpoints": EndpointsScreen,
        "coverage": CoverageScreen,
        "events": EventsScreen,
        "sitemap": SitemapScreen,
        "compare": CompareScreen,
        "help": HelpScreen,
    }
    BINDINGS = [
        Binding("1", "show_endpoints", "Endpoints"),
        Binding("2", "show_coverage", "Coverage"),
        Binding("3", "show_events", "Events"),
        Binding("4", "show_sitemap", "Sitemap"),
        Binding("5", "show_compare", "Compare"),
        Binding("question_mark", "show_help", "Help"),
        Binding("r", "refresh_data", "Refresh"),
        Binding("i", "add_seed", "Add seed"),
        Binding("d", "add_dedup_seed", "Dedup-off seed"),
        Binding("o", "manage_scope", "Scope"),
        Binding("l", "manage_limits", "Batas len"),
        Binding("a", "manage_profiles", "Profiles"),
        Binding("A", "manage_profiles", "Profiles", show=False),
        Binding("shift+a", "manage_profiles", "Profiles", show=False),
        Binding("q", "quit_app", "Quit"),
        Binding("ctrl+c", "copy_or_quit", "Quit / Copy selection", priority=True),
    ]

    def __init__(self, source):
        super().__init__()
        self.source = source
        self.endpoint_prefix = ""
        self._autorize_proc = None

    def on_mount(self):
        self.register_theme(IDWATCH_THEME)
        self.theme = "idwatch"
        # push (not switch) so the very first screen has a result callback.
        self.push_screen("endpoints")
        # Poll the bridge every 500ms; screens no-op when nothing changed.
        self.set_interval(0.5, self._tick)

    def _tick(self):
        screen = self.screen
        refresh = getattr(screen, "refresh_from_source", None)
        if refresh is not None:
            try:
                refresh()
            except Exception:
                # A single render failure must never kill the TUI.
                pass

    # --- navigation --------------------------------------------------------

    def action_show_endpoints(self):
        self.switch_screen("endpoints")

    def action_show_coverage(self):
        self.switch_screen("coverage")

    def action_show_events(self):
        self.switch_screen("events")

    def action_show_sitemap(self):
        self.switch_screen("sitemap")

    def action_show_compare(self):
        self.switch_screen("compare")

    def action_show_help(self):
        self.switch_screen("help")

    def action_refresh_data(self):
        screen = self.screen
        refresh = getattr(screen, "refresh_from_source", None)
        if refresh is not None:
            refresh(force=True)
        self.notify("refreshed")

    # --- seed / scope editing ---------------------------------------------

    def _blocked_for_edit_key(self):
        if isinstance(self.screen, ModalScreen):
            return True
        focused = self.focused
        return isinstance(focused, Input)

    def _refresh_active(self):
        screen = self.screen
        if isinstance(screen, ModalScreen):
            return
        refresh = getattr(screen, "refresh_from_source", None)
        if refresh is not None:
            try:
                refresh(force=True)
                return
            except Exception:
                pass
        status = getattr(screen, "refresh_status", None)
        if status is not None:
            try:
                status()
            except Exception:
                pass

    def action_add_seed(self):
        if self._blocked_for_edit_key():
            return

        def apply(value):
            if value is None:
                return
            raw = str(value).strip()
            if not raw:
                self.notify("seed tidak boleh kosong", severity="warning")
                return
            added, kind, detail = self.source.add_seed(raw)
            if added:
                ids_file = getattr(self.source, "ids_file", "ids.txt")
                suffix = (
                    " (berlaku untuk sesi live berikutnya)"
                    if getattr(self.source, "mode", "") == "viewer"
                    else ""
                )
                self.notify(
                    f"seed aktif: {detail} (ditambahkan ke {ids_file}) "
                    f"\u2014 berlaku mulai traffic berikutnya{suffix}"
                )
            else:
                severity = "warning" if kind in ("duplicate", "invalid") else "error"
                self.notify(detail, severity=severity)
            self._refresh_active()

        self.push_screen(
            InputModal(
                "Seed baru (nilai atau label=nilai):",
                "12345 atau user=999",
            ),
            apply,
        )

    def action_add_dedup_seed(self):
        if self._blocked_for_edit_key():
            return

        def apply(value):
            if value is None:
                return
            raw = str(value).strip()
            if not raw:
                self.notify("seed tidak boleh kosong", severity="warning")
                return
            spec = raw if raw.startswith(("d=", "d:")) else f"d={raw}"
            added, kind, detail = self.source.add_seed(spec)
            if added:
                ids_file = getattr(self.source, "ids_file", "ids.txt")
                suffix = (
                    " (berlaku untuk sesi live berikutnya)"
                    if getattr(self.source, "mode", "") == "viewer"
                    else ""
                )
                self.notify(
                    f"seed dedup-off aktif: {detail} "
                    f"(ditambahkan ke {ids_file}) \u2014 beda body JSON "
                    f"tidak di-dedup{suffix}"
                )
            else:
                severity = "warning" if kind in ("duplicate", "invalid") else "error"
                self.notify(detail, severity=severity)
            self._refresh_active()

        self.push_screen(
            InputModal(
                "Seed baru (dedup-off; beda body JSON = baris terpisah):",
                "12345 atau user=999",
            ),
            apply,
        )

    def action_manage_scope(self):
        if self._blocked_for_edit_key():
            return

        def done(_result):
            self._refresh_active()

        self.push_screen(ScopeOverlay(), done)

    def action_manage_profiles(self):
        if self._blocked_for_edit_key():
            return
        self.push_screen(AttackerProfileModal())

    def action_manage_limits(self):
        if self._blocked_for_edit_key():
            return
        getter = getattr(self.source, "get_maxlen", None)
        setter = getattr(self.source, "set_maxlen", None)
        if not callable(getter) or not callable(setter):
            self.notify("batas len tidak tersedia", severity="error")
            return
        current = getter()

        def apply(result):
            if result is None:
                return
            try:
                saved = setter(
                    max_body=result["max_body"],
                    min_get_resp_len=result["min_get_resp_len"],
                )
            except (ValueError, OSError) as exc:
                self.notify(f"gagal simpan batas len: {exc}", severity="error")
                return
            self.notify(
                "batas len disimpan: "
                f"max_body={saved['max_body']}, "
                f"min_get_resp_len={saved['min_get_resp_len']} "
                "\u2014 berlaku mulai traffic berikutnya"
            )
            self._refresh_active()

        self.push_screen(
            MaxLenModal(
                current["max_body"], current["min_get_resp_len"],
            ),
            apply,
        )

    # --- background autorize launch (Endpoints Shift+A) --------------------

    def run_autorize_background(self):
        """Launch autorize subprocess without blocking the TUI.
        Filters worklist to only include unchecked findings (checked in Compare screen)."""
        if self._blocked_for_edit_key():
            return
        if self._autorize_proc is not None and self._autorize_proc.poll() is None:
            self.notify("autorize masih berjalan", severity="warning")
            return
        get_worklist = getattr(self.source, "get_worklist_path", None)
        get_profiles = getattr(self.source, "get_profiles_path", None)
        get_findings = getattr(self.source, "get_findings_path", None)
        get_json = getattr(self.source, "get_findings_json_path", None)
        get_base = getattr(self.source, "get_findings_base", None)
        get_log = getattr(self.source, "get_autorize_log_path", None)
        get_status = getattr(self.source, "get_findings_status_path", None)
        get_bodies = getattr(self.source, "get_bodies_dir", None)
        get_events = getattr(self.source, "get_events_path", None)
        if not all((get_worklist, get_profiles, get_findings, get_json, get_base,
                    get_log, get_status, get_bodies, get_events)):
            self.notify("path autorize tidak tersedia", severity="error")
            return
        # Live Endpoints state may be newer than the last on-disk worklist.
        # Flush it first so Shift+A covers every endpoint currently shown.
        if getattr(self.source, "mode", "") == "live":
            write_worklist = getattr(self.source, "write_worklist", None)
            if callable(write_worklist):
                try:
                    write_worklist()
                except Exception as exc:
                    self.notify(f"gagal tulis worklist: {exc}", severity="error")
                    return
        worklist = str(get_worklist())
        profiles = str(get_profiles())
        bodies_dir = str(get_bodies())
        events_path = str(get_events())
        findings_json = str(get_json())
        if not os.path.exists(worklist):
            self.notify(
                f"worklist belum ada: {worklist} (jalankan export dulu)",
                severity="warning",
            )
            return
        if not os.path.exists(profiles):
            self.notify(
                f"profiles belum ada: {profiles} (tekan a untuk mengisi)",
                severity="warning",
            )
            return
        findings_path = str(get_findings())
        findings_base = str(get_base())
        log_path = str(get_log())
        status_path = str(get_status())

        # Load checked keys from sidecar
        checked_keys = _load_checked_keys(status_path)

        # Keep the full checked findings for Compare; they are skipped during
        # replay but must survive autorize rewriting findings.json.
        preserved = {}
        if checked_keys:
            try:
                old_findings = self.source.load_findings()
            except Exception:
                old_findings = []
            for item in old_findings:
                if not isinstance(item, dict):
                    continue
                key = finding_key_of(item)
                if key in checked_keys:
                    copy = dict(item)
                    copy.pop("checked", None)
                    preserved[key] = copy

        # Filter worklist: only unchecked rows
        filtered_rows = []
        try:
            with open(worklist, "r", newline="", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                fieldnames = reader.fieldnames
                for row in reader:
                    gk = _worklist_group_key(row)
                    # Skip checked rows only when their finding data was
                    # preserved. Missing checked data (e.g. lost by older
                    # versions) is replayed once to restore its Compare row.
                    if gk not in checked_keys or gk not in preserved:
                        filtered_rows.append(row)
        except Exception as exc:
            self.notify(f"gagal baca worklist: {exc}", severity="error")
            return

        if not filtered_rows:
            self.notify("Semua findings sudah di-check; tidak ada yang di-autorize", severity="warning")
            return

        # Write filtered worklist to temp file
        temp_fd, temp_worklist = tempfile.mkstemp(suffix=".csv", prefix="autorize_", text=True)
        try:
            with os.fdopen(temp_fd, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(filtered_rows)
        except Exception as exc:
            self.notify(f"gagal tulis worklist temporary: {exc}", severity="error")
            return

        try:
            parent = os.path.dirname(os.path.abspath(log_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            root = _project_root()
            cmd = [
                sys.executable, "-m", "autorize.autorize",
                "--worklist", temp_worklist,
                "--profiles", profiles,
                "--bodies-dir", bodies_dir,
                "--events", events_path,
                "--out", findings_base,
            ]
            env = dict(os.environ)
            env["PYTHONPATH"] = (
                root + os.pathsep + env.get("PYTHONPATH", "")
                if env.get("PYTHONPATH") else root
            )
            with open(log_path, "w", encoding="utf-8") as log_fh:
                proc = subprocess.Popen(
                    cmd, cwd=root, env=env,
                    stdout=log_fh, stderr=subprocess.STDOUT,
                    start_new_session=False,
                )
        except Exception as exc:
            self.notify(f"gagal menjalankan autorize: {exc}", severity="error")
            try:
                os.unlink(temp_worklist)
            except Exception:
                pass
            return
        self._autorize_proc = proc
        self._autorize_temp_worklist = temp_worklist
        self.notify(f"Autorize started (log: {log_path}, {len(filtered_rows)} unchecked)")

        def wait_worker():
            returncode = proc.wait()
            try:
                self.call_from_thread(
                    self._on_autorize_done,
                    proc, returncode, findings_path, findings_json, log_path,
                    preserved,
                )
            except Exception:
                pass
            finally:
                try:
                    os.unlink(temp_worklist)
                except Exception:
                    pass

        threading.Thread(
            target=wait_worker, name="autorize-wait", daemon=True,
        ).start()

    def _on_autorize_done(self, proc, returncode, findings_path, findings_json,
                          log_path, preserved=None):
        if self._autorize_proc is proc:
            self._autorize_proc = None
        if returncode == 0 and os.path.exists(findings_path):
            added = 0
            if preserved:
                try:
                    payload = {}
                    if os.path.exists(findings_json):
                        with open(findings_json, "r", encoding="utf-8") as fh:
                            payload = json.load(fh)
                    if not isinstance(payload, dict):
                        payload = {}
                    try:
                        new_items = self.source.load_findings()
                    except Exception:
                        raw_items = payload.get("findings")
                        new_items = raw_items if isinstance(raw_items, list) else []
                    existing = set()
                    merged = []
                    for item in new_items:
                        if not isinstance(item, dict):
                            continue
                        copy = dict(item)
                        copy.pop("checked", None)
                        merged.append(copy)
                        existing.add(finding_key_of(copy))
                    for key, item in preserved.items():
                        if key in existing:
                            continue
                        copy = dict(item)
                        copy.pop("checked", None)
                        merged.append(copy)
                        existing.add(key)
                        added += 1
                    if added:
                        payload["findings"] = merged
                        meta = payload.get("meta")
                        if not isinstance(meta, dict):
                            meta = {}
                        meta["preserved_checked"] = added
                        payload["meta"] = meta
                        tmp = findings_json + ".tmp"
                        with open(tmp, "w", encoding="utf-8") as fh:
                            json.dump(
                                payload, fh, indent=2, ensure_ascii=False,
                            )
                        os.replace(tmp, findings_json)
                except Exception:
                    added = 0
            count = None
            try:
                with open(findings_json, "r", encoding="utf-8") as fh:
                    payload = json.load(fh)
                items = payload.get("findings") if isinstance(payload, dict) else None
                if isinstance(items, list):
                    count = len(items)
            except Exception:
                count = None
            if count == 0:
                self.notify(
                    f"Autorize selesai: 0 findings; cek {log_path}",
                    severity="warning",
                )
            elif count is not None:
                if added:
                    self.notify(
                        f"Findings ready: {count} findings "
                        f"({added} sudah di-check)"
                    )
                else:
                    self.notify(f"Findings ready: {count} findings (tab 5)")
            else:
                self.notify(f"Findings ready: {findings_path}")
        else:
            self.notify(
                f"Autorize gagal (exit {returncode}); lihat {log_path}",
                severity="error",
            )

    def action_goto_endpoints_prefix(self, prefix):
        self.endpoint_prefix = prefix or ""
        self.switch_screen("endpoints")

        def apply_prefix():
            screen = self.screen
            setter = getattr(screen, "set_prefix_filter", None)
            if setter is not None:
                try:
                    setter(self.endpoint_prefix)
                except Exception:
                    pass

        try:
            self.call_after_refresh(apply_prefix)
        except Exception:
            apply_prefix()

    def action_copy_or_quit(self):
        """Ctrl+C copies selected text when present, otherwise quits."""
        selected = None
        try:
            selected = self.screen.get_selected_text()
        except Exception:
            selected = None
        if selected:
            self.copy_to_clipboard(selected)
            self.notify("teks terpilih dicopy")
            return
        self.action_quit_app()

    def action_quit_app(self):
        self.exit()
