"""Custom widgets for the idwatch TUI."""
import time

from rich.console import Group as RichGroup
from rich.syntax import Syntax
from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Static, Tree

from ..status import STATUS_VALUES, group_key_of
from .themes import (
    ACCENT, DIMMED, ERROR, SEED_MATCH, SELECTED_BG, STATUS_STYLE, TEXT,
    method_color, method_text, status_text,
)

MAX_JSON_DISPLAY = 4000


def _clip(text, limit=MAX_JSON_DISPLAY):
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... [truncated]"


def _fit(text, width):
    """Truncate text to width cells with an ellipsis when needed."""
    text = text or ""
    if width <= 1:
        return "\u2026"
    if len(text) <= width:
        return text
    return text[:width - 1] + "\u2026"


def legend_text(items):
    """Compact one-line key legend: key in accent, label dimmed."""
    out = Text()
    for index, (key, label) in enumerate(items):
        if index:
            out.append("  ")
        out.append(key, style=f"bold {ACCENT}")
        out.append(f":{label}", style=DIMMED)
    return out


def title_text(screen, info, count=None):
    """Panel border title, k9s-style: Screen (filter) [N]."""
    title = Text()
    title.append(screen, style=f"bold {ACCENT}")
    title.append(" ")
    title.append(f"({info})", style=SEED_MATCH)
    if count is not None:
        title.append(" ")
        title.append(f"[{count}]", style=TEXT)
    return title


class SessionHeader(Vertical):
    """Two-line session summary and worklist progress counters."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._last_key = None

    def compose(self):
        yield Static("", id="session-line1")
        yield Static("", id="session-line2")

    def refresh_from_source(self, source):
        try:
            values = source.scope_values()
        except Exception:
            values = getattr(source, "scopes", []) or []
        scope = ", ".join(values) if values else "-"
        seeds = len(source.seeds())
        groups = len(source.groups())
        counts = source.status_counts()

        line1 = Text()
        line1.append("mode ", style=DIMMED)
        line1.append(str(source.mode or "").upper(), style=f"bold {ACCENT}")
        line1.append("  ")
        line1.append("seeds ", style=DIMMED)
        line1.append(str(seeds), style=SEED_MATCH)
        line1.append("  ")
        line1.append("events ", style=DIMMED)
        line1.append(str(source.event_count), style=SEED_MATCH)
        line1.append("  ")
        line1.append("groups ", style=DIMMED)
        line1.append(str(groups), style=SEED_MATCH)
        line1.append("  ")
        line1.append("scope ", style=DIMMED)
        line1.append(scope, style=TEXT)

        line2 = Text()
        for index, name in enumerate(STATUS_VALUES):
            if index:
                line2.append("  ")
            line2.append(f"{name.lower()} ", style=DIMMED)
            line2.append(str(counts[name]), style=STATUS_STYLE.get(name, DIMMED))

        key = (line1.plain, line2.plain)
        if key == self._last_key:
            return
        self._last_key = key
        self.query_one("#session-line1", Static).update(line1)
        self.query_one("#session-line2", Static).update(line2)


class FooterBar(Horizontal):
    """Thin footer: active-screen pill, status message, local clock."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._last_key = None

    def compose(self):
        yield Static("", id="screen-pill")
        yield Static(
            "i:seed o:scope a:profiles A:autorize 5:Compare", id="global-keys"
        )
        yield Static("", id="footer-msg")
        yield Static("", id="clock")

    def update_info(self, pill, message):
        clock = time.strftime("%H:%M:%S")
        key = (pill, message, clock)
        if key == self._last_key:
            return
        self._last_key = key
        self.query_one("#screen-pill", Static).update(pill)
        self.query_one("#footer-msg", Static).update(message)
        self.query_one("#clock", Static).update(clock)


