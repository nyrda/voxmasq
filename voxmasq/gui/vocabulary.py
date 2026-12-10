"""Vocabulary: named term lists (stored in terms/*.txt) and global replacements
(stored in vocabulary.toml). Writes go through `voxmasq.vocabulary`, as the CLI's do,
so files keep their comments and layout. "Suggest…" asks the correction engine for
domain terms; "Teach…" runs the daemon's guided training in a dialog.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

from .. import vocabulary as vocab
from . import aio, strings, widgets
from .suggest import SuggestDialog
from .teach import TeachDialog


class VocabularyPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.selected_list = None
        self.list_names = []
        self.shown_model = None
        self.shown_selected = None
        self.shown_terms = None
        self.shown_replacements = None
        self._updating_combo = False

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
        header_buttons = Gtk.Box(spacing=6)
        self.suggest_button = widgets.button(strings.TERM_SUGGEST, self._suggest, style="flat")
        header_buttons.append(self.suggest_button)
        self.new_list_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.new_list_button.set_child(
            Adw.ButtonContent(icon_name="list-add-symbolic", label=strings.TERM_LIST_NEW)
        )
        self.new_list_button.add_css_class("flat")
        self.new_list_button.connect("clicked", lambda *_: self._new_list())
        header_buttons.append(self.new_list_button)
        terms.set_header_suffix(header_buttons)
        self.add(terms)

        self.list_row = Adw.ComboRow(title=strings.TERM_LIST)
        self.list_row.connect("notify::selected", self._list_selected)
        self.menu_button = Gtk.MenuButton(
            icon_name="view-more-symbolic",
            valign=Gtk.Align.CENTER,
            tooltip_text=strings.TERM_LIST_ACTIONS,
        )
        self.menu_button.add_css_class("flat")
        self.list_row.add_suffix(self.menu_button)
        self.list_row.set_visible(False)
        terms.add(self.list_row)

        actions = Gio.SimpleActionGroup()
        for action_name, handler in (
            ("default", self._set_default),
            ("rename", self._rename_list),
            ("open", self._open_list_file),
            ("delete", self._delete_list),
        ):
            action = Gio.SimpleAction.new(action_name, None)
            action.connect("activate", lambda *_, fn=handler: fn())
            actions.add_action(action)
        self.insert_action_group("termlist", actions)
        self._actions = actions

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

    def _select(self, name):
        self.selected_list = name
        self.shown_terms = None
        self.update(self.store)

    def _list_selected(self, *_):
        if self._updating_combo:
            return
        index = self.list_row.get_selected()
        if 0 <= index < len(self.list_names):
            self.selected_list = self.list_names[index]
            self.shown_terms = None
            self._update_selected(self.store, sync_combo=False)

    def _rebuild_menu(self, is_default):
        menu = Gio.Menu()
        if not is_default:
            menu.append(strings.TERM_LIST_SET_DEFAULT, "termlist.default")
        menu.append(strings.TERM_LIST_RENAME, "termlist.rename")
        menu.append(strings.OPEN_FILE, "termlist.open")
        menu.append(strings.TERM_LIST_DELETE, "termlist.delete")
        self.menu_button.set_menu_model(menu)

    def _prompt_list_name(self, title, body, initial, confirm_label, on_confirm):
        dialog = Adw.AlertDialog(heading=title, body=body)
        entry = Gtk.Entry(text=initial, placeholder_text=strings.TERM_LIST_NAME)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", strings.CANCEL)
        dialog.add_response("confirm", confirm_label)
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("confirm")
        entry.set_activates_default(True)

        def respond(_, response):
            if response != "confirm":
                return
            name = entry.get_text().strip()
            try:
                vocab.validate_list_name(name)
            except ValueError as error:
                self.window.toast(aio.message(error))
                return
            on_confirm(name)

        dialog.connect("response", respond)
        dialog.present(self.window)
        entry.grab_focus()

    def _new_list(self):
        def create(name):
            self._write(
                vocab.create_list,
                self.store.vocabulary_path,
                name,
                done=lambda: (
                    self._select(name),
                    self.window.toast(strings.TERM_LIST_CREATED.format(name=name)),
                ),
            )

        self._prompt_list_name(
            strings.TERM_LIST_NEW_TITLE,
            strings.TERM_LIST_NEW_BODY,
            "",
            strings.TERM_LIST_CREATE,
            create,
        )

    def _rename_list(self):
        old = self.selected_list
        if not old:
            return

        def rename(new):
            if new == old:
                return
            self._write(
                vocab.rename_list,
                self.store.vocabulary_path,
                old,
                new,
                done=lambda: (
                    self._select(new),
                    self.window.toast(strings.TERM_LIST_RENAMED.format(name=new)),
                ),
            )

        self._prompt_list_name(
            strings.TERM_LIST_RENAME_TITLE.format(name=old),
            strings.TERM_LIST_NEW_BODY,
            old,
            strings.SAVE,
            rename,
        )

    def _set_default(self):
        name = self.selected_list
        if not name:
            return
        self._write(
            vocab.set_default,
            self.store.vocabulary_path,
            name,
            done=lambda: self.window.toast(strings.TERM_LIST_DEFAULT_SET.format(name=name)),
        )

    def _open_list_file(self):
        if not self.selected_list:
            return
        widgets.launch_file(self, vocab.list_path(self.store.vocabulary_path, self.selected_list))

    def _delete_list(self):
        name = self.selected_list
        if not name or self.store.vocabulary is None:
            return
        count = len(self.store.vocabulary.lists.get(name, []))
        body = (
            strings.TERM_LIST_DELETE_BODY.format(name=name, count=count)
            if count
            else strings.TERM_LIST_DELETE_EMPTY.format(name=name)
        )
        dialog = Adw.AlertDialog(
            heading=strings.TERM_LIST_DELETE_HEADING.format(name=name), body=body
        )
        dialog.add_response("cancel", strings.CANCEL)
        dialog.add_response("delete", strings.DELETE)
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response != "delete":
                return
            self._write(
                vocab.delete_list,
                self.store.vocabulary_path,
                name,
                done=lambda: (
                    self._select(None),
                    self.window.toast(strings.TERM_LIST_DELETED.format(name=name)),
                ),
            )

        dialog.connect("response", respond)
        dialog.present(self.window)

    def _suggest(self):
        SuggestDialog(
            self.window,
            self.store,
            list_name=self.selected_list,
            on_added=self._select,
        ).present(self.window)

    def _add_term(self):
        term = self.term.get_text().strip()
        if not term:
            return
        try:
            vocab.validate_terms([term])
        except ValueError as error:
            self.window.toast(aio.message(error))
            return
        target = self.selected_list
        self._write(
            vocab.set_terms,
            self.store.vocabulary_path,
            add=[term],
            list_name=target,
            done=lambda: self.term.set_text(""),
        )

    def _remove_term(self, term):
        self._write(
            vocab.set_terms,
            self.store.vocabulary_path,
            remove=[term],
            list_name=self.selected_list,
        )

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
        mappings = self.store.vocabulary.replacements if self.store.vocabulary else {}
        if not text.strip():
            self.result.set_visible(False)
            return
        replaced = vocab.replace(text, mappings)
        self.result.set_label(replaced if replaced != text else strings.VOCABULARY_TEST_SAME)
        self.result.set_visible(True)

    # Updates

    def _update_selected(self, store, *, sync_combo=True):
        loaded = store.vocabulary
        lists = loaded.lists if loaded is not None else {}
        default = loaded.default if loaded is not None else None
        selected_state = (self.selected_list, default)
        if selected_state != self.shown_selected:
            self.shown_selected = selected_state
            if self.list_names and self.selected_list in self.list_names:
                if sync_combo:
                    index = self.list_names.index(self.selected_list)
                    if self.list_row.get_selected() != index:
                        self._updating_combo = True
                        try:
                            self.list_row.set_selected(index)
                        finally:
                            self._updating_combo = False
                is_default = self.selected_list == default
                subtitle = (
                    strings.TERM_LIST_DEFAULT_DETAIL
                    if is_default
                    else strings.TERM_LIST_EXTRA_DETAIL.format(name=self.selected_list)
                )
                self.list_row.set_subtitle(widgets.escape(subtitle))
                self._rebuild_menu(is_default)

        terms = lists.get(self.selected_list, []) if self.selected_list else []
        terms_key = (self.selected_list, tuple(terms))
        if terms_key != self.shown_terms:
            self.shown_terms = terms_key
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

    def update(self, store):
        self.error.set_visible(store.vocabulary_error is not None)
        if store.vocabulary_error:
            self.error_row.set_title(
                widgets.escape(strings.VOCABULARY_UNREADABLE.format(error=store.vocabulary_error))
            )
        loaded = store.vocabulary
        editable = loaded is not None
        for widget in (
            self.term,
            self.heard,
            self.written,
            self.new_list_button,
            self.suggest_button,
        ):
            widget.set_sensitive(editable)

        lists = loaded.lists if loaded is not None else {}
        default = loaded.default if loaded is not None else None
        ordered = ([default] if default in lists else []) + [
            name for name in lists if name != default
        ]
        if self.selected_list not in lists:
            self.selected_list = ordered[0] if ordered else None

        model_state = (tuple(ordered), default)
        if model_state != self.shown_model:
            self.shown_model = model_state
            self.list_names = ordered
            self.list_row.set_visible(bool(ordered))
            if ordered:
                labels = [
                    strings.TERM_LIST_DEFAULT.format(name=name) if name == default else name
                    for name in ordered
                ]
                self._updating_combo = True
                try:
                    self.list_row.set_model(Gtk.StringList.new(labels))
                    self.list_row.set_selected(ordered.index(self.selected_list))
                finally:
                    self._updating_combo = False

        self._update_selected(store)

        mappings = loaded.replacements if loaded is not None else {}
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
