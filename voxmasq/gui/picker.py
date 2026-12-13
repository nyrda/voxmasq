"""Choosing one of many, such as the correction model or the microphone.

`PickerRow` shows the choice in full. Tapping it opens `PickerDialog`, which
searches, checks the current choice, and lists the choices with a quiet line
each. The list loads in a task while the dialog shows that it is loading, so
nothing waits for the engine or PipeWire. A long list grouped by provider shows
one expandable row per group, whose rows are made when it opens, and a search
shows at most `SHOWN` matches.
"""

from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..engines import matches
from . import aio, strings, widgets

# Matches a search shows at most.
SHOWN = 100
# Milliseconds of typing a search waits for before it filters.
SEARCH_DELAY = 120
# Frames the current choice's row may take to settle before it is scrolled to.
REVEAL_FRAMES = 120


@dataclass
class Item:
    value: str
    title: str
    subtitle: str = ""
    # The heading of its group, such as the provider; empty for an ungrouped list.
    group: str = ""
    # A short mark after the title, such as "Default".
    tag: str = ""


@dataclass
class Loaded:
    items: list
    # One quiet line above the list, such as why the engine could not list.
    note: str | None = None
    # Items shown before the list, such as the default, when loading changed them.
    fixed: list | None = None


class PickerRow(Adw.ActionRow):
    """A row with a title and the current choice below it, in full; it wraps on a
    narrow window instead of being cut off."""

    def __init__(self, title, on_activate):
        super().__init__(title=widgets.escape(title), activatable=True)
        self.add_css_class("property")
        self.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.connect("activated", lambda *_: on_activate())

    def show(self, choice):
        self.set_subtitle(widgets.escape(choice))


def item_row(item, current, on_pick, shown=None):
    """A choice's row; `shown(row)` is told of the current choice's row."""
    row = Adw.ActionRow(title=widgets.escape(item.title), activatable=True)
    if item.subtitle:
        row.set_subtitle(widgets.escape(item.subtitle))
    if item.tag:
        tag = Gtk.Label(label=item.tag, valign=Gtk.Align.CENTER)
        tag.add_css_class("tag")
        row.add_suffix(tag)
    if item.value == current:
        check = Gtk.Image(icon_name="object-select-symbolic", valign=Gtk.Align.CENTER)
        check.add_css_class("accent")
        check.update_property([Gtk.AccessibleProperty.LABEL], [strings.PICKER_CURRENT])
        row.add_suffix(check)
        if shown is not None:
            shown(row)
    row.connect("activated", lambda *_: on_pick(item.value))
    return row