class BolaTable(DataTable):
    """Grouped BOLA candidates rendered in status sections (TODO..SKIP)."""

    BINDINGS = [
        Binding("shift+up", "extend_selection_up", "Extend up", show=False),
        Binding("shift+down", "extend_selection_down", "Extend down", show=False),
        Binding("shift+home", "extend_selection_home", "Extend home", show=False),
        Binding("shift+end", "extend_selection_end", "Extend end", show=False),
        Binding("ctrl+a", "select_all_groups", "Select all", show=False),
        Binding("escape", "clear_selection_action", "Clear selection", show=False),
    ]

    def __init__(self, **kwargs):
        kwargs.setdefault("zebra_stripes", True)
        kwargs.setdefault("cursor_type", "row")
        kwargs.setdefault("cell_padding", 1)
        kwargs.setdefault("header_height", 1)
        kwargs.setdefault("show_row_labels", False)
        super().__init__(**kwargs)
        self.groups = []
        self.rows_meta = []       # ("group", Group) or ("header", method)
        self._last_groups = []
        self._last_show_headers = True
        self._last_width = 0
        self._multi_select = False
        self._anchor_row = None
        self._selected_rows = set()

    def on_mount(self):
        self.add_columns("#", "Method", "Path", "Loc", "Seeds", "Notes")

    def on_resize(self, event):
        width = self.size.width
        if width and width != self._last_width and self._last_groups:
            self._last_width = width
            self._render(self._last_groups, self._last_show_headers)

    def populate(self, groups, show_status_headers=True):
        self._last_groups = list(groups)
        self._last_show_headers = show_status_headers
        self._last_width = self.size.width or 0
        self._render(self._last_groups, show_status_headers)

    # --- multi-select -------------------------------------------------------

    def get_selected_groups(self):
        """Return Group objects for currently selected rows (deduped, ordered)."""
        if not self._selected_rows or not self.rows_meta:
            return []
        out = []
        seen = set()
        for row_index in sorted(self._selected_rows):
            if not (0 <= row_index < len(self.rows_meta)):
                continue
            kind, value = self.rows_meta[row_index]
            if kind != "group":
                continue
            key = group_key_of(value)
            if key in seen:
                continue
            seen.add(key)
            out.append(value)
        return out

    def clear_selection(self, render=True):
        had_selection = bool(
            self._selected_rows or self._multi_select
            or self._anchor_row is not None
        )
        self._selected_rows.clear()
        self._multi_select = False
        self._anchor_row = None
        if had_selection and render and self._last_groups:
            self._render(self._last_groups, self._last_show_headers)
            self._notify_selection_changed()
        return had_selection

    def _notify_selection_changed(self):
        try:
            handler = getattr(self.screen, "_on_selection_changed", None)
            if callable(handler):
                handler()
        except Exception:
            pass

    def _apply_range(self, anchor, target):
        lo, hi = sorted((anchor, target))
        self._selected_rows = {
            index for index in range(lo, hi + 1)
            if 0 <= index < len(self.rows_meta)
            and self.rows_meta[index][0] == "group"
        }

    def _extend_selection(self, target):
        if not self.rows_meta:
            return
        max_row = min(self.row_count, len(self.rows_meta)) - 1
        if max_row < 0:
            return
        target = max(0, min(int(target), max_row))
        if self._anchor_row is None:
            cursor = self.cursor_row
            if cursor is None:
                cursor = target
            self._anchor_row = max(0, min(cursor, max_row))
        self._multi_select = True
        try:
            self.move_cursor(row=target, animate=False)
        except Exception:
            pass
        self._apply_range(self._anchor_row, target)
        if self._last_groups:
            self._render(self._last_groups, self._last_show_headers)
        self._notify_selection_changed()

    def action_extend_selection_up(self):
        cursor = self.cursor_row if self.cursor_row is not None else 0
        self._extend_selection(cursor - 1)

    def action_extend_selection_down(self):
        cursor = self.cursor_row if self.cursor_row is not None else -1
        self._extend_selection(cursor + 1)

    def action_extend_selection_home(self):
        self._extend_selection(0)

    def action_extend_selection_end(self):
        self._extend_selection(max(0, self.row_count - 1))

    def action_select_all_groups(self):
        if not self.rows_meta:
            return
        self._selected_rows = {
            index for index, (kind, _) in enumerate(self.rows_meta)
            if kind == "group"
        }
        self._multi_select = bool(self._selected_rows)
        if self._anchor_row is None:
            first = next(iter(sorted(self._selected_rows)), 0)
            self._anchor_row = first
        if self._last_groups:
            self._render(self._last_groups, self._last_show_headers)
        self._notify_selection_changed()

    def action_clear_selection_action(self):
        if self.clear_selection():
            return
        # No active selection: preserve Escape's previous screen behavior.
        handler = getattr(self.screen, "action_close_filter", None)
        if callable(handler):
            handler()

    # --- rendering ----------------------------------------------------------

    def move_to_status(self, status):
        """Move the cursor to the first group row of a status section."""
        target = (status or "TODO").upper()
        for index, (kind, value) in enumerate(self.rows_meta):
            if kind != "group":
                continue
            if (getattr(value, "status", "TODO") or "TODO").upper() == target:
                self.move_cursor(row=index, animate=False)
                return True
        return False

    def _current_key(self):
        group = self.selected_group()
        if group is None:
            return None
        return group_key_of(group)

    def _render(self, groups, show_status_headers):
        selected_key = self._current_key()
        selected_group_keys = {
            group_key_of(group) for group in self.get_selected_groups()
        }
        self.clear()
        self.rows_meta = []
        self.groups = list(groups)
        new_selected_rows = set()
        # Use this table's own width: it lives inside the bordered panel, so
        # app width would overshoot by the border/padding columns.
        width = self.size.width
        if not isinstance(width, int) or width <= 0:
            try:
                width = max(20, self.app.size.width - 4)
            except Exception:
                width = 100
        seeds_width = 12 if width >= 110 else 10
        notes_width = 24 if width >= 140 else (18 if width >= 110 else 12)
        # 6 columns * (2*cell_padding=2) = 12; fixed content #, method, loc
        # ~14; keep room for notes + border/scrollbar.
        path_width = max(
            12, min(width - 29 - seeds_width - notes_width, 140)
        )

        counts = {}
        for g in self.groups:
            section = (getattr(g, "status", "TODO") or "TODO").upper()
            counts[section] = counts.get(section, 0) + 1

        current_status = None
        restore_row = None
        number = 0
        for g in self.groups:
            section = (getattr(g, "status", "TODO") or "TODO").upper()
            if show_status_headers and section != current_status:
                current_status = section
                self.add_row(
                    Text(""),
                    Text(""),
                    Text(
                        f"\u2500\u2500 {section} ({counts.get(section, 0)}) \u2500\u2500",
                        style=STATUS_STYLE.get(section, DIMMED),
                    ),
                    Text(""), Text(""), Text(""),
                    height=1,
                )
                self.rows_meta.append(("header", section))
            number += 1
            seeds = g.matched_seed or ""
            notes = " ".join(str(getattr(g, "notes", "") or "").split())
            row_index = len(self.rows_meta)
            group_key = group_key_of(g)
            is_selected = group_key in selected_group_keys
            cells = [
                Text(str(number), style=DIMMED),
                method_text(g.method),
                Text(_fit(g.template or "", path_width), style=TEXT),
                Text(g.id_location or "-", style=DIMMED),
                Text(_fit(seeds, seeds_width), style=SEED_MATCH),
                Text(
                    _fit(notes or "-", notes_width),
                    style=TEXT if notes else DIMMED,
                ),
            ]
            if is_selected:
                for cell in cells:
                    cell.stylize(SELECTED_BG)
                new_selected_rows.add(row_index)
            self.add_row(*cells, height=1)
            self.rows_meta.append(("group", g))
            if selected_key is not None and group_key == selected_key:
                restore_row = row_index

        self._selected_rows = new_selected_rows
        if not self._selected_rows:
            self._multi_select = False
            self._anchor_row = None
        if self.groups:
            if restore_row is None:
                restore_row = next(
                    (i for i, (kind, _) in enumerate(self.rows_meta) if kind == "group"),
                    0,
                )
            self.move_cursor(row=min(restore_row, len(self.rows_meta) - 1), animate=False)

    def selected_group(self):
        if not self.groups or not self.rows_meta:
            return None
        row = self.cursor_row
        if not (0 <= row < len(self.rows_meta)):
            return None
        kind, value = self.rows_meta[row]
        if kind == "group":
            return value
        # Cursor on a method header: pick the next group row, else previous.
        for i in range(row + 1, len(self.rows_meta)):
            if self.rows_meta[i][0] == "group":
                return self.rows_meta[i][1]
        for i in range(row - 1, -1, -1):
            if self.rows_meta[i][0] == "group":
                return self.rows_meta[i][1]
        return None


