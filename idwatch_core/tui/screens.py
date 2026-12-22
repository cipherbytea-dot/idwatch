"""Textual screens: Endpoints, Coverage, Events, Sitemap, Compare, Help."""
import json
import os
import re

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Checkbox, DataTable, Input, OptionList, Static
from textual.widgets.option_list import Option

from ..sitemap import build_tree, total_counts, total_nodes
from ..status import STATUS_VALUES
from . import actions
from .themes import ACCENT, DIMMED, ERROR, SEED_MATCH, TEXT
from .widgets import (
    BolaTable, DetailPanel, EventLog, FooterBar, SeedPanel, SessionHeader,
    SitemapPanel, _fit, legend_text, title_text,
)


def _source(screen):
    return screen.app.source


def _confirm_clear_history(screen):
    """Shared clear-history confirmation flow (Events and Endpoints)."""
    def apply(confirmed):
        if not confirmed:
            return
        _source(screen).clear_display_history()
        screen.refresh_from_source(force=True)
        screen.notify("history TUI dibersihkan (CSV tidak dihapus)")

    screen.app.push_screen(
        ConfirmModal(
            "Hapus history TUI?",
            "Yakin ingin menghapus history TUI di layar ini? "
            "File CSV/sidecar tetap aman; request baru memuat ulang status.",
        ),
        apply,
    )


class NotesModal(ModalScreen):
    """Simple modal input for editing one candidate's notes."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(self, current, title):
        super().__init__()
        self._current = current or ""
        self._title = title

    def compose(self) -> ComposeResult:
        with Vertical(id="notes-dialog"):
            yield Static(self._title, id="notes-title")
            yield Input(value=self._current, id="notes-input")
            yield Static("enter: simpan   esc: batal", id="notes-hint")

    def on_mount(self):
        self.query_one("#notes-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted):
        self.dismiss(event.value)

    def action_cancel(self):
        self.dismiss(None)


class InputModal(ModalScreen):
    """Generic single-line modal input (seed add, scope add/edit)."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(self, title, placeholder="", value=""):
        super().__init__()
        self._title = title
        self._placeholder = placeholder
        self._value = value or ""

    def compose(self) -> ComposeResult:
        with Vertical(id="notes-dialog"):
            yield Static(self._title, id="notes-title")
            yield Input(value=self._value, placeholder=self._placeholder, id="notes-input")
            yield Static("enter: simpan   esc: batal", id="notes-hint")

    def on_mount(self):
        self.query_one("#notes-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted):
        self.dismiss(event.value)

    def action_cancel(self):
        self.dismiss(None)


class MaxLenModal(ModalScreen):
    """Edit max_body and min_get_resp_len; dismisses a dict or None."""

    BINDINGS = [
        Binding("escape", "cancel", "Batal", show=False),
        Binding("ctrl+s", "save", "Simpan", show=False),
    ]

    def __init__(self, max_body, min_get_resp_len):
        super().__init__()
        self._max_body = max_body
        self._min_get_resp_len = min_get_resp_len

    def compose(self) -> ComposeResult:
        with Vertical(id="notes-dialog"):
            yield Static("Batas panjang (len)", id="notes-title")
            yield Static("max_body JSON (byte)", classes="maxlen-label")
            yield Input(value=str(self._max_body), id="maxlen-body")
            yield Static(
                "min_get_resp_len GET (byte, default 700)",
                classes="maxlen-label",
            )
            yield Input(value=str(self._min_get_resp_len), id="maxlen-get")
            yield Static("enter/ctrl+s: simpan   esc: batal", id="notes-hint")

    def on_mount(self):
        self.query_one("#maxlen-body", Input).focus()

    def on_input_submitted(self, event: Input.Submitted):
        self.action_save()

    def action_save(self):
        try:
            max_body = int(self.query_one("#maxlen-body", Input).value.strip())
            min_get = int(self.query_one("#maxlen-get", Input).value.strip())
        except (TypeError, ValueError):
            self.app.notify("nilai len harus bilangan bulat", severity="error")
            return
        if max_body <= 0:
            self.app.notify("max_body harus > 0", severity="error")
            return
        if min_get < 0:
            self.app.notify("min_get_resp_len harus >= 0", severity="error")
            return
        self.dismiss({"max_body": max_body, "min_get_resp_len": min_get})

    def action_cancel(self):
        self.dismiss(None)


class ConfirmModal(ModalScreen):
    """Yes/no confirmation modal; dismisses True on confirm, None otherwise."""

    BINDINGS = [
        Binding("y", "confirm", "Ya", show=False),
        Binding("enter", "confirm", "Ya", show=False),
        Binding("n", "cancel", "Tidak", show=False),
        Binding("escape", "cancel", "Batal", show=False),
    ]

    def __init__(self, title, message):
        super().__init__()
        self._title = title
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="notes-dialog"):
            yield Static(self._title, id="notes-title")
            yield Static(self._message, id="notes-hint")
            yield Static("y/enter: ya   n/esc: batal")

    def action_confirm(self):
        self.dismiss(True)

    def action_cancel(self):
        self.dismiss(None)


class StatusSelectModal(ModalScreen):
    """Pick a worklist status with arrows; enter confirms and regroups."""

    BINDINGS = [
        Binding("escape", "cancel", "Batal", show=False),
    ]

    def __init__(self, current):
        super().__init__()
        self._current = (current or "TODO").upper()

    def compose(self) -> ComposeResult:
        with Vertical(id="notes-dialog"):
            yield Static("Pilih Status", id="notes-title")
            yield OptionList(
                *[Option(name, id=name) for name in STATUS_VALUES],
                id="status-options",
            )
            yield Static("\u2191/\u2193 pilih   enter: simpan   esc: batal")

    def on_mount(self):
        options = self.query_one("#status-options", OptionList)
        try:
            options.highlighted = STATUS_VALUES.index(self._current)
        except ValueError:
            pass
        options.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected):
        self.dismiss(event.option.id)

    def action_cancel(self):
        self.dismiss(None)


