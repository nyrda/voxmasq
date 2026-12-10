"""Suggest terms for a vocabulary list using the configured correction engine."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import vocabulary as vocab
from . import aio, strings, widgets
from .correction import engines_found, suggest


class SuggestDialog(Adw.Dialog):
    def __init__(self, window, store, list_name=None, on_added=None):
        self.window = window
        self.store = store
        self.on_added = on_added
        self.terms = []
        self.task = None
        super().__init__(title=strings.SUGGEST_TITLE, content_width=540, content_height=560)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.add_button = widgets.button(strings.ADD, self._save, style="suggested-action")
        self.add_button.set_sensitive(False)
        header.pack_end(self.add_button)
        view.add_top_bar(header)
        self.banner = Adw.Banner(use_markup=False)
        view.add_top_bar(self.banner)

        page = Adw.PreferencesPage()
        view.set_content(page)
        self.set_child(view)

        prompt_group = Adw.PreferencesGroup(
            description=widgets.escape(strings.SUGGEST_TOPIC_DETAIL)
        )
        page.add(prompt_group)

        default_name = (
            list_name or (store.vocabulary.default if store.vocabulary else None) or "default"
        )
        self.target = Adw.EntryRow(title=strings.SUGGEST_LIST, text=default_name)
        self.target.connect("changed", lambda *_: self._sync_buttons())
        prompt_group.add(self.target)

        self.topic = Adw.EntryRow(title=strings.SUGGEST_TOPIC)
        self.topic.connect("changed", lambda *_: self._sync_buttons())
        self.topic.connect("entry-activated", lambda *_: self._suggest())
        self.run_button = widgets.button(strings.SUGGEST_RUN, self._suggest)
        self.topic.add_suffix(self.run_button)
        prompt_group.add(self.topic)

        self.status_box = Gtk.Box(spacing=8, margin_top=10, visible=False)
        self.spinner = Adw.Spinner()
        self.status_box.append(self.spinner)
        self.status_label = widgets.caption()
        self.status_label.set_hexpand(True)
        self.status_box.append(self.status_label)
        prompt_group.add(self.status_box)

        self.results_group = Adw.PreferencesGroup(
            title=strings.SUGGEST_RESULTS,
            description=widgets.escape(strings.SUGGEST_RESULTS_DETAIL),
            visible=False,
        )
        page.add(self.results_group)
        chips_row = Adw.PreferencesRow(activatable=False, focusable=False)
        self.chips = Adw.WrapBox(child_spacing=6, line_spacing=6)
        self.chips.add_css_class("chips-row")
        chips_row.set_child(self.chips)
        self.results_group.add(chips_row)
        self.count_label = widgets.caption()
        self.count_label.set_margin_top(8)
        self.results_group.add(self.count_label)

        self.connect("closed", self._closed)
        self._sync_buttons()
        self.topic.grab_focus()

    def _engine_ready(self):
        config = self.store.config
        if config is None:
            return False, None
        engine = config.value("correction", "engine")
        found = engines_found(self.store)
        if found and not found.get(engine, True):
            return False, engine
        return True, engine

    def _show_error(self, message):
        self.banner.set_title(message or "")
        self.banner.set_revealed(bool(message))

    def _sync_buttons(self):
        busy = self.task is not None and not self.task.done()
        ready, _ = self._engine_ready()
        target = self.target.get_text().strip()
        topic = self.topic.get_text().strip()
        valid_target = True
        if target:
            try:
                vocab.validate_list_name(target)
            except ValueError:
                valid_target = False
        else:
            valid_target = False
        self.run_button.set_sensitive(not busy and ready and valid_target and bool(topic))
        self.target.set_sensitive(not busy)
        self.topic.set_sensitive(not busy)
        if not ready and not busy:
            self._show_error(strings.SUGGEST_NO_ENGINE)
        elif self.banner.get_title() == strings.SUGGEST_NO_ENGINE:
            self._show_error(None)
        count = len(self.terms)
        self.add_button.set_sensitive(not busy and valid_target and count > 0)
        if count == 1:
            self.add_button.set_label(strings.SUGGEST_ADD_ONE)
        elif count > 1:
            self.add_button.set_label(strings.SUGGEST_ADD.format(count=count))
        else:
            self.add_button.set_label(strings.ADD)

    def _render_terms(self):
        widgets.clear(self.chips)
        for term in self.terms:
            self.chips.append(
                widgets.chip(
                    term,
                    lambda t=term: self._remove_term(t),
                    strings.TERM_REMOVE.format(term=term),
                )
            )
        if not self.terms:
            self.chips.append(widgets.caption(strings.SUGGEST_NONE))
            self.count_label.set_label("")
        else:
            self.count_label.set_label(strings.SUGGEST_COUNT.format(count=len(self.terms)))
        self.results_group.set_visible(True)
        self._sync_buttons()

    def _remove_term(self, term):
        self.terms = [t for t in self.terms if t != term]
        self._render_terms()

    def _suggest(self):
        if self.task is not None and not self.task.done():
            return
        target = self.target.get_text().strip()
        topic = self.topic.get_text().strip()
        if not target or not topic:
            return
        try:
            vocab.validate_list_name(target)
        except ValueError as error:
            self._show_error(aio.message(error))
            return
        ready, engine = self._engine_ready()
        if not ready:
            self._show_error(strings.SUGGEST_NO_ENGINE)
            return
        self._show_error(None)
        name = strings.ENGINE_NAMES.get(engine, engine)
        self.status_label.set_label(strings.SUGGEST_RUNNING.format(engine=name))
        self.status_box.set_visible(True)
        existing = (
            self.store.vocabulary.lists.get(target, []) if self.store.vocabulary is not None else []
        )
        room = vocab.MAX_TERMS_PER_LIST - len(existing)
        if room <= 0:
            self._show_error(
                strings.SUGGEST_LIST_FULL.format(name=target, limit=vocab.MAX_TERMS_PER_LIST)
            )
            return
        count = min(40, room)

        async def run():
            try:
                found = await suggest(self.store, topic, existing=existing, count=count)
            except (ValueError, RuntimeError, OSError) as error:
                self._show_error(strings.SUGGEST_FAILED.format(error=aio.message(error)))
                return
            finally:
                self.task = None
                self.status_box.set_visible(False)
                self._sync_buttons()
            self.terms = list(found)
            self._render_terms()

        self.task = aio.spawn(run(), on_error=lambda e: self._show_error(aio.message(e)))
        self._sync_buttons()

    def _save(self):
        target = self.target.get_text().strip()
        if not target or not self.terms:
            return
        self.add_button.set_sensitive(False)
        terms = list(self.terms)

        async def run():
            await self.store.write(
                vocab.set_terms, self.store.vocabulary_path, add=terms, list_name=target
            )
            if self.on_added:
                self.on_added(target)
            self.window.toast(strings.SUGGEST_ADDED.format(count=len(terms), name=target))
            self.close()

        aio.spawn(
            run(),
            on_error=lambda e: (self._show_error(aio.message(e)), self._sync_buttons()),
        )

    def _closed(self, *_):
        if self.task is not None and not self.task.done():
            self.task.cancel()
