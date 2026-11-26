"""Output: how the text goes in, the overlay, and notifications.

The fine timing settings, such as `paste_settle_ms`, stay in config.toml, which
the menu's "Open Config File" opens.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk

from .. import configure
from ..config import shortcut
from . import aio, strings, widgets

# GDK's modifier masks, in the names Keymasq's shortcuts take.
MODIFIER_MASKS = {
    "ctrl": Gdk.ModifierType.CONTROL_MASK,
    "shift": Gdk.ModifierType.SHIFT_MASK,
    "alt": Gdk.ModifierType.ALT_MASK,
    "super": Gdk.ModifierType.SUPER_MASK,
}


def label(value):
    """A shortcut as people read it, such as Shift+Insert."""
    return "+".join(part[:1].upper() + part[1:] for part in value.split("+"))


class ShortcutDialog(Adw.Dialog):
    """Asks for the paste shortcut: pressed after "Press a Shortcut", or typed."""

    def __init__(self, current, on_done):
        super().__init__(title=strings.SHORTCUT_TITLE, content_width=420)
        self.on_done = on_done
        self.listening = False
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.save = widgets.button(strings.SAVE, self._save, style="suggested-action")
        header.pack_end(self.save)
        view.add_top_bar(header)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        hint = Gtk.Label(label=strings.SHORTCUT_PRESS, wrap=True, justify=Gtk.Justification.CENTER)
        hint.add_css_class("dim-label")
        box.append(hint)
        # Listens for the next combination once pressed, so editing the field below
        # with Ctrl+A and the like stays editing.
        self.press = Gtk.Button(halign=Gtk.Align.CENTER)
        self.key = widgets.key_label(label(current), large=True)
        self.press.set_child(self.key)
        self.press.add_css_class("flat")
        self.press.set_tooltip_text(strings.SHORTCUT_LISTEN)
        self.press.connect("clicked", lambda *_: self._listen())
        box.append(self.press)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        self.entry = Adw.EntryRow(title=strings.SHORTCUT_FIELD, text=current)
        self.entry.connect("changed", lambda *_: self._typed())
        self.entry.connect("entry-activated", lambda *_: self._save())
        rows.append(self.entry)
        box.append(rows)
        self.error = widgets.caption(strings.SHORTCUT_INVALID, ("error",))
        self.error.set_visible(False)
        box.append(self.error)
        view.set_content(box)
        self.set_child(view)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._pressed)
        self.add_controller(keys)

    def _listen(self):
        self.listening = True
        self.key.set_label(strings.SHORTCUT_WAITING)
        self.press.grab_focus()

    def _pressed(self, _controller, keyval, _code, state):
        if not self.listening:
            return False
        held = [name for name, mask in MODIFIER_MASKS.items() if state & mask]
        value = configure.shortcut_text(held, Gdk.keyval_name(keyval) or "")
        if value is None:
            # Only modifiers so far, or a key without one: wait for the combination.
            return bool(held) or Gdk.keyval_name(keyval) not in ("Escape", "Tab")
        self.listening = False
        self.entry.set_text(value)
        return True

    def _typed(self):
        value = self.entry.get_text().strip().lower()
        valid = shortcut(value)
        self.key.set_label(label(value) if valid else "…")
        self.error.set_visible(bool(value) and not valid)
        self.save.set_sensitive(valid)

    def _save(self):
        value = self.entry.get_text().strip().lower()
        if shortcut(value):
            self.on_done(value)
            self.close()


class OutputPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store

        delivery = Adw.PreferencesGroup(title=strings.DELIVERY_GROUP)
        self.add(delivery)
        self.insert = widgets.ToggleRow(
            strings.INSERT_ROW, strings.INSERTS, lambda value: self._change(insert=value)
        )
        delivery.add(self.insert)
        self.paste = Adw.ActionRow(title=strings.PASTE_SHORTCUT)
        self.paste_key = widgets.key_label("")
        self.paste_key.set_valign(Gtk.Align.CENTER)
        self.paste.add_suffix(self.paste_key)
        self.paste.add_suffix(widgets.button(strings.CHANGE, self._ask_shortcut))
        delivery.add(self.paste)
        self.space = widgets.switch_row(
            strings.TRAILING_SPACE, lambda active: self._change(trailing_space=active)
        )
        delivery.add(self.space)

        overlay = Adw.PreferencesGroup(title=strings.OVERLAY_GROUP)
        self.add(overlay)
        self.overlay = widgets.switch_row(
            strings.OVERLAY_SHOW, lambda active: self._change(overlay=active)
        )
        overlay.add(self.overlay)
        self.position = widgets.ToggleRow(
            strings.OVERLAY_POSITION,
            strings.POSITIONS,
            lambda value: self._change(overlay_position=value),
        )
        overlay.add(self.position)

        notifications = Adw.PreferencesGroup(title=strings.NOTIFICATIONS_GROUP)
        self.add(notifications)
        self.notifications = widgets.switch_row(
            strings.NOTIFICATIONS_SHOW, lambda active: self._change(notifications=active)
        )
        notifications.add(self.notifications)
        store.listen(self.update)

    def _change(self, **changes):
        if self.store.config is None:
            return

        async def run():
            await self.store.change_output(**changes)
            self.window.toast(strings.OUTPUT_SAVED)

        aio.spawn(run(), on_error=self._failed)

    def _failed(self, error):
        self.window.toast(aio.message(error))
        self.update(self.store)

    def _ask_shortcut(self):
        if self.store.config is None:
            return
        current = self.store.config.paste_shortcut
        ShortcutDialog(
            current, lambda value: value != current and self._change(paste_shortcut=value)
        ).present(self.window)

    def update(self, store):
        for row in (self.insert, self.position):
            row.set_narrow(self.window.narrow)
        config = store.config
        if config is None:
            return
        self.insert.set_value(config.insert)
        self.paste.set_visible(config.insert == "paste")
        self.paste_key.set_label(label(config.paste_shortcut))
        self.space.set_value(config.value("keymasq", "trailing_space"))
        overlay = config.value("overlay", "enabled")
        self.overlay.set_value(overlay)
        self.position.set_value(config.value("overlay", "position"))
        self.position.set_sensitive(overlay)
        self.notifications.set_value(config.value("notifications", "enabled"))