class ScopeOverlay(ModalScreen):
    """Overlay for allow/deny scope rules with file persistence."""

    BINDINGS = [
        Binding("escape", "close", "Tutup", show=False),
        Binding("a", "add_scope", "Tambah", show=False),
        Binding("e", "edit_scope", "Edit", show=False),
        Binding("d", "delete_scope", "Hapus", show=False),
        Binding("tab", "toggle_section", "Pindah", show=False, priority=True),
        Binding("right", "focus_deny", "Deny", show=False),
        Binding("left", "focus_allow", "Allow", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.focused_section = "allow"

    def compose(self) -> ComposeResult:
        with Vertical(id="scope-dialog"):
            yield Static("Scope Rules", id="scope-title")
            yield Static("", id="allow-title")
            yield DataTable(id="allow-table")
            yield Static("", id="deny-title")
            yield DataTable(id="deny-table")
            yield Static(
                "Tab/\u2192: DENY  \u2190: ALLOW  a: tambah  "
                "e: edit  d: hapus  esc: tutup",
                id="scope-hint",
            )

    def on_mount(self):
        for kind in ("allow", "deny"):
            table = self.query_one(f"#{kind}-table", DataTable)
            table.cursor_type = "row"
            table.add_columns("#", "Scope", "Source")
        self._populate()
        self._focus_section("allow")

    def _is_viewer(self):
        return getattr(self.app.source, "mode", "") == "viewer"

    def _table(self, kind):
        return self.query_one(f"#{kind}-table", DataTable)

    def _items(self, kind):
        try:
            return list(self.app.source.scope_items(kind))
        except TypeError:
            if kind != "allow":
                return []
            try:
                return list(self.app.source.scope_items())
            except Exception:
                return []
        except Exception:
            return []

    def _populate(self):
        for kind in ("allow", "deny"):
            table = self._table(kind)
            previous = table.cursor_row if table.row_count else 0
            table.clear()
            items = self._items(kind)
            row_style = ERROR if kind == "deny" else TEXT
            for index, (raw, source) in enumerate(items):
                table.add_row(
                    Text(str(index + 1), style=DIMMED),
                    Text(str(raw), style=row_style),
                    Text(str(source), style=DIMMED),
                )
            if items:
                row = min(max(previous, 0), len(items) - 1)
                try:
                    table.move_cursor(row=row, animate=False)
                except Exception:
                    pass
        self._update_titles()

    def _update_titles(self):
        for kind in ("allow", "deny"):
            items = self._items(kind)
            active = self.focused_section == kind
            label = kind.upper()
            tag = "ALLOW (in-scope)" if kind == "allow" else "DENY (excluded)"
            title = Text()
            title.append(("\u25b8 " if active else "  ") + tag, style=(
                f"bold {ACCENT}" if active else DIMMED
            ))
            title.append(f"  [{len(items)}]", style=DIMMED)
            if active:
                title.append("  — fokus", style=ACCENT)
            try:
                self.query_one(f"#{kind}-title", Static).update(title)
            except Exception:
                pass

    def _focus_section(self, kind):
        if kind not in ("allow", "deny"):
            kind = "allow"
        self.focused_section = kind
        self._update_titles()
        try:
            self._table(kind).focus()
        except Exception:
            pass

    def action_toggle_section(self):
        self._focus_section(
            "deny" if self.focused_section == "allow" else "allow"
        )

    def action_focus_deny(self):
        self._focus_section("deny")

    def action_focus_allow(self):
        self._focus_section("allow")

    def _selected_index(self, kind):
        items = self._items(kind)
        if not items:
            return None
        table = self._table(kind)
        row = table.cursor_row
        if row is None or row < 0 or row >= len(items):
            return None
        return row

    def _toast_suffix(self):
        return " (berlaku untuk sesi live berikutnya)" if self._is_viewer() else ""

    def action_add_scope(self):
        kind = self.focused_section
        if kind == "deny":
            title = "Tambah Scope DENY (domain atau URL prefix, boleh diawali !):"
            hint = "!staging.vercel.com atau !https://vercel.com/internal"
        else:
            title = "Tambah Scope ALLOW (domain atau URL prefix):"
            hint = "vercel.com atau https://vercel.com/api"

        def apply(value):
            if value is None:
                return
            raw = str(value).strip()
            if not raw:
                self.app.notify("scope tidak boleh kosong", severity="warning")
                return
            ok, msg = self.app.source.scope_add(raw, kind=kind)
            if ok:
                self.app.notify(
                    "scope aktif mulai traffic berikutnya" + self._toast_suffix()
                )
            else:
                self.app.notify(msg, severity="error")
            self._populate()

        self.app.push_screen(InputModal(title, hint), apply)

    def action_edit_scope(self):
        kind = self.focused_section
        index = self._selected_index(kind)
        if index is None:
            self.app.notify("tidak ada scope terpilih", severity="warning")
            return
        items = self._items(kind)
        current = items[index][0] if index < len(items) else ""
        if kind == "deny":
            title = "Edit Scope DENY (domain atau URL prefix):"
            hint = "staging.vercel.com atau https://vercel.com/internal"
        else:
            title = "Edit Scope ALLOW (domain atau URL prefix):"
            hint = "vercel.com atau https://vercel.com/api"

        def apply(value):
            if value is None:
                return
            raw = str(value).strip()
            if not raw:
                self.app.notify("scope tidak boleh kosong", severity="warning")
                return
            ok, msg = self.app.source.scope_edit(index, raw, kind=kind)
            if ok:
                self.app.notify(
                    "scope diubah mulai traffic berikutnya" + self._toast_suffix()
                )
            else:
                self.app.notify(msg, severity="error")
            self._populate()

        self.app.push_screen(
            InputModal(title, hint, value=current),
            apply,
        )

    def action_delete_scope(self):
        kind = self.focused_section
        index = self._selected_index(kind)
        if index is None:
            self.app.notify("tidak ada scope terpilih", severity="warning")
            return
        ok, msg = self.app.source.scope_remove(index, kind=kind)
        if ok:
            self.app.notify(
                "scope dihapus; baris worklist lama tetap" + self._toast_suffix()
            )
        else:
            self.app.notify(msg, severity="error")
        self._populate()

    def action_close(self):
        self.dismiss(None)


class AttackerProfileModal(ModalScreen):
    """Manage autorize attacker credential profiles (global key A)."""

    BINDINGS = [
        Binding("escape", "close", "Tutup", show=False),
        Binding("n", "new_profile", "Baru", show=False),
        Binding("e", "edit_profile", "Edit", show=False),
        Binding("d", "delete_profile", "Hapus", show=False),
    ]

    def __init__(self):
        super().__init__()
        self._profiles = []
        self._show_detail = True

    def compose(self) -> ComposeResult:
        with Vertical(id="profile-list-dialog"):
            yield Static(
                "Attacker Profiles (autorize)  "
                "(n: baru  e: edit  d: hapus  enter: detail  esc: tutup)",
                id="notes-title",
            )
            yield DataTable(id="profiles-table")
            yield Static("", id="profile-detail")
            yield Static(
                "Disimpan ke profiles.yaml target ini.",
                id="notes-hint",
            )

    def on_mount(self):
        table = self.query_one("#profiles-table", DataTable)
        table.cursor_type = "row"
        table.add_columns("#", "Profile", "Status", "Headers")
        self._reload()
        table.focus()

    def _reload(self):
        try:
            self._profiles = self.app.source.load_profiles()
        except Exception as exc:
            self._profiles = []
            self.app.notify(str(exc), severity="error")
        self._populate()

    def _populate(self):
        table = self.query_one("#profiles-table", DataTable)
        previous = table.cursor_row if table.row_count else 0
        table.clear()
        for index, profile in enumerate(self._profiles):
            table.add_row(
                str(index + 1),
                profile["name"],
                "enabled" if profile.get("enabled", True) else "disabled",
                str(len(profile.get("headers") or {})),
            )
        if self._profiles:
            row = min(max(previous, 0), len(self._profiles) - 1)
            try:
                table.move_cursor(row=row, animate=False)
            except Exception:
                pass
        self._update_detail()

    def _selected(self):
        table = self.query_one("#profiles-table", DataTable)
        row = table.cursor_row
        if row is None or row < 0 or row >= len(self._profiles):
            return None
        return self._profiles[row]

    def _update_detail(self):
        detail = self.query_one("#profile-detail", Static)
        profile = self._selected()
        if profile is None:
            detail.update(
                "Belum ada profil. Tekan n untuk membuat profil attacker."
            )
            return
        headers = profile.get("headers") or {}
        state = "enabled" if profile.get("enabled", True) else "disabled"
        if not headers:
            text = f"{profile['name']} [{state}]\n(no headers)"
        else:
            lines = [f"{key}: {value}" for key, value in headers.items()]
            text = f"{profile['name']} [{state}]\n" + "\n".join(lines)
        detail.update(text)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
        self._update_detail()

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        self._show_detail = not self._show_detail
        detail = self.query_one("#profile-detail", Static)
        detail.set_class(not self._show_detail, "hidden")

    def _open_editor(self, profile, original_name):
        def apply(result):
            self._apply_editor(result)

        self.app.push_screen(
            ProfileEditorModal(profile, original_name), apply
        )

    def _apply_editor(self, result):
        if not result:
            return
        name = result["name"]
        headers = result["headers"]
        enabled = bool(result.get("enabled", True))
        original = result.get("original_name")
        if any(
            p["name"] == name and p["name"] != original
            for p in self._profiles
        ):
            self.app.notify(f"profil '{name}' sudah ada", severity="error")
            self._open_editor(result, original)
            return

        if original is None:
            updated = [dict(p) for p in self._profiles]
            updated.append({"name": name, "headers": headers, "enabled": enabled})
        else:
            updated = []
            for profile in self._profiles:
                if profile["name"] == original:
                    updated.append({
                        "name": name, "headers": headers, "enabled": enabled,
                    })
                else:
                    updated.append(dict(profile))
            if not any(p["name"] == name for p in updated):
                updated.append({
                    "name": name, "headers": headers, "enabled": enabled,
                })

        try:
            self.app.source.save_profiles(updated)
        except Exception as exc:
            self.app.notify(f"gagal simpan profile: {exc}", severity="error")
            self._open_editor(result, original)
            return
        self._profiles = updated
        self._populate()
        self.app.notify(f"profile '{name}' disimpan")

    def action_new_profile(self):
        self._open_editor({"name": "", "headers": {}, "enabled": True}, None)

    def action_edit_profile(self):
        profile = self._selected()
        if profile is None:
            self.app.notify("tidak ada profil terpilih", severity="warning")
            return
        copy = {
            "name": profile["name"],
            "headers": dict(profile.get("headers") or {}),
            "enabled": bool(profile.get("enabled", True)),
        }
        self._open_editor(copy, profile["name"])

    def action_delete_profile(self):
        profile = self._selected()
        if profile is None:
            self.app.notify("tidak ada profil terpilih", severity="warning")
            return

        def apply(confirmed):
            if not confirmed:
                return
            updated = [
                p for p in self._profiles if p["name"] != profile["name"]
            ]
            try:
                self.app.source.save_profiles(updated)
            except Exception as exc:
                self.app.notify(f"gagal hapus profile: {exc}", severity="error")
                return
            self._profiles = updated
            self._populate()
            self.app.notify(f"profile '{profile['name']}' dihapus")

        self.app.push_screen(
            ConfirmModal(
                f"Hapus profile '{profile['name']}'?",
                "Kredensial profil ini dihapus dari profiles.yaml target.",
            ),
            apply,
        )

    def action_close(self):
        self.dismiss(None)


class ProfileEditorModal(ModalScreen):
    """Create or edit one attacker profile as Key/Value header rows."""

    BINDINGS = [
        Binding("escape", "cancel", "Batal", show=False),
        Binding("ctrl+t", "add_row", "Tambah baris", show=False),
        Binding("ctrl+s", "save", "Simpan", show=False),
    ]

    def __init__(self, profile=None, original_name=None):
        super().__init__()
        source = profile or {}
        self._name = str(source.get("name") or "")
        self._headers = dict(source.get("headers") or {})
        self._enabled = bool(source.get("enabled", True))
        self._original_name = original_name
        self._counter = 0

    def compose(self) -> ComposeResult:
        title = (
            f"Edit Attacker Profile: {self._original_name}"
            if self._original_name
            else "Attacker Profile Baru"
        )
        with Vertical(id="profile-editor-dialog"):
            yield Static(title, id="notes-title")
            yield Input(
                value=self._name,
                placeholder="Profile name (mis. attacker_user_b)",
                id="profile-name",
            )
            yield Checkbox(
                "Enabled (dipakai autorize)",
                value=self._enabled,
                id="profile-enabled",
            )
            yield VerticalScroll(id="profile-rows")
            with Horizontal(id="profile-actions"):
                yield Button("+ Tambah baris", id="add-row", variant="primary")
                yield Button("Simpan", id="save", variant="success")
                yield Button("Batal", id="cancel")
            yield Static("", id="profile-error")
            yield Static(
                "Tab: pindah field   ctrl+t: baris baru   "
                "ctrl+s/enter: simpan   esc: batal",
                id="notes-hint",
            )

    def on_mount(self):
        if self._headers:
            for key, value in self._headers.items():
                self._add_row(key, value)
        else:
            self._add_row()
        self._focus_name()

    def _focus_name(self):
        def focus():
            try:
                self.query_one("#profile-name", Input).focus()
            except Exception:
                pass

        self.call_after_refresh(focus)

    def _add_row(self, key="", value="", focus=False):
        self._counter += 1
        row = Horizontal(
            Input(value=key, placeholder="Key (mis. Cookie)", classes="prof-key"),
            Input(value=value, placeholder="Value mentah dari Burp", classes="prof-val"),
            Button("Hapus", classes="prof-del", variant="error"),
            classes="profile-row",
            id=f"profile-row-{self._counter}",
        )
        rows = self.query_one("#profile-rows", VerticalScroll)
        rows.mount(row)
        if focus:
            def focus_key():
                try:
                    row.query_one(".prof-key", Input).focus()
                    rows.scroll_end(animate=False)
                except Exception:
                    pass

            self.call_after_refresh(focus_key)

    def _set_error(self, message):
        try:
            self.query_one("#profile-error", Static).update(message)
        except Exception:
            pass
        if message:
            self.app.notify(message, severity="warning")

    def _collect_headers(self):
        headers = {}
        for row in self.query(".profile-row"):
            try:
                key = row.query_one(".prof-key", Input).value
                value = row.query_one(".prof-val", Input).value
            except Exception:
                continue
            key = key.strip()
            if not key:
                continue
            # Duplicate key overwrites the previous value (last row wins).
            headers[key] = value
        return headers

    def on_input_submitted(self, event: Input.Submitted):
        self.action_save()

    def on_button_pressed(self, event: Button.Pressed):
        button_id = event.button.id or ""
        if button_id == "add-row":
            self.action_add_row()
        elif button_id == "save":
            self.action_save()
        elif button_id == "cancel":
            self.action_cancel()
        elif event.button.has_class("prof-del"):
            try:
                event.button.parent.remove()
            except Exception:
                pass
        event.stop()

    def action_add_row(self):
        self._add_row(focus=True)

    def action_save(self):
        name = ""
        try:
            name = self.query_one("#profile-name", Input).value.strip()
        except Exception:
            pass
        if not name:
            self._set_error("Profile name wajib diisi")
            return
        headers = self._collect_headers()
        if not headers:
            self._set_error("Minimal satu baris header dengan Key terisi")
            return
        enabled = self._enabled
        try:
            enabled = bool(
                self.query_one("#profile-enabled", Checkbox).value
            )
        except Exception:
            pass
        self.dismiss({
            "name": name,
            "headers": headers,
            "enabled": enabled,
            "original_name": self._original_name,
        })

    def action_cancel(self):
        self.dismiss(None)


class _BaseScreen(Screen):
    """Shared chrome: session header, key legend, bordered panel, footer."""

    SCREEN_LABEL = "idwatch"
    LEGEND = ()

    def compose(self) -> ComposeResult:
        yield SessionHeader(id="session")
        yield Static(legend_text(self.LEGEND), id="keys")
        panel = Vertical(id="panel")
        initial = self.panel_title()
        panel.border_title = initial
        self._last_title = initial.markup if isinstance(initial, Text) else str(initial)
        with panel:
            yield from self.compose_body()
        yield FooterBar(id="footer")

    def compose_body(self) -> ComposeResult:  # pragma: no cover - overridden
        return iter(())

    def panel_title(self):
        return title_text("idwatch", "all")

    def footer_message(self):
        return ""

    def on_mount(self):
        self.refresh_from_source()

    def _set_title(self, title):
        markup = title.markup if isinstance(title, Text) else str(title)
        if markup == self._last_title:
            return
        self._last_title = markup
        try:
            self.query_one("#panel", Vertical).border_title = title
        except Exception:
            pass

    def _set_footer(self, message):
        try:
            self.query_one("#footer", FooterBar).update_info(self.SCREEN_LABEL, message)
        except Exception:
            pass

    def refresh_status(self):
        try:
            self.query_one("#session", SessionHeader).refresh_from_source(_source(self))
        except Exception:
            pass

    def refresh_from_source(self):
        # Help screen inherits this; data screens override it.
        self.refresh_status()
        self._set_title(self.panel_title())
        self._set_footer(self.footer_message())


class EndpointsScreen(_BaseScreen):
    SCREEN_LABEL = "Endpoints"
    LEGEND = [
        ("1-5/?", "screens"), ("/", "filter"), ("x", "status"),
        ("enter", "detail"), ("ctrl+d", "clear"), ("n", "notes"),
        ("u", "TODO"), ("m", "method"), ("t", "tag"), ("c", "url"),
        ("C", "body"), ("q", "quit"),
    ]
    BINDINGS = [
        Binding("slash", "open_filter", "Filter", show=False),
        Binding("t", "cycle_tag", "Tag filter", show=False),
        Binding("m", "cycle_method", "Method filter", show=False),
        Binding("u", "toggle_todo", "Only TODO", show=False),
        Binding("x", "cycle_status", "Change status", show=False),
        Binding("ctrl+d", "clear_history", "Clear history", show=False),
        Binding("n", "edit_notes", "Edit notes", show=False),
        Binding("c", "copy_url", "Copy URL", show=False),
        Binding("C", "copy_body", "Copy body", show=False),
        Binding("shift+c", "copy_body", "Copy body", show=False),
        Binding("escape", "close_filter", "Close filter", show=False),
        Binding("A", "run_autorize", "Autorize", show=False),
        Binding("shift+a", "run_autorize", "Autorize", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.tag_mode = "all"
        self.method_mode = "all"
        self.status_mode = "all"
        self.filter_text = ""
        self.prefix_filter = ""
        self._sig = None
        self._footer_base = ""

    def compose_body(self):
        yield BolaTable(id="table")
        yield DetailPanel(id="detail")
        yield Input(placeholder="filter path/method/seed/key/notes...", id="filter")

    def panel_title(self):
        return title_text("Endpoints", "all", 0)

    def _filter_label(self):
        parts = []
        if self.prefix_filter:
            parts.append(f"prefix:{self.prefix_filter}")
        if self.filter_text:
            parts.append(self.filter_text)
        if self.method_mode != "all":
            parts.append(self.method_mode)
        if self.status_mode != "all":
            parts.append(self.status_mode)
        if self.tag_mode != "all":
            parts.append(f"tag:{self.tag_mode}")
        return _fit(" ".join(parts) if parts else "all", 48)

    def on_mount(self):
        self.prefix_filter = getattr(self.app, "endpoint_prefix", "") or ""
        self.refresh_from_source(force=True)
        self.query_one("#table", BolaTable).focus()

    def set_prefix_filter(self, prefix):
        self.prefix_filter = prefix or ""
        self.refresh_from_source(force=True)

    def refresh_from_source(self, force=False):
        self.refresh_status()
        source = _source(self)
        source.sync_groups()
        sig = (source.snapshot(), self.tag_mode,
               self.method_mode, self.status_mode, self.filter_text,
               self.prefix_filter)
        if not force and sig == self._sig:
            return
        self._sig = sig
        all_groups = source.groups()
        groups = actions.filter_groups(
            all_groups, self.filter_text, self.tag_mode,
            self.method_mode, self.status_mode,
        )
        if self.prefix_filter:
            groups = [
                g for g in groups
                if actions.template_matches_prefix(g.template, self.prefix_filter)
            ]
        groups = actions.order_groups(groups)
        self.query_one("#table", BolaTable).populate(groups, show_status_headers=True)
        self._show_selected()
        self._set_title(title_text("Endpoints", self._filter_label(), len(groups)))
        if len(groups) == len(all_groups):
            message = f"Viewing {len(groups)} groups"
        else:
            message = f"Viewing {len(groups)}/{len(all_groups)} groups"
        self._footer_base = message
        self._update_footer()

    def _update_footer(self):
        base = getattr(self, "_footer_base", "")
        try:
            count = len(self.query_one("#table", BolaTable).get_selected_groups())
        except Exception:
            count = 0
        if count:
            self._set_footer(f"{base}  \u2022  Selected: {count}")
        else:
            self._set_footer(base)

    def _on_selection_changed(self):
        self._update_footer()

    def _show_selected(self):
        group = self.query_one("#table", BolaTable).selected_group()
        self.query_one("#detail", DetailPanel).show_group(group)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
        self._show_selected()

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        self.action_toggle_detail()

    def action_toggle_detail(self):
        detail = self.query_one("#detail", DetailPanel)
        detail.toggle_class("hidden")

    def action_clear_history(self):
        _confirm_clear_history(self)

    def action_run_autorize(self):
        self.app.run_autorize_background()

    def action_open_filter(self):
        box = self.query_one("#filter", Input)
        box.add_class("visible")
        box.focus()

    def action_close_filter(self):
        box = self.query_one("#filter", Input)
        if box.has_class("visible"):
            box.remove_class("visible")
            self.query_one("#table", BolaTable).focus()
            return
        if self.prefix_filter:
            self.prefix_filter = ""
            try:
                self.app.endpoint_prefix = ""
            except Exception:
                pass
            self.refresh_from_source(force=True)
            return
        self.query_one("#table", BolaTable).focus()

    def on_input_submitted(self, event: Input.Submitted):
        self.filter_text = event.value.strip()
        self.action_close_filter()
        self.refresh_from_source(force=True)

    def action_cycle_tag(self):
        self.tag_mode = actions.next_value(actions.TAG_MODES, self.tag_mode)
        self.notify(f"tag: {self.tag_mode}")
        self.refresh_from_source(force=True)

    def action_cycle_method(self):
        self.method_mode = actions.next_value(actions.METHOD_MODES, self.method_mode)
        self.notify(f"method: {self.method_mode}")
        self.refresh_from_source(force=True)

    def action_toggle_todo(self):
        self.status_mode = "all" if self.status_mode == "TODO" else "TODO"
        self.notify(f"status filter: {self.status_mode}")
        self.refresh_from_source(force=True)

    def action_cycle_status(self):
        table = self.query_one("#table", BolaTable)
        selected = table.get_selected_groups()
        if selected:
            def apply_bulk(status):
                if status is None:
                    return
                source = _source(self)
                for group in selected:
                    source.set_status(group, status)
                self.notify(
                    f"status: {status} ({len(selected)} endpoint)"
                )
                table.clear_selection(render=False)
                self.refresh_from_source(force=True)
                self._show_selected()

            self.app.push_screen(StatusSelectModal("TODO"), apply_bulk)
            return

        group = table.selected_group()
        if group is None:
            return
        current = getattr(group, "status", "TODO") or "TODO"

        def apply(status):
            if status is None:
                return
            _source(self).set_status(group, status)
            self.notify(f"status: {status}")
            self.refresh_from_source(force=True)
            table = self.query_one("#table", BolaTable)
            table.move_to_status(status)
            self._show_selected()

        self.app.push_screen(StatusSelectModal(current), apply)

    def action_edit_notes(self):
        table = self.query_one("#table", BolaTable)
        group = table.selected_group()
        if group is None:
            return
        title = f"Notes \u2014 {group.method} {group.template}"

        def apply(value):
            if value is None:
                return
            _source(self).set_notes(group, str(value).strip())
            self.notify("notes saved")
            self.refresh_from_source(force=True)

        self.app.push_screen(NotesModal(group.notes or "", title), apply)

    def action_copy_url(self):
        group = self.query_one("#table", BolaTable).selected_group()
        if group and group.example_url:
            self.app.copy_to_clipboard(group.example_url)
            self.notify("example_url copied")

    def action_copy_body(self):
        group = self.query_one("#table", BolaTable).selected_group()
        if group and group.example_body:
            self.app.copy_to_clipboard(group.example_body)
            self.notify("example_body copied")


class CoverageScreen(_BaseScreen):
    SCREEN_LABEL = "Coverage"
    LEGEND = [
        ("1-5/?", "screens"), ("\u2191\u2193", "seed"),
        ("enter", "expand"), ("c", "copy"), ("q", "quit"),
    ]
    BINDINGS = [
        Binding("c", "copy_seed", "Copy seed endpoints", show=False),
    ]

    def __init__(self):
        super().__init__()
        self._sig = None

    def compose_body(self):
        yield SeedPanel(id="coverage")

    def panel_title(self):
        return title_text("Coverage", "all", 0)

    def on_mount(self):
        self.refresh_from_source(force=True)
        self.query_one("#coverage", SeedPanel).focus()

    def refresh_from_source(self, force=False):
        self.refresh_status()
        source = _source(self)
        source.sync_groups()
        sig = source.snapshot()
        if not force and sig == self._sig:
            return
        self._sig = sig
        coverage = source.coverage()
        self.query_one("#coverage", SeedPanel).populate(coverage)
        endpoints = sum(len(items) for items in coverage.values())
        self._set_title(title_text("Coverage", "all", len(coverage)))
        seed_word = "seed" if len(coverage) == 1 else "seeds"
        endpoint_word = "endpoint" if endpoints == 1 else "endpoints"
        self._set_footer(
            f"Viewing {len(coverage)} {seed_word} \u00b7 "
            f"{endpoints} {endpoint_word}"
        )

    def action_copy_seed(self):
        seed = self.query_one("#coverage", SeedPanel).selected_seed()
        if seed is None:
            return
        items = _source(self).coverage().get(seed, [])
        self.app.copy_to_clipboard(actions.format_coverage(seed, items))
        self.notify(f"copied {len(items)} endpoint(s) for seed {seed}")


class SitemapScreen(_BaseScreen):
    SCREEN_LABEL = "Sitemap"
    LEGEND = [
        ("1-5/?", "screens"), ("\u2191\u2193", "move"),
        ("enter", "toggle"), ("g", "goto endpoints"), ("q", "quit"),
    ]
    BINDINGS = [
        Binding("g", "goto_prefix", "Goto endpoints prefix", show=False),
    ]

    def __init__(self):
        super().__init__()
        self._sig = None
        self._roots = []

    def compose_body(self):
        yield SitemapPanel(id="sitemap")

    def panel_title(self):
        return title_text("Sitemap", "all", 0)

    def on_mount(self):
        self.refresh_from_source(force=True)
        self.query_one("#sitemap", SitemapPanel).focus()

    def refresh_from_source(self, force=False):
        self.refresh_status()
        source = _source(self)
        source.sync_groups()
        sig = source.snapshot()
        if not force and sig == self._sig:
            return
        self._sig = sig
        groups = source.groups()
        roots = build_tree(groups)
        self._roots = roots
        self.query_one("#sitemap", SitemapPanel).populate(roots)
        counts = total_counts(roots)
        nodes = total_nodes(roots)
        endpoints = counts.get("endpoints", 0)
        info = f"nodes={nodes} endpoints={endpoints}"
        self._set_title(title_text("Sitemap", info, nodes))
        self._set_footer(
            f"nodes={nodes} endpoints={endpoints} \u00b7 "
            f"todo={counts.get('todo', 0)} tested={counts.get('tested', 0)} "
            f"vuln={counts.get('vuln', 0)} safe={counts.get('safe', 0)} "
            f"skip={counts.get('skip', 0)}"
        )

    def action_goto_prefix(self):
        panel = self.query_one("#sitemap", SitemapPanel)
        node = panel.selected_sitemap_node()
        if node is None:
            self.notify("pilih node terlebih dahulu", severity="warning")
            return
        prefix = getattr(node, "path_prefix", "") or ""
        self.app.action_goto_endpoints_prefix(prefix)


def _pretty_body_text(value):
    if value is None:
        return ""
    text = str(value)
    if not text.strip():
        return ""
    try:
        return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except (ValueError, TypeError, RecursionError):
        return text


def _is_json_body(value):
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        json.loads(value)
        return True
    except (ValueError, TypeError, RecursionError):
        return False


def _headers_block(headers):
    if not isinstance(headers, dict) or not headers:
        return "(none)"
    return "\n".join(f"{name}: {value}" for name, value in headers.items())


_JSON_TOKEN_RE = re.compile(
    r'(?P<string>"(?:\\.|[^"\\])*")'
    r'|(?P<number>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)'
    r'|(?P<literal>\b(?:true|false|null)\b)'
)


def _json_highlight_text(pretty):
    """Build selectable Text with lightweight JSON token colors."""
    out = Text()
    position = 0
    for match in _JSON_TOKEN_RE.finditer(pretty):
        if match.start() > position:
            out.append(pretty[position:match.start()], style=TEXT)
        token = match.group(0)
        if match.group("string") is not None:
            is_key = pretty[match.end():].lstrip().startswith(":")
            out.append(token, style=ACCENT if is_key else "#9ece6a")
        elif match.group("number") is not None:
            out.append(token, style="#ff9e64")
        else:
            out.append(token, style="#bb9af7")
        position = match.end()
    if position < len(pretty):
        out.append(pretty[position:], style=TEXT)
    return out


def _body_text(value, label="body"):
    """Selectable body block (Text keeps Textual mouse selection working)."""
    pretty = _pretty_body_text(value)
    if not pretty:
        return Text(f"{label}: (empty)", style=DIMMED)
    out = Text()
    out.append(f"{label}:\n", style=DIMMED)
    if _is_json_body(value):
        out.append_text(_json_highlight_text(pretty))
    else:
        out.append(pretty, style=TEXT)
    return out


def _join_text_lines(parts):
    """Join Text blocks into one selectable Text (newline-separated)."""
    out = Text()
    for index, part in enumerate(parts):
        if index:
            out.append("\n")
        if isinstance(part, Text):
            out.append_text(part)
        else:
            out.append(str(part))
    return out


def _compare_label(item):
    comparison = item.get("body_comparison") or {}
    if not isinstance(comparison, dict) or not comparison:
        return "-"
    if not comparison.get("attacker_available", True):
        return "ERROR"
    if comparison.get("format") == "unavailable":
        return "unavailable"
    if comparison.get("equal"):
        return "same"
    if comparison.get("attacker_empty"):
        return "attacker-empty"
    if comparison.get("baseline_empty"):
        return "baseline-empty"
    if comparison.get("format") == "json":
        return "json-diff"
    return "text-diff"


class CompareScreen(_BaseScreen):
    """Side-by-side baseline vs attacker request/response comparison (key 5)."""

    SCREEN_LABEL = "Compare"
    LEGEND = [
        ("1-5/?", "screens"), ("enter", "check"), ("j/k", "finding"),
        ("/", "filter"), ("c", "json"), ("q", "quit"),
    ]
    BINDINGS = [
        Binding("slash", "open_filter", "Filter", show=False),
        Binding("f", "open_filter", "Filter", show=False),
        Binding("escape", "close_filter", "Close filter", show=False),
        Binding("j", "cursor_down", "Next finding", show=False),
        Binding("k", "cursor_up", "Previous finding", show=False),
        Binding("c", "copy_finding", "Copy finding JSON", show=False),
        Binding("up", "scroll_up", "Scroll up", show=False),
        Binding("down", "scroll_down", "Scroll down", show=False),
        Binding("left", "focus_left", "Focus left pane", show=False),
        Binding("right", "focus_right", "Focus right pane", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.filter_text = ""
        self._sig = None
        self._findings = []
        self._all_findings = []
        self._row_items = []

    def compose_body(self):
        yield DataTable(id="compare-table")
        with Horizontal(id="compare-panes"):
            with VerticalScroll(classes="compare-pane", id="compare-baseline-pane"):
                yield Static("", id="compare-baseline")
            with VerticalScroll(classes="compare-pane", id="compare-attacker-pane"):
                yield Static("", id="compare-attacker")
        yield Static("", id="compare-diff")
        yield Input(placeholder="filter findings (method/template/profile/body)...", id="filter")

    def panel_title(self):
        return title_text("Compare", "all", 0)

    def on_mount(self):
        table = self.query_one("#compare-table", DataTable)
        table.cursor_type = "row"
        table.add_columns(
            "#", "Method", "Template", "Profile", "Base", "Atk", "Check", "Body",
        )
        # Set border titles for panes
        self.query_one("#compare-baseline-pane", VerticalScroll).border_title = "BASELINE (victim)"
        self.query_one("#compare-attacker-pane", VerticalScroll).border_title = "ATTACKER (replay)"
        self.query_one("#compare-diff", Static).border_title = "BODY COMPARISON"
        self.refresh_from_source(force=True)
        table.focus()

    def action_scroll_up(self):
        """Scroll the focused pane up."""
        focused = self.focused
        if focused and focused.id in ("compare-baseline-pane", "compare-attacker-pane", "compare-diff"):
            focused.scroll_up()

    def action_scroll_down(self):
        """Scroll the focused pane down."""
        focused = self.focused
        if focused and focused.id in ("compare-baseline-pane", "compare-attacker-pane", "compare-diff"):
            focused.scroll_down()

    def action_focus_left(self):
        """Focus the baseline pane."""
        self.query_one("#compare-baseline-pane", VerticalScroll).focus()

    def action_focus_right(self):
        """Focus the attacker pane."""
        self.query_one("#compare-attacker-pane", VerticalScroll).focus()

    @staticmethod
    def _file_signature(path):
        try:
            stat = os.stat(path)
            return (path, stat.st_mtime_ns, stat.st_size)
        except Exception:
            return (path, 0, 0)

    def _source_signature(self):
        source = _source(self)
        return (
            self._file_signature(source.get_findings_json_path()),
            self._file_signature(source.get_findings_status_path()),
        )

    def _matching(self, findings):
        if not self.filter_text:
            return list(findings)
        needle = self.filter_text.lower()
        out = []
        for item in findings:
            comparison = item.get("body_comparison") or {}
            label = _compare_label(item)
            aliases = [label]
            if isinstance(comparison, dict):
                if comparison.get("equal"):
                    aliases.append("equal same")
                elif comparison.get("attacker_empty"):
                    aliases.append("different diff attacker-empty")
                elif comparison.get("baseline_empty"):
                    aliases.append("different diff baseline-empty")
                elif comparison.get("format") == "json":
                    aliases.append("different diff json-diff")
                elif comparison:
                    aliases.append("different diff text-diff")
            haystack = " ".join([
                str(item.get("method", "")),
                str(item.get("template", "")),
                str(item.get("profile", "")),
                str(item.get("url", "")),
                label,
                " ".join(aliases),
                str(item.get("baseline_resp_body") or "")[:2000],
                str(item.get("attacker_resp_body") or "")[:2000],
            ]).lower()
            if needle in haystack:
                out.append(item)
        return out

    @staticmethod
    def _finding_key(item):
        return (
            item.get("method", ""), item.get("template", ""),
            item.get("profile", ""), item.get("url", ""),
        )

    def _row_finding(self, row):
        if row is None or row < 0 or row >= len(self._row_items):
            return None
        return self._row_items[row]

    def _selected_key(self):
        table = self.query_one("#compare-table", DataTable)
        item = self._row_finding(table.cursor_row)
        return self._finding_key(item) if item is not None else None

    @staticmethod
    def _add_divider_row(table, label):
        table.add_row(
            Text("", style=DIMMED),
            Text("\u2500\u2500", style=DIMMED),
            Text(f"\u2500\u2500 {label} \u2500\u2500", style=f"bold {ACCENT}"),
            Text("\u2500" * 10, style=DIMMED),
            Text("\u2500" * 4, style=DIMMED),
            Text("\u2500" * 4, style=DIMMED),
            Text("\u2500\u2500", style=DIMMED),
            Text("\u2500" * 10, style=DIMMED),
            height=1,
        )

    @staticmethod
    def _restore_table_scroll(table, scroll_x, scroll_y):
        table.scroll_to(
            x=scroll_x, y=scroll_y, animate=False, immediate=True,
        )

    def refresh_from_source(self, force=False, preserve_scroll=False):
        self.refresh_status()
        sig = (self._source_signature(), self.filter_text)
        if not force and sig == self._sig:
            return
        self._sig = sig
        try:
            all_findings = _source(self).load_findings()
        except Exception:
            all_findings = []
        self._all_findings = all_findings
        self._findings = self._matching(all_findings)
        # Sort: unchecked (checked=False) first, then checked (checked=True)
        self._findings.sort(key=lambda x: (bool(x.get("checked")), x.get("method", ""), x.get("template", "")))
        table = self.query_one("#compare-table", DataTable)
        saved_scroll_x = table.scroll_x
        saved_scroll_y = table.scroll_y
        previous = self._selected_key()
        table.clear()
        self._row_items = []
        restore_row = None
        row_number = 0
        has_unchecked = any(not bool(x.get("checked")) for x in self._findings)
        divider_added = False
        for item in self._findings:
            checked = bool(item.get("checked"))
            if checked and not divider_added:
                if has_unchecked:
                    self._add_divider_row(table, "SUDAH DI-CHECK")
                    self._row_items.append(None)
                divider_added = True
            row_number += 1
            key = self._finding_key(item)
            if key == previous:
                restore_row = len(self._row_items)
            table.add_row(
                str(row_number),
                Text(str(item.get("method", "") or ""), style=f"bold {ACCENT}"),
                Text(_fit(str(item.get("template", "") or ""), 52), style=TEXT),
                Text(_fit(str(item.get("profile", "") or ""), 18), style=SEED_MATCH),
                Text(str(item.get("baseline_http_status", "") if item.get("baseline_http_status") is not None else ""), style=TEXT),
                Text(str(item.get("attacker_http_status", "") if item.get("attacker_http_status") is not None else ""), style=TEXT),
                Text(
                    "\u2713" if checked else "\u2610",
                    style="#9ece6a" if checked else DIMMED,
                ),
                Text(_compare_label(item), style=TEXT),
                height=1,
            )
            self._row_items.append(item)
        if self._row_items:
            if restore_row is not None:
                row = restore_row
            else:
                row = next(
                    (i for i, item in enumerate(self._row_items)
                     if item is not None),
                    0,
                )
            table.move_cursor(
                row=row, animate=False, scroll=not preserve_scroll,
            )
            if preserve_scroll:
                table.call_after_refresh(
                    self._restore_table_scroll,
                    table, saved_scroll_x, saved_scroll_y,
                )
        self._show_selected()
        info = _fit(self.filter_text, 24) if self.filter_text else "all"
        self._set_title(title_text("Compare", info, len(self._findings)))
        self._set_footer(
            f"Viewing {len(self._findings)}/{len(all_findings)} findings "
            f"\u00b7 key 5"
        )

    def _selected_finding(self):
        table = self.query_one("#compare-table", DataTable)
        return self._row_finding(table.cursor_row)

    def _move_selection(self, delta):
        if not self._row_items:
            return
        table = self.query_one("#compare-table", DataTable)
        current = table.cursor_row if table.cursor_row is not None else 0
        current = max(0, min(len(self._row_items) - 1, current))
        if delta == 0:
            return
        step = 1 if delta > 0 else -1
        remaining = abs(delta)
        row = current
        while remaining > 0:
            candidate = row + step
            if candidate < 0 or candidate >= len(self._row_items):
                break
            row = candidate
            if self._row_items[row] is not None:
                remaining -= 1
        if self._row_items[row] is None:
            return
        table.move_cursor(row=row, animate=False)
        self._show_selected()

    def action_cursor_down(self):
        self._move_selection(1)

    def action_cursor_up(self):
        self._move_selection(-1)

    def _pane_parts(self, item, side):
        if side == "baseline":
            title = "BASELINE (victim capture)"
            status = item.get("baseline_http_status")
            headers = item.get("baseline_request_headers")
            req_body = item.get("baseline_request_body")
            resp_body = item.get("baseline_resp_body")
            ctype = item.get("baseline_resp_content_type")
            truncated = False
        else:
            title = "ATTACKER (replay)"
            status = item.get("attacker_http_status")
            headers = item.get("attacker_request_headers")
            req_body = item.get("attacker_request_body")
            resp_body = item.get("attacker_resp_body")
            ctype = item.get("attacker_resp_content_type")
            truncated = bool(item.get("attacker_resp_truncated"))
        parts = [
            Text(title, style=f"bold {ACCENT}"),
            Text(f"HTTP: {'' if status is None else status}  URL: {item.get('url', '')}", style=TEXT),
        ]
        if side == "attacker":
            names = item.get("replaced_header_names") or []
            parts.append(Text(
                "replaced headers: " + (", ".join(str(x) for x in names) if names else "-"),
                style=SEED_MATCH,
            ))
        parts.append(Text("Request headers:", style=DIMMED))
        parts.append(Text(_headers_block(headers), style=TEXT))
        parts.append(_body_text(req_body, "Request body"))
        parts.append(Text(
            f"Response body (Content-Type: {ctype or '-'}"
            + ("; truncated" if truncated else "") + "):",
            style=DIMMED,
        ))
        if resp_body is None:
            parts.append(Text("(capture tidak tersedia)", style=DIMMED))
        else:
            parts.append(_body_text(resp_body, "body"))
        error = item.get("error") or ""
        if error:
            parts.append(Text(f"ERROR: {error}", style="bold #f7768e"))
        return _join_text_lines(parts)

    def _diff_text(self, item):
        comparison = item.get("body_comparison") or {}
        if not isinstance(comparison, dict) or not comparison:
            return Text("Body comparison tidak tersedia.", style=DIMMED)
        label = _compare_label(item)
        label_style = "#9ece6a" if comparison.get("equal") else "#e0af68"
        if not comparison.get("attacker_available", True):
            label_style = "#f7768e"
        parts = [
            Text(f"BODY COMPARISON: {label}", style=f"bold {label_style}"),
            Text(
                f"format={comparison.get('format', '')}  "
                f"equal={comparison.get('equal', '')}  "
                f"baseline_len={comparison.get('baseline_len', '')}  "
                f"attacker_len={comparison.get('attacker_len', '')}",
                style=TEXT,
            ),
            Text(
                f"baseline_empty={comparison.get('baseline_empty', '')}  "
                f"attacker_empty={comparison.get('attacker_empty', '')}"
                + ("  diff_truncated=True" if comparison.get("diff_truncated") else ""),
                style=TEXT,
            ),
        ]
        diff = comparison.get("diff") or []
        if diff:
            parts.append(Text("JSON diff (added=hijau, removed=merah, changed=kuning):", style=DIMMED))
            colors = {"added": "#9ece6a", "removed": "#f7768e", "changed": "#e0af68"}
            for entry in diff:
                if not isinstance(entry, dict):
                    parts.append(Text(str(entry), style=TEXT))
                    continue
                kind = str(entry.get("kind", ""))
                color = colors.get(kind, TEXT)
                parts.append(Text(json.dumps(entry, ensure_ascii=False), style=color))
        return _join_text_lines(parts)

    def _show_selected(self):
        table = self.query_one("#compare-table", DataTable)
        row = table.cursor_row
        if (row is not None and 0 <= row < len(self._row_items)
                and self._row_items[row] is None):
            return
        item = self._selected_finding()
        left = self.query_one("#compare-baseline", Static)
        right = self.query_one("#compare-attacker", Static)
        diff = self.query_one("#compare-diff", Static)
        if item is None:
            hint = (
                "Belum ada findings. Isi profiles lalu tekan Shift+A di Endpoints "
                "untuk menjalankan autorize."
            )
            left.update(Text(hint, style=DIMMED))
            right.update(Text("", style=TEXT))
            diff.update(Text("", style=TEXT))
            return
        left.update(self._pane_parts(item, "baseline"))
        right.update(self._pane_parts(item, "attacker"))
        diff.update(self._diff_text(item))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
        self._show_selected()

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        if event.data_table.id != "compare-table":
            return
        self.action_toggle_checked()

    def action_toggle_checked(self):
        item = self._selected_finding()
        if item is None:
            return
        new_value = not bool(item.get("checked"))
        try:
            _source(self).set_finding_checked(item, new_value)
        except Exception as exc:
            self.notify(f"gagal simpan check: {exc}", severity="error")
            return
        self.refresh_from_source(force=True, preserve_scroll=True)
        if new_value:
            self.notify("\u2713 ditandai sudah diuji ulang")
        else:
            self.notify("tanda centang dihapus")

    def action_open_filter(self):
        box = self.query_one("#filter", Input)
        box.add_class("visible")
        box.focus()

    def action_close_filter(self):
        box = self.query_one("#filter", Input)
        if box.has_class("visible"):
            box.remove_class("visible")
            self.query_one("#compare-table", DataTable).focus()
            return
        if self.filter_text:
            self.filter_text = ""
            self.refresh_from_source(force=True)
            return
        self.query_one("#compare-table", DataTable).focus()

    def on_input_submitted(self, event: Input.Submitted):
        self.filter_text = event.value.strip()
        self.action_close_filter()
        self.refresh_from_source(force=True)

    def action_copy_finding(self):
        item = self._selected_finding()
        if item is None:
            return
        self.app.copy_to_clipboard(json.dumps(item, indent=2, ensure_ascii=False))
        self.notify("finding JSON copied")


class EventsScreen(_BaseScreen):
    SCREEN_LABEL = "Events"
    LEGEND = [
        ("1-5/?", "screens"), ("f", "follow"), ("/", "filter"),
        ("enter", "detail"), ("\u2190/\u2192", "req/resp"),
        ("ctrl+d", "clear"), ("c", "copy"), ("q", "quit"),
    ]
    BINDINGS = [
        Binding("f", "toggle_follow", "Follow", show=False),
        Binding("slash", "open_filter", "Filter", show=False),
        Binding("enter", "toggle_detail", "Detail", show=False),
        Binding("left", "focus_request", "Request pane", show=False),
        Binding("right", "focus_response", "Response pane", show=False),
        Binding("ctrl+d", "clear_history", "Clear history", show=False),
        Binding("c", "copy_event", "Copy event", show=False),
        Binding("escape", "close_filter", "Close filter", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.follow = True
        self.filter_text = ""
        self._filtered = []

    def compose_body(self):
        yield EventLog(id="events")
        with Vertical(id="event-detail-wrap", classes="hidden"):
            yield Static("", id="event-detail")
            with Horizontal(id="event-bodies"):
                with VerticalScroll(classes="event-pane", id="event-req-pane"):
                    yield Static("", id="event-req-body")
                with VerticalScroll(classes="event-pane", id="event-resp-pane"):
                    yield Static("", id="event-resp-body")
        yield Input(placeholder="filter events...", id="filter")

    def panel_title(self):
        return title_text("Events", "all \u00b7 follow", 0)

    def on_mount(self):
        detail = self.query_one("#event-detail", Static)
        detail.border_title = Text("Kenapa?", style=f"bold {ACCENT}")
        self.query_one("#event-req-pane", VerticalScroll).border_title = (
            Text("REQUEST (live)", style=f"bold {ACCENT}")
        )
        self.query_one("#event-resp-pane", VerticalScroll).border_title = (
            Text("RESPONSE (live)", style=f"bold {ACCENT}")
        )
        self.refresh_from_source(force=True)
        log = self.query_one("#events", EventLog)
        if self.follow:
            log.snap_to_bottom()
        log.focus()

    def _update_chrome(self, events):
        flt = _fit(self.filter_text, 24) if self.filter_text else "all"
        state = "follow" if self.follow else "paused"
        info = _fit(f"{flt} \u00b7 {state}", 32)
        self._set_title(title_text("Events", info, len(events)))
        event_word = "event" if len(events) == 1 else "events"
        self._set_footer(
            f"Viewing {len(events)} {event_word} \u00b7 "
            f"{'follow on' if self.follow else 'paused'}"
        )

    def _matching(self, events):
        if not self.filter_text:
            return list(events)
        needle = self.filter_text.lower()
        out = []
        for event in events:
            haystack = " ".join(str(event.get(k, "")) for k in
                                ("timestamp", "method", "template", "seed",
                                 "http_status", "reason"))
            if needle in haystack.lower():
                out.append(event)
        return out

    def refresh_from_source(self, force=False):
        self.refresh_status()
        events = self._matching(_source(self).events())
        log = self.query_one("#events", EventLog)
        if force or len(events) < len(self._filtered):
            log.rebuild(events)
        else:
            log.append_new(events, follow=self.follow)
        self._filtered = events
        self._update_chrome(events)
        self._refresh_detail()

    def _selected_event(self):
        log = self.query_one("#events", EventLog)
        row = log.cursor_row
        if 0 <= row < len(self._filtered):
            return self._filtered[row]
        return None

    def _detail_text(self, event):
        if event is None:
            return Text("Belum ada event dipilih.", style=DIMMED)
        text = Text()

        def add(line, style=DIMMED):
            if text:
                text.append("\n")
            text.append(line, style=style)

        if event.get("matched"):
            add(
                f"match \u00b7 seed={event.get('seed') or '-'} \u00b7 "
                f"http_status={event.get('http_status') or '-'} \u00b7 "
                f"tags={event.get('tags') or '-'}",
                style=TEXT,
            )
            return text

        source = _source(self)
        reason = event.get("reason") or "skip"
        if reason == "out-of-scope":
            scopes = source.scope_values() if hasattr(source, "scope_values") else []
            add(
                "out-of-scope \u2014 URL tidak masuk scope aktif.",
                style=f"bold {ACCENT}",
            )
            add("scope aktif: " + (", ".join(scopes) if scopes else "(kosong)"))
        elif reason == "small-response":
            resp_len = event.get("resp_len")
            if not isinstance(resp_len, int):
                try:
                    resp_len = int(str(resp_len))
                except (TypeError, ValueError):
                    resp_len = None
            getter = getattr(source, "get_maxlen", None)
            limit = 700
            if callable(getter):
                try:
                    limit = getter()["min_get_resp_len"]
                except (KeyError, TypeError, AttributeError):
                    pass
            add(
                "small-response \u2014 GET dengan response body terlalu kecil.",
                style=f"bold {ACCENT}",
            )
            if resp_len is not None:
                add(f"panjang response: {resp_len} byte (batas minimum {limit} byte).")
            else:
                add(f"panjang response tidak tercatat (batas minimum {limit} byte).")
        elif reason == "no-seed":
            seeds = source.seeds() if hasattr(source, "seeds") else {}
            seed_list = ", ".join(sorted(seeds)) if seeds else "(kosong)"
            add(
                "no-seed \u2014 tidak ada seed yang cocok di path, query, atau body.",
                style=f"bold {ACCENT}",
            )
            add(
                f"nilai dalam event (belum cocok): "
                f"{event.get('url') or event.get('template') or '-'}",
                style=TEXT,
            )
            add(f"seed terkonfigurasi: {seed_list}", style=SEED_MATCH)
        elif reason == "filtered":
            add(
                "filtered \u2014 path ditolak filter --include/--exclude.",
                style=f"bold {ACCENT}",
            )
        elif reason == "source":
            add(
                "source \u2014 bukan dari proxy; di-drop karena --proxy-only.",
                style=f"bold {ACCENT}",
            )
        elif reason == "error":
            add("error \u2014 payload event gagal diproses.", style=f"bold {ACCENT}")
        else:
            add(f"{reason} \u2014 event terlewati.", style=f"bold {ACCENT}")
        return text

    @staticmethod
    def _raw_body_text(value, empty_label="(kosong)"):
        """Raw unmodified body (no pretty-print, no truncation)."""
        if value is None:
            return Text(empty_label, style=DIMMED)
        text = str(value)
        if not text:
            return Text(empty_label, style=DIMMED)
        return Text(text, style=TEXT)

    def _request_text(self, event):
        if event is None:
            return Text("Belum ada event dipilih.", style=DIMMED)
        raw = event.get("req_text")
        if raw is None:
            return self._raw_body_text("", "(request tidak tersedia)")
        return self._raw_body_text(raw, "(request kosong)")

    def _response_text(self, event):
        if event is None:
            return Text("Belum ada event dipilih.", style=DIMMED)
        raw = event.get("resp_text")
        if raw is None:
            return self._raw_body_text("", "(response tidak tersedia)")
        return self._raw_body_text(raw, "(response kosong)")

    def _refresh_detail(self):
        wrap = self.query_one("#event-detail-wrap", Vertical)
        if wrap.has_class("hidden"):
            return
        event = self._selected_event()
        self.query_one("#event-detail", Static).update(self._detail_text(event))
        self.query_one("#event-req-body", Static).update(self._request_text(event))
        self.query_one("#event-resp-body", Static).update(self._response_text(event))

    def action_toggle_detail(self):
        wrap = self.query_one("#event-detail-wrap", Vertical)
        wrap.toggle_class("hidden")
        if not wrap.has_class("hidden"):
            self._refresh_detail()
        else:
            focused = self.focused
            if focused is not None and focused.id in (
                "event-req-pane", "event-resp-pane", "event-req-body",
                "event-resp-body",
            ):
                self.query_one("#events", EventLog).focus()

    def action_focus_request(self):
        wrap = self.query_one("#event-detail-wrap", Vertical)
        if wrap.has_class("hidden"):
            return
        self.query_one("#event-req-pane", VerticalScroll).focus()

    def action_focus_response(self):
        wrap = self.query_one("#event-detail-wrap", Vertical)
        if wrap.has_class("hidden"):
            return
        self.query_one("#event-resp-pane", VerticalScroll).focus()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
        if event.data_table.id != "events":
            return
        # Follow is position-based in EventLog; a highlight never pauses it.
        self._refresh_detail()

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        if event.data_table.id != "events":
            return
        self.action_toggle_detail()

    def action_toggle_follow(self):
        self.follow = not self.follow
        self.notify(f"follow: {'on' if self.follow else 'paused'}")
        self._update_chrome(self._filtered)
        if self.follow:
            self.query_one("#events", EventLog).snap_to_bottom()

    def action_open_filter(self):
        box = self.query_one("#filter", Input)
        box.add_class("visible")
        box.focus()

    def action_close_filter(self):
        box = self.query_one("#filter", Input)
        box.remove_class("visible")
        self.query_one("#events", EventLog).focus()

    def on_input_submitted(self, event: Input.Submitted):
        self.filter_text = event.value.strip()
        self.action_close_filter()
        self.refresh_from_source(force=True)

    def action_clear_history(self):
        _confirm_clear_history(self)

    def action_copy_event(self):
        log = self.query_one("#events", EventLog)
        if not self._filtered:
            return
        row = log.cursor_row
        if 0 <= row < len(self._filtered):
            self.app.copy_to_clipboard(actions.format_event(self._filtered[row]))
            self.notify("event copied")


HELP_TEXT = """\
[bold #7aa2f7]idwatch TUI \u2014 keybindings[/]

[bold]Global[/]
  1  Endpoints screen        2  Coverage screen
  3  Events screen           4  Sitemap screen
  5  Compare screen (side-by-side baseline vs attacker bodies)
  ?  This help              q  Quit (writes report)
  ctrl+c  Copy teks terpilih (jika ada); tanpa seleksi = force quit
  r  Refresh data
  i  Tambah seed (modal)    o  Kelola scope (overlay)
  l  Batas panjang (len): max_body JSON & min GET response (modal)
  a  Kelola attacker profiles (modal, kredensial untuk autorize)
  A  Jalankan autorize background (hanya di screen Endpoints)

[bold]Attacker Profiles (autorize)[/]
  a  Buka modal daftar profil attacker (out/<target>/profiles.yaml).
     Di screen Endpoints pakai huruf kecil `a` karena Shift+A menjalankan
     autorize.
     n  profil baru   e  edit   d  hapus (konfirmasi)   enter  detail
     esc  tutup
  Editor profil: isi Profile name + baris Key/Value (nama header persis
  seperti di Burp, value mentah). Checkbox Enabled mengatur apakah profil
  ikut dijalankan autorize (disabled disimpan tapi di-skip). Tab pindah
  field, ctrl+t atau tombol "+ Tambah baris" menambah baris, Hapus
  menghapus baris, ctrl+s/Enter simpan, esc batal. Key duplikat ditimpa
  (nilai terakhir menang).

[bold]Seed & Scope Management[/]
  i  Input seed baru: nilai atau label=nilai (contoh: 12345, user=999).
     Seed ditambah ke memori dan di-append ke ids-file (default ids.txt).
     Event lama yang sebelumnya no-seed langsung di-rematch (path, query,
     body JSON) dan hasilnya ditulis ke events.csv; traffic out-of-scope
     tetap tidak disentuh.
  d  Input seed baru mode dedup-off: nilai atau label=nilai.
     Request yang match seed ini tidak di-dedup jika body JSON-nya beda
     (baris terpisah di worklist); seed disimpan sebagai d=nilai.
  o  Overlay scope aktif dua section ALLOW / DENY (Tab atau kiri/kanan
     pindah section). a: tambah scope, e: edit scope terpilih, d: hapus
     scope terpilih (domain atau URL prefix). Deny ditulis dengan prefix !
     di BASE.scope.txt; allow menang OR lalu deny mengecualikan.
     Perubahan ditulis ke BASE.scope.txt; berlaku mulai traffic berikutnya.
     Minimal satu scope ALLOW wajib ada (deny saja tetap default deny).
     Hapus scope TIDAK menghapus baris worklist/events lama.
  Mode viewer: edit tetap persisten, berlaku untuk sesi live berikutnya.

[bold]Batas Panjang (len)[/]
  l  Modal untuk mengubah max_body (JSON) dan min_get_resp_len (GET).
     Default: max_body=65536 byte, min_get_resp_len=700 byte.
     min_get_resp_len hanya berlaku untuk GET: response lebih pendek
     di-drop sebagai small-response; method lain (POST/PUT/PATCH/DELETE)
     tidak kena aturan ini.
     Nilai disimpan ke BASE.maxlen dan langsung berlaku untuk traffic
     berikutnya pada sesi live; sesi viewer memakainya saat resume.

[bold]Endpoints[/]
  \u2191/\u2193  Move cursor
  enter  Tampilkan / sembunyikan detail panel
  /  Filter
  t  Tag filter (all/MT/BULK)   m  Method filter
  Shift+\u2191/\u2193/Home/End  Extend multi-select dari anchor (baris terpilih di-highlight)
  Ctrl+A  Pilih semua baris terlihat      Esc  Bersihkan seleksi
  x  Buka pilihan status (TODO/VULN/SAFE);
     \u2191/\u2193 pilih, enter simpan. Jika ada seleksi, status diterapkan ke
     semua baris terpilih sekaligus; baris regroup ke section status barunya.
  n  Edit notes            u  Toggle "only TODO" filter
  c  Copy example_url      C  Copy example_body
  ctrl+d  Clear history TUI (konfirmasi; CSV/sidecar tidak dihapus)
  Shift+A  Jalankan autorize background untuk semua worklist target.
     Status muncul di notifikasi: "Autorize started" lalu
     "Findings ready: <folder target>/findings.html" (log: findings.log).
     Tidak ada verdict otomatis; bandingkan HTTP code baseline vs attacker.

  Tabel dikelompokkan per status tracking (atas \u2192 bawah):
  TODO, VULN, SAFE. Kolom terakhir \u201cNotes\u201d berisi
  catatan manual endpoint (edit dengan n). HTTP code baseline vs attacker
  tampil di screen Compare (key 5), bukan di tabel Endpoints.

[bold]Workflow[/]
  1. Test the candidate manually in Burp Repeater (tool stays passive).
  2. Mark the result with x and add context with n.
  3. Press u to see only remaining TODO candidates.
  4. Keep using the same --out base per target so status carries over
     across sessions (persisted in BASE.status.csv).

[bold]Status meaning[/]
  TODO = belum diuji   VULN = rentan   SAFE = aman

[bold]Coverage[/]
  \u2191/\u2193  Move seed            enter  Expand/collapse
  c  Copy all endpoints for seed

[bold]Events[/]
  f  Toggle follow (on = ikut event baru saat kursor & viewport di bawah)
  ↑/↓  Scroll; geser ke atas berhenti mengikuti, kembali ke bawah ikut lagi
  /  Filter                c  Copy selected event
  enter  Tampilkan / sembunyikan panel alasan + Request / Response
  Panel detail: alasan di atas; Request (kiri) dan Response (kanan)
  berisi data live mentah (tidak dimodifikasi), bisa di-scroll.
  \u2190 / \u2192  Fokus ke pane Request / Response; \u2191/\u2193/PageUp/PageDown scroll.
  ctrl+d  Clear history TUI (konfirmasi; CSV tidak dihapus)

[bold]Sitemap[/]
  Pohon kandidat dari worklist (hanya yang cocok seed): host \u2192 segmen
  path \u2192 template utuh \u2192 method.
  \u2191/\u2193  Pindah baris         enter  Buka/tutup cabang
  g  Buka Endpoints terfilter prefix path node terpilih (tampil di
     header Endpoints; esc membersihkan filter prefix).
  Hitungan per cabang = rollup subtree: endpoints (jumlah baris worklist),
  todo/vuln/safe. Node dengan vuln>0 diberi aksen merah.

[bold]Compare (key 5)[/]
  Side-by-side baseline (victim capture) vs attacker (replay) untuk finding
  autorize: request headers/body, response body, dan body comparison JSON.
  \u2191/\u2193 atau j/k  pilih finding      enter  Toggle centang (\u2713/\u2610)
  / atau f  filter findings               c  Copy finding JSON
  esc  tutup filter
  Kolom Check: \u2713 = sudah diuji ulang, \u2610 = belum. Status centang
  otomatis tersimpan ke <folder target>/findings.status.csv dan ter-load
  kembali saat sesi berikutnya.
  Seleksi teks: drag mouse di panel baseline/attacker/diff, lalu ctrl+c
  untuk copy teks terpilih ke clipboard.
  Kolom Body: same/different/attacker-empty/baseline-empty/json-diff/
  text-diff/unavailable/ERROR. Tidak ada verdict otomatis.

[bold]Display[/]
  Tabel memakai satu baris per item. Ukuran font terminal diatur di
  emulator terminal Anda (mis. Konsole: Ctrl+Shift++ atau pengaturan
  profil terminal).

[dim]Passive: this TUI never sends requests to any target.[/]
"""


class HelpScreen(_BaseScreen):
    SCREEN_LABEL = "Help"
    LEGEND = [
        ("1-5/?", "screens"), ("esc/q", "back"),
    ]
    BINDINGS = [
        Binding("escape", "back", "Back", show=False),
        Binding("q", "back", "Back", show=False),
    ]

    def compose_body(self):
        yield Static(Text.from_markup(HELP_TEXT), id="help")

    def panel_title(self):
        return Text("Help", style=f"bold {ACCENT}")

    def footer_message(self):
        return "Passive \u2014 no requests sent"

    def action_back(self):
        self.app.switch_screen("endpoints")