class DetailPanel(Static):
    """Selected endpoint detail: path, keys, hints, example URL/body, metadata."""

    def on_mount(self):
        self.border_title = Text("Detail", style=f"bold {ACCENT}")

    def _keys_text(self, group):
        loc = (group.id_location or "").lower()
        qkeys = list(group.query_keys or ())
        bkeys = list(group.body_keys or ())
        if loc == "path":
            return "(path)"
        if loc == "query":
            return ", ".join(qkeys) or "(query)"
        if loc == "body":
            return ", ".join(bkeys) or "(body)"
        parts = []
        if "path" in (group._locations or set()):
            parts.append("(path)")
        for k in qkeys:
            if k not in parts:
                parts.append(k)
        for k in bkeys:
            if k not in parts:
                parts.append(k)
        return ", ".join(parts) if parts else "-"

    def show_group(self, group):
        if group is None:
            self.update(Text("No endpoint selected.", style=DIMMED))
            return
        header = Text()
        header.append_text(method_text(group.method))
        header.append("  ")
        header.append("path: ", style=DIMMED)
        header.append(group.template or "", style=TEXT)

        meta = Text(
            f"loc={group.id_location or '-'}  source={group.source}",
            style=DIMMED,
        )
        status_line = Text("status: ")
        status_line.append_text(status_text(getattr(group, "status", "TODO")))
        notes = getattr(group, "notes", "") or ""
        if notes:
            status_line.append("  ")
            status_line.append("notes: ", style=DIMMED)
            status_line.append(notes, style=TEXT)

        keys = Text("keys: ", style=DIMMED)
        keys.append(self._keys_text(group), style=ACCENT)

        seeds = Text(f"seeds: {group.matched_seed or '-'}", style=SEED_MATCH)

        parts = [header, meta, status_line, keys, seeds]
        tags = group.tags or set()
        if "mismatch-test" in tags:
            parts.append(Text(
                "hint: mismatch-test \u2014 seed muncul di path DAN body; "
                "uji beda nilai path vs body",
                style="bold #f7768e",
            ))
        if "bulk" in tags:
            parts.append(Text(
                "hint: bulk \u2014 seed muncul di dalam array JSON",
                style="#e0af68",
            ))
        if group.example_url:
            parts.append(Text("example_url:", style=DIMMED))
            parts.append(Text(group.example_url, style=ACCENT))
        if group.body_template:
            parts.append(Text("body_template:", style=DIMMED))
            parts.append(Syntax(_clip(group.body_template), "json", theme="monokai", word_wrap=True))
        if group.example_body:
            parts.append(Text("example_body:", style=DIMMED))
            parts.append(Syntax(_clip(group.example_body), "json", theme="monokai", word_wrap=True))
        parts.append(Text(
            f"first_seen={group.first_seen}  last_seen={group.last_seen}", style=DIMMED
        ))
        self.update(RichGroup(*parts))


