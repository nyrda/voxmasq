"""Vocabulary: terms, which are spelling hints, and replacements, which always
rewrite a phrase. Writes go through `voxmasq.vocabulary`, as the CLI's do, so
vocabulary.toml keeps its comments and layout. "Teach a word" runs the daemon's
guided training in a dialog.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import vocabulary as vocab
from . import aio, strings, widgets
from .teach import TeachDialog


class VocabularyPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.shown_terms = None
        self.shown_replacements = None

        self.error = Adw.PreferencesGroup()
        self.error_row = Adw.ActionRow()
        self.error_row.add_css_class("error")
        self.error_row.add_suffix(
            widgets.button(
                strings.OPEN_FILE, lambda: widgets.launch_file(self, store.vocabulary_path)
            )
        )
        self.error.add(self.error_row)
        self.add(self.error)

        terms = Adw.PreferencesGroup(title=strings.TERMS, description=strings.TERMS_DETAIL)
        self.add(terms)
        chips = Adw.PreferencesRow(activatable=False, focusable=False)
        self.chips = Adw.WrapBox(child_spacing=6, line_spacing=6)
        self.chips.add_css_class("chips-row")
        chips.set_child(self.chips)
        terms.add(chips)
        self.term = Adw.EntryRow(title=strings.TERM_ADD, show_apply_button=True)
        self.term.connect("apply", lambda *_: self._add_term())
        self.term.connect("entry-activated", lambda *_: self._add_term())
        terms.add(self.term)

        self.replacements = Adw.PreferencesGroup(
            title=strings.REPLACEMENTS, description=strings.REPLACEMENTS_DETAIL
        )
        self.add(self.replacements)
        self.rows = []
        self.heard = Adw.EntryRow(title=strings.REPLACEMENT_HEARD)
        self.written = Adw.EntryRow(title=strings.REPLACEMENT_WRITTEN)
        self.add_button = widgets.button(strings.ADD, self._add_replacement)
        self.written.add_suffix(self.add_button)
        self.heard.connect("entry-activated", lambda *_: self.written.grab_focus())
        self.written.connect("entry-activated", lambda *_: self._add_replacement())
        for entry in (self.heard, self.written):
            entry.connect("changed", lambda *_: self._check_replacement())
        self.replacements.add(self.heard)
        self.replacements.add(self.written)
        self._check_replacement()

        teach = Adw.PreferencesGroup()
        self.add(teach)
        self.teach = Adw.ActionRow(title=strings.TEACH_ROW)
        self.teach_button = widgets.button(strings.TEACH_BUTTON, self._teach)
        self.teach.add_suffix(self.teach_button)
        teach.add(self.teach)

        test = Adw.PreferencesGroup(title=strings.VOCABULARY_TEST)
        self.add(test)
        self.test = Adw.EntryRow(title=strings.VOCABULARY_TEST_FIELD)
        self.test.connect("changed", lambda *_: self._test())
        test.add(self.test)
        self.result = widgets.caption("", ("final-text",))
        self.result.set_selectable(True)
        self.result.set_margin_top(10)
        self.result.set_visible(False)
        test.add(self.result)
        store.listen(self.update)

    # Changes

    def _write(self, function, *args, done=None, **kwargs):
        async def run():
            await self.store.write(function, *args, **kwargs)
            if done:
                done()

        aio.spawn(run(), on_error=lambda e: self.window.toast(aio.message(e)))

    def _add_term(self):
        term = self.term.get_text().strip()
        if not term:
            return
        try:
            vocab.validate_terms([term])
        except ValueError as error:
            self.window.toast(aio.message(error))
            return
        self._write(
            vocab.set_terms,
            self.store.vocabulary_path,
            add=[term],
            done=lambda: self.term.set_text(""),
        )

    def _remove_term(self, term):
        self._write(vocab.set_terms, self.store.vocabulary_path, remove=[term])

    def _check_replacement(self):
        source, target = self.heard.get_text().strip(), self.written.get_text().strip()
        valid = bool(source and target)
        if valid:
            try:
                vocab.validate({source: target})
            except ValueError:
                valid = False
        self.add_button.set_sensitive(valid)

    def _add_replacement(self):
        source, target = self.heard.get_text().strip(), self.written.get_text().strip()
        if not (source and target):
            return

        def done():
            self.heard.set_text("")
            self.written.set_text("")
            self.heard.grab_focus()

        self._write(vocab.update, self.store.vocabulary_path, {source: target}, done=done)

    def _remove_replacement(self, source):
        self._write(vocab.update, self.store.vocabulary_path, remove=source)

    def _teach(self):
        TeachDialog(self.window, self.store).present(self.window)

    def _test(self):
        text = self.test.get_text()
        mappings = (self.store.vocabulary or ({}, []))[0]
        if not text.strip():
            self.result.set_visible(False)
            return
        replaced = vocab.replace(text, mappings)
        self.result.set_label(replaced if replaced != text else strings.VOCABULARY_TEST_SAME)
        self.result.set_visible(True)

    # Updates

    def update(self, store):
        self.error.set_visible(store.vocabulary_error is not None)
        if store.vocabulary_error:
            self.error_row.set_title(
                widgets.escape(strings.VOCABULARY_UNREADABLE.format(error=store.vocabulary_error))
            )
        mappings, terms = store.vocabulary or ({}, [])
        editable = store.vocabulary is not None
        for widget in (self.term, self.heard, self.written):
            widget.set_sensitive(editable)
        if terms != self.shown_terms:
            self.shown_terms = list(terms)
            widgets.clear(self.chips)
            for term in terms:
                self.chips.append(
                    widgets.chip(
                        term,
                        lambda t=term: self._remove_term(t),
                        strings.TERM_REMOVE.format(term=term),
                    )
                )
            if not terms:
                self.chips.append(widgets.caption(strings.TERMS_NONE))
        if mappings != self.shown_replacements:
            self.shown_replacements = dict(mappings)
            for row in self.rows:
                self.replacements.remove(row)
            self.rows = []
            for source, target in mappings.items():
                row = Adw.ActionRow(
                    title=widgets.escape(strings.REPLACEMENT.format(source=source, target=target))
                )
                remove_label = strings.REPLACEMENT_REMOVE.format(source=source, target=target)
                remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
                remove.add_css_class("flat")
                remove.set_tooltip_text(remove_label)
                remove.update_property([Gtk.AccessibleProperty.LABEL], [remove_label])
                remove.connect("clicked", lambda *_, s=source: self._remove_replacement(s))
                row.add_suffix(remove)
                self.rows.append(row)
            if not mappings:
                self.rows.append(Adw.ActionRow(title=strings.REPLACEMENTS_NONE))
                self.rows[0].add_css_class("dim-label")
            # Above the fields that add one.
            self.replacements.remove(self.heard)
            self.replacements.remove(self.written)
            for row in [*self.rows, self.heard, self.written]:
                self.replacements.add(row)
        running = store.daemon == "running"
        self.teach_button.set_sensitive(running and editable)
        self.teach.set_subtitle(
            widgets.escape(strings.TEACH_ROW_DETAIL if running else strings.NOT_RUNNING_HINT)
        )
        self._test()
