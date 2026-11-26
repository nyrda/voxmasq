"""An instruction's own key: a Keymasq superkey that dictates with the instruction
applied while held, as `voxmasq instructions key` makes it.

The superkey runs `voxmasq start --with NAME` on press and `voxmasq stop --wait`
on release. A pressed input can be bound to it in the Voxmasq profile, through
the same capture as push-to-talk; a profile or superkey changed in Keymasq is
left alone.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import configure, keymasq
from ..instructions import SLOT
from . import aio, strings, widgets
from .pushtotalk import Capture


def slot_names(entry):
    """The slots an instruction's prompt refers to, in order."""
    return list(dict.fromkeys(slot[1:-1] for slot in SLOT.findall(entry.get("prompt", ""))))


def key_status(store, name):
    """The own key of instruction `name`, as (subtitle, Voxmasq's key or None)."""
    keys = store.instruction_keys.get(name, [])
    ours = next((key for key in keys if key.ours), None)
    key = ours or (keys[0] if keys else None)
    if key is None:
        return strings.OWN_KEY_NONE, None
    held = [b.input.title for b in key.bindings if b.enabled]
    if ours is None:
        return strings.OWN_KEY_THEIRS.format(superkey=key.superkey), None
    if held:
        return strings.OWN_KEY_BOUND.format(key=held[0]), ours
    return strings.OWN_KEY_UNBOUND, ours


class OwnKeyDialog(Adw.Dialog):
    def __init__(self, window, store, name):
        super().__init__(title=strings.OWN_KEY_TITLE, content_width=460)
        self.window, self.store, self.name = window, store, name
        self.pressed = None
        self.correction = False
        _, self.ours = key_status(store, name)
        entry = store.config.instructions.get(name, {})
        superkey = keymasq.instruction_superkey_name(name)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.save = widgets.button(
            strings.SAVE if self.ours else strings.OWN_KEY_SAVE,
            self._save,
            style="suggested-action",
        )
        header.pack_end(self.save)
        view.add_top_bar(header)
        page = Adw.PreferencesPage()
        intro = Adw.PreferencesGroup(
            description=widgets.escape(strings.OWN_KEY_INTRO.format(superkey=superkey, name=name))
        )
        page.add(intro)

        self.slots = {}
        names = slot_names(entry)
        if names:
            values = Adw.PreferencesGroup(
                title=strings.OWN_KEY_VALUES, description=strings.OWN_KEY_VALUES_DETAIL
            )
            for slot in names:
                row = Adw.EntryRow(title=widgets.escape(slot))
                row.set_text((self.ours.slots if self.ours else {}).get(slot, ""))
                row.connect("changed", lambda *_: self._check())
                values.add(row)
                self.slots[slot] = row
            page.add(values)

        press = Adw.PreferencesGroup(
            title=strings.OWN_KEY_PRESS, description=strings.OWN_KEY_PRESS_DETAIL
        )
        self.capture = Capture(store, self._pressed, auto=False)
        self.capture.set_halign(Gtk.Align.FILL)
        press.add(self.capture)
        if self.ours is not None and self.ours.bindings:
            self.capture.show_input(self.ours.bindings[0].input)
        page.add(press)

        self.error = widgets.caption("", ("error",))
        self.error.set_visible(False)
        self.error.set_margin_top(12)
        press.add(self.error)

        if self.ours is not None:
            remove_group = Adw.PreferencesGroup()
            remove = widgets.button(
                strings.OWN_KEY_REMOVE, self._remove, style="destructive-action"
            )
            remove.set_halign(Gtk.Align.CENTER)
            remove_group.add(remove)
            page.add(remove_group)
        view.set_content(page)
        self.set_child(view)
        self._check()

    def _values(self):
        return {slot: row.get_text().strip() for slot, row in self.slots.items()}

    def _check(self):
        """Check the values as `voxmasq start --with` would; show why they cannot be used."""
        if self.store.config is None:
            self.save.set_sensitive(False)
            return None
        try:
            configure.check_owns_keys(self.store.config_path)
        except ValueError:
            self._show_error(strings.OWN_KEY_OTHER_CONFIG)
            self.save.set_sensitive(False)
            return None
        try:
            _, self.correction = configure.instruction_choices(
                self.store.config, self.name, self._values()
            )
        except ValueError as error:
            typed = any(row.get_text().strip() for row in self.slots.values())
            self._show_error(aio.message(error) if typed else None)
            self.save.set_sensitive(False)
            return None
        self._show_error(None)
        self.save.set_sensitive(True)
        return self._values()

    def _show_error(self, text):
        self.error.set_label(text or "")
        self.error.set_visible(bool(text))

    def _pressed(self, value):
        self.pressed = value
        self._check()

    def _save(self):
        values = self._check()
        if values is None:
            return
        self.save.set_sensitive(False)

        async def run():
            try:
                await self.store.write(
                    keymasq.set_instruction_key,
                    self.name,
                    values,
                    self.pressed,
                    self.correction,
                )
            except keymasq.Error as error:
                self._show_error(f"{aio.message(error)}. {strings.OWN_KEY_CHANGED}")
                self.save.set_sensitive(True)
                return
            except OSError as error:
                self._show_error(aio.message(error))
                self.save.set_sensitive(True)
                return
            superkey = keymasq.instruction_superkey_name(self.name)
            self.window.toast(strings.OWN_KEY_SAVED.format(superkey=superkey))
            self.close()

        aio.spawn(run(), on_error=lambda e: self.window.toast(aio.message(e)))

    def _remove(self):
        async def run():
            try:
                await self.store.write(keymasq.remove_instruction_key, self.name)
            except (keymasq.Error, OSError) as error:
                self._show_error(aio.message(error))
                return
            superkey = keymasq.instruction_superkey_name(self.name)
            self.window.toast(strings.OWN_KEY_REMOVED.format(superkey=superkey))
            self.close()

        aio.spawn(run(), on_error=lambda e: self.window.toast(aio.message(e)))