class SitemapPanel(Tree):
    """Candidate-only sitemap tree: host -> segments -> template -> method."""

    BINDINGS = [
        Binding("enter", "toggle_node", "Expand/collapse"),
    ]

    def __init__(self, **kwargs):
        super().__init__("sitemap", **kwargs)
        self.show_root = False
        self._last_roots = []
        self._populated = False
        self._nodes_by_key = {}

    @staticmethod
    def _is_method(node):
        return getattr(node, "kind", "") == "method"

    def _render_label(self, node):
        counts = getattr(node, "counts", {}) or {}
        if self._is_method(node):
            status = (getattr(node, "status", "TODO") or "TODO").upper()
            label = Text()
            label.append(
                str(getattr(node, "method", "") or ""),
                style=STATUS_STYLE.get(status, DIMMED),
            )
            label.append(f"  {status}", style=STATUS_STYLE.get(status, DIMMED))
            return label
        text = (
            f"{node.label}  ({counts.get('endpoints', 0)} endpoint \u2502 "
            f"todo={counts.get('todo', 0)} vuln={counts.get('vuln', 0)} "
            f"tested={counts.get('tested', 0)} safe={counts.get('safe', 0)} "
            f"skip={counts.get('skip', 0)})"
        )
        if counts.get("vuln", 0) > 0:
            return Text(text, style=f"bold {ERROR}")
        return Text(text, style=TEXT)

    def _collect_state(self):
        expanded = set()
        selected = None
        node = self.cursor_node
        if node is not None and node.data is not None:
            selected = getattr(node.data, "key", None)
        stack = list(self.root.children)
        while stack:
            item = stack.pop()
            data = item.data
            if data is not None and item.is_expanded:
                key = getattr(data, "key", None)
                if key is not None:
                    expanded.add(key)
            stack.extend(item.children)
        return expanded, selected

    def _add_sitemap_node(self, parent, node, expanded_keys, first_populate):
        if node.kind == "method":
            tree_node = parent.add_leaf(self._render_label(node), data=node)
        else:
            key = getattr(node, "key", None)
            if first_populate:
                expand = node.depth <= 1
            else:
                expand = key in expanded_keys
            tree_node = parent.add(
                self._render_label(node), data=node, expand=expand,
            )
        self._nodes_by_key[getattr(node, "key", None)] = tree_node
        for child in node.children:
            self._add_sitemap_node(tree_node, child, expanded_keys, first_populate)

    def populate(self, roots):
        self._last_roots = list(roots)
        expanded_keys, selected_key = self._collect_state()
        first_populate = not self._populated
        self.clear()
        self._nodes_by_key = {}
        self.root.expand()
        for root in roots:
            self._add_sitemap_node(self.root, root, expanded_keys, first_populate)
        self._populated = True
        # Ensure Textual assigns line numbers to freshly added nodes before
        # restoring the cursor; move_cursor relies on node._line.
        _ = self._tree_lines
        target = self._nodes_by_key.get(selected_key)
        if target is None and self.root.children:
            target = self.root.children[0]
        if target is not None:
            try:
                self.move_cursor(target)
            except Exception:
                pass

    def selected_sitemap_node(self):
        node = self.cursor_node
        if node is None:
            return None
        return node.data


