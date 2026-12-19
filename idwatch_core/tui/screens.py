"""Textual screens: Endpoints, Coverage, Events, Sitemap, Help."""
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, DataTable, Input, OptionList, Static
from textual.widgets.option_list import Option

from ..sitemap import build_tree, total_counts, total_nodes
from ..status import STATUS_VALUES
from . import actions
from .themes import ACCENT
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
    """Overlay listing active scopes (cli/file), add/remove with persistence."""

    BINDINGS = [
        Binding("escape", "close", "Tutup", show=False),
        Binding("a", "add_scope", "Tambah", show=False),
        Binding("e", "edit_scope", "Edit", show=False),
        Binding("d", "delete_scope", "Hapus", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="scope-dialog"):
            yield Static(
                "Scope Aktif  (a: tambah  e: edit  d: hapus  esc: tutup)",
                id="scope-title",
            )
            yield DataTable(id="scope-table")
            yield Static(
                "Perubahan berlaku mulai traffic berikutnya; "
                "baris worklist lama tetap.",
                id="scope-hint",
            )

    def on_mount(self):
        table = self.query_one("#scope-table", DataTable)
        table.cursor_type = "row"
        table.add_columns("#", "Scope", "Source")
        self._populate()
        table.focus()

    def _is_viewer(self):
        return getattr(self.app.source, "mode", "") == "viewer"

    def _items(self):
        try:
            return list(self.app.source.scope_items())
        except Exception:
            return []

    def _populate(self):
        table = self.query_one("#scope-table", DataTable)
        previous = table.cursor_row if table.row_count else 0
        table.clear()
        items = self._items()
        for index, (raw, source) in enumerate(items):
            table.add_row(str(index + 1), raw, source)
        if items:
            row = min(max(previous, 0), len(items) - 1)
            try:
                table.move_cursor(row=row, animate=False)
            except Exception:
                pass

    def _selected_index(self):
        items = self._items()
        if not items:
            return None
        table = self.query_one("#scope-table", DataTable)
        row = table.cursor_row
        if row is None or row < 0 or row >= len(items):
            return None
        return row

    def _toast_suffix(self):
        return " (berlaku untuk sesi live berikutnya)" if self._is_viewer() else ""

    def action_add_scope(self):
        def apply(value):
            if value is None:
                return
            raw = str(value).strip()
            if not raw:
                self.app.notify("scope tidak boleh kosong", severity="warning")
                return
            ok, msg = self.app.source.scope_add(raw)
            if ok:
                self.app.notify(
                    "scope aktif mulai traffic berikutnya" + self._toast_suffix()
                )
            else:
                self.app.notify(msg, severity="error")
            self._populate()

        self.app.push_screen(
            InputModal(
                "Tambah Scope (domain atau URL prefix):",
                "vercel.com atau https://vercel.com/api",
            ),
            apply,
        )

    def action_edit_scope(self):
        index = self._selected_index()
        if index is None:
            self.app.notify("tidak ada scope terpilih", severity="warning")
            return
        items = self._items()
        current = items[index][0] if index < len(items) else ""

        def apply(value):
            if value is None:
                return
            raw = str(value).strip()
            if not raw:
                self.app.notify("scope tidak boleh kosong", severity="warning")
                return
            ok, msg = self.app.source.scope_edit(index, raw)
            if ok:
                self.app.notify(
                    "scope diubah mulai traffic berikutnya" + self._toast_suffix()
                )
            else:
                self.app.notify(msg, severity="error")
            self._populate()

        self.app.push_screen(
            InputModal(
                "Edit Scope (domain atau URL prefix):",
                "vercel.com atau https://vercel.com/api",
                value=current,
            ),
            apply,
        )

    def action_delete_scope(self):
        index = self._selected_index()
        if index is None:
            self.app.notify("tidak ada scope terpilih", severity="warning")
            return
        ok, msg = self.app.source.scope_remove(index)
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
        table.add_columns("#", "Profile", "Headers")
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
        if not headers:
            text = f"{profile['name']}\n(no headers)"
        else:
            lines = [f"{key}: {value}" for key, value in headers.items()]
            text = f"{profile['name']}\n" + "\n".join(lines)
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
            updated.append({"name": name, "headers": headers})
        else:
            updated = []
            for profile in self._profiles:
                if profile["name"] == original:
                    updated.append({"name": name, "headers": headers})
                else:
                    updated.append(dict(profile))
            if not any(p["name"] == name for p in updated):
                updated.append({"name": name, "headers": headers})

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
        self._open_editor({"name": "", "headers": {}}, None)

    def action_edit_profile(self):
        profile = self._selected()
        if profile is None:
            self.app.notify("tidak ada profil terpilih", severity="warning")
            return
        copy = {
            "name": profile["name"],
            "headers": dict(profile.get("headers") or {}),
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
        self.dismiss({
            "name": name,
            "headers": headers,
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
        ("1-4/?", "screens"), ("/", "filter"), ("x", "status"),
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
        self._set_footer(message)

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
        ("1-4/?", "screens"), ("\u2191\u2193", "seed"),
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
        ("1-4/?", "screens"), ("\u2191\u2193", "move"),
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


class EventsScreen(_BaseScreen):
    SCREEN_LABEL = "Events"
    LEGEND = [
        ("1-4/?", "screens"), ("f", "follow"), ("/", "filter"),
        ("ctrl+d", "clear"), ("c", "copy"), ("q", "quit"),
    ]
    BINDINGS = [
        Binding("f", "toggle_follow", "Follow", show=False),
        Binding("slash", "open_filter", "Filter", show=False),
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
        yield Input(placeholder="filter events...", id="filter")

    def panel_title(self):
        return title_text("Events", "all \u00b7 follow", 0)

    def on_mount(self):
        self.refresh_from_source(force=True)
        self.query_one("#events", EventLog).focus()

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

    def action_toggle_follow(self):
        self.follow = not self.follow
        self.notify(f"follow: {'on' if self.follow else 'paused'}")
        self._update_chrome(self._filtered)
        if self.follow:
            self.query_one("#events", EventLog).scroll_end(animate=False)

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
  ?  This help              q  Quit (writes report)
  ctrl+c  Force quit        r  Refresh data
  i  Tambah seed (modal)    o  Kelola scope (overlay)
  a  Kelola attacker profiles (modal, kredensial untuk autorize)
  A  Jalankan autorize background (hanya di screen Endpoints)

[bold]Attacker Profiles (autorize)[/]
  a  Buka modal daftar profil attacker (out/<target>/profiles.yaml).
     Di screen Endpoints pakai huruf kecil `a` karena Shift+A menjalankan
     autorize.
     n  profil baru   e  edit   d  hapus (konfirmasi)   enter  detail
     esc  tutup
  Editor profil: isi Profile name + baris Key/Value (nama header persis
  seperti di Burp, value mentah). Tab pindah field, ctrl+t atau tombol
  "+ Tambah baris" menambah baris, Hapus menghapus baris, ctrl+s/Enter
  simpan, esc batal. Key duplikat ditimpa (nilai terakhir menang).

[bold]Seed & Scope Management[/]
  i  Input seed baru: nilai atau label=nilai (contoh: 12345, user=999).
     Seed ditambah ke memori dan di-append ke ids-file (default ids.txt).
     Berlaku mulai traffic berikutnya; tidak scan ulang traffic lama.
  o  Overlay scope aktif (sumber cli/file).
     a: tambah scope (domain atau URL prefix), e: edit scope terpilih,
     d: hapus scope terpilih.
     Perubahan ditulis ke BASE.scope.txt; berlaku mulai traffic berikutnya.
     Hapus scope TIDAK menghapus baris worklist/events lama.
  Mode viewer: edit tetap persisten, berlaku untuk sesi live berikutnya.

[bold]Endpoints[/]
  \u2191/\u2193  Move cursor
  enter  Tampilkan / sembunyikan detail panel
  /  Filter
  t  Tag filter (all/MT/BULK)   m  Method filter
  x  Buka pilihan status (TODO/VULN/SAFE/TESTED/SKIP);
     \u2191/\u2193 pilih, enter simpan. Baris langsung regroup ke
     section status barunya.
  n  Edit notes            u  Toggle "only TODO" filter
  c  Copy example_url      C  Copy example_body
  ctrl+d  Clear history TUI (konfirmasi; CSV/sidecar tidak dihapus)
  Shift+A  Jalankan autorize background untuk semua worklist target.
     Status muncul di notifikasi: "Autorize started" lalu
     "Findings ready: <folder target>/findings.html" (log: findings.log).
     Tidak ada verdict otomatis; bandingkan HTTP code baseline vs attacker.

  Tabel dikelompokkan per status tracking (atas \u2192 bawah):
  TODO, VULN, SAFE, TESTED, SKIP. Kolom terakhir \u201cHTTP\u201d menunjukkan
  status code response baseline (victim), bukan status tracking.

[bold]Workflow[/]
  1. Test the candidate manually in Burp Repeater (tool stays passive).
  2. Mark the result with x and add context with n.
  3. Press u to see only remaining TODO candidates.
  4. Keep using the same --out base per target so status carries over
     across sessions (persisted in BASE.status.csv).

[bold]Status meaning[/]
  TODO = belum diuji   TESTED = sudah diuji   VULN = rentan
  SAFE = aman          SKIP = dilewati

[bold]Coverage[/]
  \u2191/\u2193  Move seed            enter  Expand/collapse
  c  Copy all endpoints for seed

[bold]Events[/]
  f  Toggle follow         \u2191/\u2193  Scroll (when paused)
  /  Filter                c  Copy selected event
  ctrl+d  Clear history TUI (konfirmasi; CSV tidak dihapus)

[bold]Sitemap[/]
  Pohon kandidat dari worklist (hanya yang cocok seed): host \u2192 segmen
  path \u2192 template utuh \u2192 method.
  \u2191/\u2193  Pindah baris         enter  Buka/tutup cabang
  g  Buka Endpoints terfilter prefix path node terpilih (tampil di
     header Endpoints; esc membersihkan filter prefix).
  Hitungan per cabang = rollup subtree: endpoints (jumlah baris worklist),
  todo/tested/vuln/safe/skip. Node dengan vuln>0 diberi aksen merah.

[bold]Display[/]
  Tabel memakai satu baris per item. Ukuran font terminal diatur di
  emulator terminal Anda (mis. Konsole: Ctrl+Shift++ atau pengaturan
  profil terminal).

[dim]Passive: this TUI never sends requests to any target.[/]
"""


class HelpScreen(_BaseScreen):
    SCREEN_LABEL = "Help"
    LEGEND = [
        ("1-4/?", "screens"), ("esc/q", "back"),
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
