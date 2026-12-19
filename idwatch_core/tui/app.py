"""Main Textual application for idwatch."""
from textual.app import App
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Input

from .screens import (
    AttackerProfileModal, CoverageScreen, EndpointsScreen, EventsScreen,
    HelpScreen, InputModal, ScopeOverlay, SitemapScreen,
)
from .themes import IDWATCH_THEME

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
#table, #events, #coverage, #sitemap {
    height: 1fr;
    width: 1fr;
    background: #1a1b26;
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
#scope-table {
    height: 1fr;
    margin: 1 0;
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
        "help": HelpScreen,
    }
    BINDINGS = [
        Binding("1", "show_endpoints", "Endpoints"),
        Binding("2", "show_coverage", "Coverage"),
        Binding("3", "show_events", "Events"),
        Binding("4", "show_sitemap", "Sitemap"),
        Binding("question_mark", "show_help", "Help"),
        Binding("r", "refresh_data", "Refresh"),
        Binding("i", "add_seed", "Add seed"),
        Binding("o", "manage_scope", "Scope"),
        Binding("a", "manage_profiles", "Profiles"),
        Binding("A", "manage_profiles", "Profiles", show=False),
        Binding("shift+a", "manage_profiles", "Profiles", show=False),
        Binding("q", "quit_app", "Quit"),
        Binding("ctrl+c", "quit_app", "Quit", priority=True),
    ]

    def __init__(self, source):
        super().__init__()
        self.source = source
        self.endpoint_prefix = ""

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

    def action_quit_app(self):
        self.exit()