class SeedPanel(Tree):
    """Object-centric coverage: seed -> endpoints referencing it."""

    BINDINGS = [
        Binding("enter", "toggle_node", "Expand/collapse"),
    ]

    def __init__(self, **kwargs):
        super().__init__("seeds", **kwargs)
        self.show_root = False

    def populate(self, coverage):
        # Preserve highlighted and expanded seeds across live refreshes.
        current = None
        node = self.cursor_node
        if node is not None and node.data:
            current = node.data
        expanded = set()
        for child in self.root.children:
            if child.data and child.is_expanded:
                expanded.add(child.data)
        self.clear()
        self.root.expand()
        restore = None
        for seed in sorted(coverage):
            items = coverage[seed]
            seed_node = self.root.add(
                Text(f"{seed}  ({len(items)} endpoints)", style=SEED_MATCH),
                data=seed,
                expand=seed in expanded,
            )
            for method, template, _tags in items:
                label = Text()
                label.append(f"{method:<6} ", style=f"bold {method_color(method)}")
                label.append(template or "", style=TEXT)
                seed_node.add_leaf(label, data=seed)
            if seed == current:
                restore = seed_node
        if restore is not None:
            self.move_cursor(restore)

    def selected_seed(self):
        node = self.cursor_node
        if node is None:
            return None
        # Walk up until a node carrying a seed value is found.
        while node is not None and not node.data:
            node = node.parent
        return node.data if node is not None else None


FRESH_WINDOW_SECONDS = 2.0
FRESH_BG = " on #2a2e42"


