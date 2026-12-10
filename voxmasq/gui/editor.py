"""The instruction editor: one table of instructions.toml, in a dialog.

The dialog edits a copy. Save checks it with the checks the daemon runs on the
whole file and writes the table only when the instructions would load; otherwise
the error shows above the fields and follows the edits until it is fixed. Fields the editor does not show, such as
key timing, stay as the file has them.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import configure
from . import aio, strings, widgets
from .output import ShortcutDialog, label
from .ownkey import OwnKeyDialog, key_status

# The fields the editor shows; the rest of a table is kept as it is.
EDITED = {
    "say",
    "at",
    "prompt",
    "insert",
    "paste_shortcut",
    "before",
    "after",
    "always",
    "stream",
    "discard",
    "terms",
}


class KeysRow:
    """Keys before or after the text: a common one, or Keymasq controls typed out."""

    CUSTOM = "custom"

    def __init__(self, group, title, value, on_change):
        self.values = [*strings.KEY_PRESETS, self.CUSTOM]
        labels = [*strings.KEY_PRESETS.values(), strings.KEY_CUSTOM]
        self.combo = Adw.ComboRow(title=widgets.escape(title), model=Gtk.StringList.new(labels))
        custom = value not in strings.KEY_PRESETS
        self.combo.set_selected(self.values.index(self.CUSTOM if custom else value))
        self.entry = Adw.EntryRow(title=widgets.escape(strings.KEY_CONTROLS))
        self.entry.set_text(value if custom else "")
        self.entry.set_visible(custom)
        self.combo.connect("notify::selected", lambda *_: self._picked(on_change))
        self.entry.connect("changed", lambda *_: on_change())
        group.add(self.combo)
        group.add(self.entry)

    def _picked(self, on_change):
        custom = self.values[self.combo.get_selected()] == self.CUSTOM
        self.entry.set_visible(custom)
        if custom:
            self.entry.grab_focus()
        on_change()

    def value(self):
        chosen = self.values[self.combo.get_selected()]
        return self.entry.get_text() if chosen == self.CUSTOM else chosen

    def set_sensitive(self, sensitive):
        self.combo.set_sensitive(sensitive)
        self.entry.set_sensitive(sensitive)


class InstructionEditor(Adw.Dialog):
    def __init__(self, window, store, name=None):
        self.window, self.store, self.old = window, store, name
        self.original = dict(store.config.instructions.get(name, {})) if name else {}
        # The table as it was read, so a change made meanwhile is not overwritten.
        self.base = store.config.instructions.get(name) if name else None
        self.extra = {k: v for k, v in self.original.items() if k not in EDITED}
        self.ready = False
        self.edited = False
        super().__init__(title=name or strings.EDITOR_NEW, content_width=580, content_height=720)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.save = widgets.button(strings.SAVE, self._save, style="suggested-action")
        header.pack_end(self.save)
        view.add_top_bar(header)
        self.banner = Adw.Banner(use_markup=False)
        view.add_top_bar(self.banner)
        page = Adw.PreferencesPage()
        view.set_content(page)
        self.set_child(view)

        names = Adw.PreferencesGroup()
        page.add(names)
        self.name = Adw.EntryRow(title=strings.EDITOR_NAME, text=name or "")
        self.name.connect("changed", lambda *_: self._changed())
        names.add(self.name)

        self.say = Adw.PreferencesGroup(
            title=strings.EDITOR_SAY, description=widgets.escape(strings.EDITOR_SAY_DETAIL)
        )
        page.add(self.say)
        self.phrases = []
        add = Gtk.Button(icon_name="list-add-symbolic", valign=Gtk.Align.CENTER)
        add.add_css_class("flat")
        add.set_tooltip_text(strings.EDITOR_ADD_PHRASE)
        add.connect("clicked", lambda *_: self._add_phrase("", focus=True))
        self.say.set_header_suffix(add)
        for phrase in self.original.get("say", []):
            self._add_phrase(phrase)
        if not self.phrases:
            self._add_phrase("")
        self.at = widgets.ToggleRow(
            strings.EDITOR_AT,
            {"start": strings.EDITOR_AT_START, "end": strings.EDITOR_AT_END},
            lambda _: self._changed(),
        )
        self.at.set_value(self.original.get("at", "start"))
        self.say.add(self.at)

        self.change = Adw.PreferencesGroup(
            title=strings.EDITOR_PROMPT, description=widgets.escape(strings.EDITOR_PROMPT_DETAIL)
        )
        page.add(self.change)
        scrolled = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            min_content_height=96,
            max_content_height=200,
            propagate_natural_height=True,
        )
        scrolled.add_css_class("card")
        self.prompt = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        self.prompt.add_css_class("prompt-view")
        for side, margin in (("top", 10), ("bottom", 10), ("left", 12), ("right", 12)):
            getattr(self.prompt, f"set_{side}_margin")(margin)
        self.prompt.get_buffer().set_text(self.original.get("prompt", ""))
        self.prompt.get_buffer().connect("changed", lambda *_: self._changed())
        scrolled.set_child(self.prompt)
        self.change.add(scrolled)

        self.delivery = Adw.PreferencesGroup(title=strings.EDITOR_DELIVERY)
        page.add(self.delivery)
        self.insert = widgets.ToggleRow(
            strings.EDITOR_INSERT, strings.EDITOR_INSERTS, lambda _: self._changed()
        )
        self.insert.set_value(self.original.get("insert", ""))
        self.delivery.add(self.insert)
        # The instruction's own paste shortcut, or "" for the one in Output. It shows
        # while the dictation pastes, and while one is set: another instruction can
        # choose pasting and this one's shortcut applies then too.
        self.paste_shortcut = self.original.get("paste_shortcut", "")
        self.paste = Adw.ActionRow(title=strings.PASTE_SHORTCUT)
        self.paste_key = widgets.key_label("")
        self.paste_key.set_valign(Gtk.Align.CENTER)
        self.paste.add_suffix(self.paste_key)
        self.paste_reset = Gtk.Button(icon_name="edit-undo-symbolic", valign=Gtk.Align.CENTER)
        self.paste_reset.add_css_class("flat")
        self.paste_reset.set_tooltip_text(strings.EDITOR_PASTE_RESET)
        self.paste_reset.connect("clicked", lambda *_: self._set_paste_shortcut(""))
        self.paste.add_suffix(self.paste_reset)
        self.paste.add_suffix(widgets.button(strings.CHANGE, self._ask_paste_shortcut))
        self.delivery.add(self.paste)
        self.before = KeysRow(
            self.delivery, strings.EDITOR_BEFORE, self.original.get("before", ""), self._changed
        )
        self.after = KeysRow(
            self.delivery, strings.EDITOR_AFTER, self.original.get("after", ""), self._changed
        )

        self.terms_group = Adw.PreferencesGroup(
            title=strings.EDITOR_TERMS, description=widgets.escape(strings.EDITOR_TERMS_DETAIL)
        )
        page.add(self.terms_group)
        available_lists = list((store.vocabulary.lists if store.vocabulary else {}).keys())
        attached = list(self.original.get("terms", []))
        term_choices = list(dict.fromkeys([*available_lists, *attached]))
        self.term_toggles = {}
        terms_row = Adw.PreferencesRow(activatable=False, focusable=False)
        terms_box = Adw.WrapBox(child_spacing=6, line_spacing=6)
        terms_box.add_css_class("chips-row")
        for list_name in term_choices:
            toggle = Gtk.ToggleButton(label=list_name, active=list_name in attached)
            toggle.add_css_class("pill")
            toggle.connect("toggled", lambda *_: self._changed())
            self.term_toggles[list_name] = toggle
            terms_box.append(toggle)
        if not term_choices:
            terms_box.append(widgets.caption(strings.EDITOR_TERMS_NONE))
        terms_row.set_child(terms_box)
        self.terms_group.add(terms_row)

        flags = Adw.PreferencesGroup()
        page.add(flags)
        self.always = widgets.switch_row(
            strings.EDITOR_ALWAYS, lambda _: self._changed(), strings.EDITOR_ALWAYS_DETAIL
        )
        self.always.set_value(self.original.get("always", False))
        self.wait = widgets.switch_row(
            strings.EDITOR_WAIT, lambda _: self._changed(), strings.EDITOR_WAIT_DETAIL
        )
        self.wait.set_value(self.original.get("stream", True) is False)
        self.discard = widgets.switch_row(
            strings.EDITOR_DISCARD, lambda _: self._changed(), strings.EDITOR_DISCARD_DETAIL
        )
        self.discard.set_value(self.original.get("discard", False))
        for row in (self.always, self.wait, self.discard):
            flags.add(row)

        own = Adw.PreferencesGroup(title=strings.OWN_KEY)
        page.add(own)
        self.own = Adw.ActionRow(title=strings.OWN_KEY_ROW)
        self.own_button = widgets.button(strings.OWN_KEY_CREATE, self._own_key)
        self.own.add_suffix(self.own_button)
        own.add(self.own)

        more = Adw.PreferencesGroup()
        page.add(more)
        file_row = Adw.ActionRow(
            title=strings.EDITOR_FILE, subtitle=widgets.escape(strings.EDITOR_FILE_DETAIL)
        )
        file_row.add_suffix(
            widgets.button(
                strings.OPEN_FILE, lambda: widgets.launch_file(self, store.instructions_path)
            )
        )
        more.add(file_row)
        if name:
            delete = widgets.button(strings.EDITOR_DELETE, self._delete, style="destructive-action")
            delete.set_halign(Gtk.Align.CENTER)
            delete.set_margin_top(12)
            more.add(delete)

        self.ready = True
        self._changed()
        store.listen(self._update_key)
        self._update_key(store)

    # Phrases

    def _add_phrase(self, text, focus=False):
        row = Adw.EntryRow(title=strings.EDITOR_PHRASE, text=text)
        row.connect("changed", lambda *_: self._changed())
        remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
        remove.add_css_class("flat")
        remove.set_tooltip_text(strings.EDITOR_REMOVE_PHRASE)
        remove.connect("clicked", lambda *_: self._remove_phrase(row))
        row.add_suffix(remove)
        self.phrases.append(row)
        # Phrases come before "Said at the".
        if hasattr(self, "at"):
            self.say.remove(self.at)
            self.say.add(row)
            self.say.add(self.at)
        else:
            self.say.add(row)
        if focus:
            row.grab_focus()
        self._changed()

    def _remove_phrase(self, row):
        self.phrases.remove(row)
        self.say.remove(row)
        self._changed()

    # The entry

    def entry(self):
        """The table as the fields say, with the fields the editor does not show."""
        entry = dict(self.extra)
        phrases = [row.get_text().strip() for row in self.phrases if row.get_text().strip()]
        if phrases:
            entry["say"] = phrases
        buffer = self.prompt.get_buffer()
        prompt = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip()
        at = "start" if prompt else self.at.value()
        if at == "end" or "at" in self.original:
            entry["at"] = at
        if self.discard.get_active():
            entry["discard"] = True
            return entry
        if prompt:
            # Unchanged, the prompt keeps the line breaks it was written with.
            original = self.original.get("prompt", "")
            entry["prompt"] = original if original.strip() == prompt else prompt
            if self.wait.get_active():
                entry["stream"] = False
        for key, value in (
            ("insert", self.insert.value()),
            ("paste_shortcut", self.paste_shortcut),
            ("before", self.before.value()),
            ("after", self.after.value()),
        ):
            if value:
                entry[key] = value
        active_terms = {name for name, btn in self.term_toggles.items() if btn.get_active()}
        original_terms = [name for name in self.original.get("terms", []) if name in active_terms]
        added_terms = [
            name
            for name in self.term_toggles
            if name in active_terms and name not in original_terms
        ]
        chosen_terms = [*original_terms, *added_terms]
        if chosen_terms:
            entry["terms"] = chosen_terms
        if self.always.get_active():
            entry["always"] = True
        # A default the table states, with any comment on its line, stays while the
        # field still says the same.
        for key, default in (("always", False), ("stream", True), ("discard", False)):
            if self.original.get(key) is default and key not in entry:
                entry[key] = default
        if "prompt" not in entry or entry.get("discard"):
            entry.pop("stream", None)
        return entry

    def _changed(self):
        if not self.ready:
            return
        name = self.name.get_text().strip()
        entry = self.entry()
        discard = self.discard.get_active()
        prompt = "prompt" in entry or (discard and self._has_prompt())
        self.at.set_sensitive(not prompt)
        self.at.set_subtitle(strings.EDITOR_AT_PROMPT if prompt else "")
        if prompt:
            self.at.set_value("start")
        self.change.set_sensitive(not discard)
        self.delivery.set_sensitive(not discard)
        self.terms_group.set_sensitive(not discard)
        self.always.set_sensitive(not discard)
        self.wait.set_sensitive(not discard and "prompt" in entry)
        changed = name != (self.old or "") or entry != self.original
        self.edited = changed
        self.save.set_sensitive(changed)
        # An error shows once Save was pressed, then follows the edits until fixed,
        # so it does not move the fields while a new instruction is filled in.
        if self.banner.get_revealed():
            self._show_error(self._error(name, entry))
        self._update_key(self.store)

    def _error(self, name, entry):
        """Why the instructions would not load with this one, as the daemon checks them."""
        if self.store.config is None:
            return strings.INSTRUCTION_UNREADABLE
        try:
            configure.with_instruction(self.store.config.instructions, name, entry, self.old)
        except ValueError as problem:
            return aio.message(problem)
        return None

    def _show_error(self, error):
        self.banner.set_title(error or "")
        self.banner.set_revealed(bool(error))

    def _has_prompt(self):
        buffer = self.prompt.get_buffer()
        return bool(buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip())

    # Paste shortcut

    def _ask_paste_shortcut(self):
        current = self.paste_shortcut or self._default_paste_shortcut() or "ctrl+v"
        ShortcutDialog(current, self._set_paste_shortcut).present(self.window)

    def _set_paste_shortcut(self, value):
        self.paste_shortcut = value
        self._changed()

    def _default_paste_shortcut(self):
        config = self.store.config
        return config.paste_shortcut if config is not None else None

    def _update_paste(self, store):
        config = store.config
        insert = self.insert.value() or (config.insert if config is not None else "")
        self.paste.set_visible(insert == "paste" or bool(self.paste_shortcut))
        default = self._default_paste_shortcut()
        shown = self.paste_shortcut or default
        self.paste_key.set_label(label(shown) if shown else "")
        if self.paste_shortcut:
            self.paste.set_subtitle(strings.EDITOR_PASTE_OWN)
        else:
            self.paste.set_subtitle(strings.EDITOR_PASTE_DEFAULT)
        self.paste_reset.set_visible(bool(self.paste_shortcut))

    # Own key

    def _update_key(self, store):
        for row in (self.at, self.insert):
            row.set_narrow(getattr(self.window, "narrow", False))
        self._update_paste(store)
        saved = self.old is not None and self.name.get_text().strip() == self.old
        if not saved:
            self.own.set_subtitle(strings.OWN_KEY_UNSAVED)
            self.own_button.set_sensitive(False)
            return
        subtitle, ours = key_status(store, self.old)
        self.own.set_subtitle(widgets.escape(subtitle))
        self.own_button.set_label(strings.OWN_KEY_EDIT if ours else strings.OWN_KEY_CREATE)
        # A discard is only said, so no key can choose it.
        self.own_button.set_sensitive(not self.original.get("discard"))

    def _own_key(self):
        OwnKeyDialog(self.window, self.store, self.old).present(self.window)

    # Saving

    def _save(self):
        name = self.name.get_text().strip()
        entry = self.entry()
        if error := self._error(name, entry):
            self._show_error(error)
            return
        self.save.set_sensitive(False)
        path = self.store.instructions_path

        async def run():
            note = None
            if self.old and name != self.old:
                note = await self.store.write(
                    configure.rename_instruction, path, self.old, name, entry, self.base
                )
            else:
                await self.store.write(
                    configure.save_instruction, path, name, entry, base=self.base
                )
            self.window.toast(strings.EDITOR_SAVED.format(name=name))
            if note:
                self.window.toast(strings.EDITOR_KEY_STAYED.format(error=note))
            self.close()

        aio.spawn(run(), on_error=self._failed)

    def _failed(self, error):
        self._show_error(aio.message(error))
        self.save.set_sensitive(self.edited)

    def _delete(self):
        dialog = Adw.AlertDialog(
            heading=strings.EDITOR_DELETE_HEADING.format(name=self.old),
            body=strings.EDITOR_DELETE_KEY_BODY
            if key_status(self.store, self.old)[1]
            else strings.EDITOR_DELETE_BODY,
        )
        dialog.add_response("cancel", strings.CANCEL)
        dialog.add_response("delete", strings.DELETE)
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response != "delete":
                return

            async def run():
                await self.store.write(
                    configure.remove_instruction, self.store.instructions_path, self.old, self.base
                )
                self.window.toast(strings.EDITOR_DELETED.format(name=self.old))
                self.close()

            aio.spawn(run(), on_error=self._failed)

        dialog.connect("response", respond)
        dialog.present(self.window)