class PickerDialog(Adw.Dialog):
    """Search, the fixed items such as the default, then the loaded list.

    `load` is a coroutine function returning `Loaded`; `other`, when given, is
    (title, hint) of a field for a value typed by hand. The group holding `current`
    opens, or the one holding `near`, such as the default it stands for."""

    def __init__(
        self, title, *, fixed, load, current, on_pick, loading, other=None, near=None, list_title=""
    ):
        super().__init__(title=title, content_width=520, content_height=640)
        self.current, self.on_pick, self.near = current, on_pick, near
        self.list_title = list_title
        self.items = None
        self.searching = None
        self.current_row = None

        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.search = Gtk.SearchEntry(
            placeholder_text=strings.PICKER_SEARCH, hexpand=True, sensitive=False
        )
        self.search.connect("search-changed", lambda *_: self._search_soon())
        self.search.connect("activate", lambda *_: self._pick_first())
        # Escape clears the search, and closes the dialog when there is none.
        self.search.connect(
            "stop-search",
            lambda entry: entry.set_text("") if entry.get_text() else self.close(),
        )
        bar = Adw.Clamp(child=self.search, maximum_size=560)
        bar.add_css_class("picker-search")
        view.add_top_bar(bar)
        self.page = Adw.PreferencesPage()
        view.set_content(self.page)
        self.set_child(view)

        self.top = Adw.PreferencesGroup()
        self.page.add(self.top)
        self.fixed = []
        self._set_fixed(fixed)

        self.body = Adw.PreferencesGroup()
        self.page.add(self.body)
        self.loading = Adw.ActionRow(title=widgets.escape(loading))
        self.loading.add_prefix(Adw.Spinner())
        self.body.add(self.loading)
        # The loaded choices: a list, a search's matches, or a row per group.
        self.list = Adw.PreferencesGroup(visible=False)
        self.page.add(self.list)
        self.list_rows = []

        # A typed value goes below the list, so the selectable choices come first.
        self.other = None
        if other is not None:
            self.other = Adw.PreferencesGroup(description=widgets.escape(other[1]))
            entry = Adw.EntryRow(title=widgets.escape(other[0]), show_apply_button=True)
            entry.connect("apply", lambda row: self._typed(row.get_text()))
            entry.connect("entry-activated", lambda row: self._typed(row.get_text()))
            self.other.add(entry)
            self.page.add(self.other)

        self.task = aio.spawn(self._load(load), on_error=self._failed)
        self.connect("closed", lambda *_: self._closed())

    def _closed(self):
        self.task.cancel()
        if self.searching is not None:
            GLib.source_remove(self.searching)
            self.searching = None

    # Loading

    async def _load(self, load):
        loaded = await load()
        if loaded.fixed is not None:
            self._set_fixed(loaded.fixed)
        self.items = loaded.items
        self._done(loaded.note)
        self.search.set_sensitive(True)
        focus = self.get_focus()
        typing = self.other is not None and focus is not None and focus.is_ancestor(self.other)
        if not typing:
            # Someone typing a model ID while the list loaded keeps typing there.
            self.search.grab_focus()
        self.current_row = None
        self._show()
        if self.current_row is not None and not typing:
            self._reveal(self.current_row)

    def _reveal(self, row):
        """Scroll the current choice into view once its place settles: the dialog may
        not have its size yet, and its group opens with an animation."""
        seen = {"y": None, "frames": 0}

        def tick(widget, _clock):
            seen["frames"] += 1
            viewport = widget.get_ancestor(Gtk.Viewport)
            found, bounds = widget.compute_bounds(viewport) if viewport else (False, None)
            y = bounds.get_y() if found else None
            if y is not None and y == seen["y"] and widget.get_height() > 0:
                viewport.scroll_to(widget, None)
                return GLib.SOURCE_REMOVE
            seen["y"] = y
            return seen["frames"] < REVEAL_FRAMES

        row.add_tick_callback(tick)

    def _done(self, note):
        """Show the loaded list's note in place of the loading row."""
        self.body.remove(self.loading)
        self.body.set_description(widgets.escape(note) if note else None)
        self.body.set_visible(bool(note))

    def _failed(self, error):
        self.items = []
        self._done(aio.message(error))

    def _set_fixed(self, fixed):
        for _, row in self.fixed:
            self.top.remove(row)
        self.fixed = [
            (item, item_row(item, self.current, self._pick, self._shown)) for item in fixed
        ]
        for _, row in self.fixed:
            self.top.add(row)

    # Showing

    def _shown(self, row):
        self.current_row = row

    def _clear(self):
        for row in self.list_rows:
            self.list.remove(row)
        self.list_rows = []
        self.list.set_title("")
        self.list.set_description(None)
        self.list.set_visible(False)

    def _add(self, row):
        self.list.add(row)
        self.list_rows.append(row)
        self.list.set_visible(True)

    def _show(self):
        self._clear()
        query = self.search.get_text().strip()
        for item, row in self.fixed:
            row.set_visible(
                not query or matches(query, item.title, item.subtitle, item.value, item.group)
            )
        if not self.items:
            # The note says why, such as an engine that could not list.
            return
        groups = list(dict.fromkeys(item.group for item in self.items))
        if query:
            self.page.scroll_to_top()
            found = [
                item
                for item in self.items
                if matches(query, item.title, item.subtitle, item.value, item.group)
            ]
            for item in found[:SHOWN]:
                self._add(item_row(item, self.current, self._pick, self._shown))
            if len(found) > SHOWN:
                self.list.set_description(strings.PICKER_MORE.format(count=len(found) - SHOWN))
            elif not found and not any(row.get_visible() for _, row in self.fixed):
                self.list.set_description(strings.PICKER_NONE)
                self.list.set_visible(True)
        elif len(groups) == 1:
            if groups[0] and len(self.items) > 1:
                self.list.set_title(widgets.escape(groups[0]))
            for item in self.items:
                self._add(item_row(item, self.current, self._pick, self._shown))
        else:
            self.list.set_title(widgets.escape(self.list_title))
            for name in groups:
                members = [item for item in self.items if item.group == name]
                self._add(self._expander(name, members))

    def _expander(self, name, members):
        """A group's row, whose rows are made when it is opened first."""
        count = len(members)
        row = Adw.ExpanderRow(
            title=widgets.escape(name or strings.PICKER_OTHERS),
            subtitle=(
                strings.PICKER_COUNT_ONE if count == 1 else strings.PICKER_COUNT.format(count=count)
            ),
        )
        row.filled = False

        def fill(*_):
            if row.get_expanded() and not row.filled:
                row.filled = True
                for item in members:
                    row.add_row(item_row(item, self.current, self._pick, self._shown))

        row.connect("notify::expanded", fill)
        if any(item.value in (self.current, self.near) for item in members):
            row.set_expanded(True)
        return row

    # Searching and picking

    def _search_soon(self):
        if self.searching is not None:
            GLib.source_remove(self.searching)
        self.searching = GLib.timeout_add(SEARCH_DELAY, self._searched)

    def _searched(self):
        self.searching = None
        if self.items is not None:
            self._show()
        return GLib.SOURCE_REMOVE

    def _pick_first(self):
        """Enter in the search picks the only match."""
        query = self.search.get_text().strip()
        if not query or self.items is None:
            return
        found = [
            item
            for item in [item for item, _ in self.fixed] + self.items
            if matches(query, item.title, item.subtitle, item.value, item.group)
        ]
        if len(found) == 1:
            self._pick(found[0].value)

    def _typed(self, text):
        if text.strip():
            self._pick(text.strip())

    def _pick(self, value):
        self.close()
        if value != self.current:
            self.on_pick(value)