class EventLog(DataTable):
    """Live event feed. Matched rows are highlighted, skipped rows dimmed."""

    def __init__(self, **kwargs):
        kwargs.setdefault("zebra_stripes", False)
        kwargs.setdefault("cursor_type", "row")
        kwargs.setdefault("cell_padding", 1)
        kwargs.setdefault("header_height", 1)
        kwargs.setdefault("show_row_labels", False)
        super().__init__(**kwargs)
        self.events = []
        self._rendered = 0
        self._fresh_until = {}
        self._last_width = 0

    def on_mount(self):
        self.add_columns("Time", "Method", "Path", "Seed", "HTTP", "Result")

    def _move_cursor(self, row):
        """Move the cursor programmatically within bounds (no-op if unchanged)."""
        if self.row_count == 0:
            return
        row = max(0, min(int(row), self.row_count - 1))
        if row != self.cursor_row:
            self.move_cursor(row=row, animate=False)

    def _at_bottom(self):
        """True when the cursor is on the last row and the view is scrolled down.

        Follow is position-based: no message bookkeeping is involved, so a
        stray RowHighlighted from add_row/clear cannot pause or resume it.
        """
        if not self.row_count:
            return False
        return self.cursor_row >= self.row_count - 1 and self.is_vertical_scroll_end

    def snap_to_bottom(self):
        """Jump cursor and viewport to the newest row (explicit follow toggle)."""
        if self.row_count:
            self._move_cursor(self.row_count - 1)
            self.scroll_end(animate=False)

    def on_resize(self, event):
        width = self.size.width
        if width and width != self._last_width and self.events:
            self._last_width = width
            self.rebuild(self.events)

    def _fit_widths(self):
        width = self.size.width
        if not isinstance(width, int) or width <= 0:
            try:
                width = max(20, self.app.size.width - 4)
            except Exception:
                width = 100
        seed_width = 14 if width >= 110 else 10
        # 6 columns * (2*cell_padding=2) = 12; fixed content Time 8, Method 6,
        # HTTP 3, Result 12; 2 cells spare.
        path_width = max(12, min(width - 12 - 8 - 6 - 3 - 12 - seed_width - 2, 120))
        return path_width, seed_width

    @staticmethod
    def _event_time(raw):
        raw = str(raw or "")
        if len(raw) >= 19 and raw[10] == "T":
            return raw[11:19]
        return raw[-8:]

    def _row_cells(self, event, fresh=False):
        def st(style):
            return style + FRESH_BG if fresh else style

        path_width, seed_width = self._fit_widths()
        ts = self._event_time(event.get("timestamp"))
        if event.get("matched"):
            method_style = st(f"bold {method_color(event.get('method', ''))}")
            template_style = st(TEXT)
            seed_style = st(SEED_MATCH)
            tag = "match"
            tag_style = st(TEXT)
        else:
            method_style = st(DIMMED)
            template_style = st(DIMMED)
            seed_style = st(DIMMED)
            tag = event.get("reason") or "skip"
            tag_style = st(DIMMED)
        return (
            Text(_fit(ts, 8), style=st(DIMMED)),
            Text(_fit((event.get("method") or "").upper(), 6), style=method_style),
            Text(_fit(event.get("template") or "", path_width), style=template_style),
            Text(_fit(event.get("seed") or "-", seed_width), style=seed_style),
            Text(_fit(str(event.get("http_status") or ""), 3), style=template_style),
            Text(_fit(tag, 12), style=tag_style),
        )

    def _rebuild_rows(self, events, fresh=None, keep_cursor=None):
        """Redraw every row, preserving cursor and user viewport.

        DataTable.clear() resets scroll to the top. Restore the previous
        scroll offset afterwards so fresh-expiry redraws and forced rebuilds
        do not make the Events screen jump.
        """
        scroll = self.scroll_y
        self.clear()
        self.events = list(events)
        self._fresh_until = dict(fresh or {})
        for i, event in enumerate(self.events):
            self.add_row(
                *self._row_cells(event, fresh=i in self._fresh_until), height=1,
            )
        self._rendered = len(self.events)
        self._last_width = self.size.width or 0
        if self.events:
            target = keep_cursor if keep_cursor is not None else self.cursor_row
            self._move_cursor(min(target, len(self.events) - 1))
        # Cursor restoration may scroll; the user's viewport position wins.
        try:
            self.scroll_to(y=min(scroll, self.max_scroll_y), animate=False)
        except Exception:
            pass

    def rebuild(self, events):
        cursor = self.cursor_row if self.row_count else 0
        self._rebuild_rows(events, keep_cursor=cursor)

    def append_new(self, events, follow=True):
        events = list(events)
        if len(events) < self._rendered:
            self.rebuild(events)
            return
        # Deque eviction: same length but a different tail object means the
        # oldest rows fell off. A plain append would leave stale rows on screen.
        if (events and self.events and len(events) == self._rendered
                and events[-1] is not self.events[-1]):
            at_bottom = self._at_bottom()
            self._rebuild_rows(
                events, keep_cursor=self.cursor_row if self.row_count else 0,
            )
            if follow and at_bottom:
                self.snap_to_bottom()
            return

        # Measure position BEFORE adding rows: only follow when the user is
        # already parked at the bottom. Wheel-up / cursor above the last row
        # must not be yanked down by incoming events.
        at_bottom = self._at_bottom()
        self.events = events
        added = False
        now = time.monotonic()
        for event in self.events[self._rendered:]:
            row_index = self.row_count
            self._fresh_until[row_index] = now + FRESH_WINDOW_SECONDS
            self.add_row(*self._row_cells(event, fresh=True), height=1)
            added = True
        self._rendered = len(self.events)
        if added:
            # Short highlight for freshly arrived rows, then redraw dimmer.
            self.set_timer(FRESH_WINDOW_SECONDS + 0.05, self._expire_fresh)
            if follow and at_bottom:
                self.snap_to_bottom()

    def _expire_fresh(self):
        if not self._fresh_until:
            return
        now = time.monotonic()
        remaining = {i: t for i, t in self._fresh_until.items() if t > now}
        if len(remaining) == len(self._fresh_until):
            return
        cursor = self.cursor_row if self.row_count else 0
        self._rebuild_rows(self.events, fresh=remaining, keep_cursor=cursor)

