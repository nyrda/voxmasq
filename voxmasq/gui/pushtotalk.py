"""Choosing the push-to-talk input: the user presses it, Keymasq reports it, and
Voxmasq writes its Keymasq profile with it."""

import asyncio

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import keymasq
from ..config import Config
from . import aio, strings, widgets


def socket_for(store):
    return (store.config or Config()).keymasq_socket()


class Capture(Gtk.Box):
    """Listens for one input while on screen and keeps the last one pressed.

    `on_change(input)` is called with the keymasq.Input, or None when listening
    starts again. With `auto` false it listens only once its button is pressed, for
    a dialog where the user also types."""

    def __init__(self, store, on_change=None, auto=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("capture-box")
        self.set_halign(Gtk.Align.CENTER)
        self.set_size_request(320, -1)
        self.store, self.on_change = store, on_change
        self.input = None
        self.task = None
        self.prompt = Gtk.Label(label=strings.PTT_PRESS)
        self.prompt.add_css_class("dim-label")
        self.append(self.prompt)
        self.key = widgets.key_label("", large=True)
        self.key.set_halign(Gtk.Align.CENTER)
        self.key.set_visible(False)
        self.append(self.key)
        self.spinner = Adw.Spinner(halign=Gtk.Align.CENTER)
        self.append(self.spinner)
        self.message = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False)
        self.message.add_css_class("caption")
        self.append(self.message)
        self.again = widgets.button(strings.PTT_AGAIN, self.listen, style="flat")
        self.again.set_halign(Gtk.Align.CENTER)
        self.again.set_visible(False)
        self.append(self.again)
        self.connect(
            "map", lambda *_: self.input is None and (self.listen() if auto else self.idle())
        )
        self.connect("unmap", lambda *_: self.stop())

    def idle(self):
        """Wait for the button before listening."""
        self.stop()
        self.prompt.set_visible(False)
        self.spinner.set_visible(False)
        self.again.set_label(strings.OWN_KEY_LISTEN)
        self.again.set_visible(True)

    def show_input(self, value):
        """Show an input chosen before, such as the one bound now."""
        self.stop()
        self.input = value
        self.key.set_label(value.title)
        self.key.set_visible(True)
        self.spinner.set_visible(False)
        self.prompt.set_visible(False)
        self.again.set_label(strings.PTT_AGAIN)
        self.again.set_visible(True)

    def listen(self):
        self.stop()
        self.input = None
        self.key.set_visible(False)
        self.again.set_visible(False)
        self.message.set_visible(False)
        self.prompt.set_label(strings.PTT_PRESS)
        self.prompt.set_visible(True)
        self.spinner.set_visible(True)
        if self.on_change:
            self.on_change(None)
        self.task = aio.spawn(self._listen(), on_error=self._failed)

    def stop(self):
        """Stop listening; Keymasq ends its side within keymasq.CAPTURE_SECONDS."""
        if self.task is not None:
            self.task.cancel()
            self.task = None

    async def _listen(self):
        while True:
            try:
                value = await keymasq.capture(socket_for(self.store))
            except keymasq.NotConfigured as error:
                # Keep listening: the user presses another input.
                self._note(str(error) + ". " + strings.PTT_UNKNOWN_HINT)
                await asyncio.sleep(0.2)
                continue
            break
        self.task = None
        self.show_input(value)
        self.message.set_visible(False)
        if self.on_change:
            self.on_change(value)

    def _note(self, text):
        self.message.set_label(text)
        self.message.set_visible(True)

    def _failed(self, error):
        self.task = None
        self.spinner.set_visible(False)
        self.again.set_label(strings.PTT_AGAIN)
        self.again.set_visible(True)
        self._note(strings.PTT_FAILED.format(error=aio.message(error)))


async def save(store, value):
    """Write the profile; returns the error text, or None when it was written."""
    try:
        await aio.blocking(keymasq.set_push_to_talk, value)
    except keymasq.ProfileChanged:
        return strings.PTT_CHANGED_BY_USER
    except OSError as error:
        return aio.message(error)
    await store.refresh()
    return None


class PushToTalkDialog(Adw.Dialog):
    def __init__(self, window, store):
        super().__init__(title=strings.PTT_DIALOG_TITLE, content_width=460)
        self.window, self.store = window, store
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = widgets.button(strings.CANCEL, self.close)
        header.pack_start(cancel)
        self.save = widgets.button(strings.PTT_SAVE, self._save, style="suggested-action")
        self.save.set_sensitive(False)
        header.pack_end(self.save)
        view.add_top_bar(header)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=12)
        for side in ("start", "end", "bottom"):
            getattr(box, f"set_margin_{side}")(24)
        title = Gtk.Label(label=strings.PTT_QUESTION, wrap=True, justify=Gtk.Justification.CENTER)
        title.add_css_class("title-3")
        box.append(title)
        kinds = Gtk.Label(label=strings.PTT_KINDS, wrap=True, justify=Gtk.Justification.CENTER)
        kinds.add_css_class("dim-label")
        box.append(kinds)
        self.capture = Capture(store, self._changed)
        box.append(self.capture)
        self.error = Gtk.Label(wrap=True, visible=False, justify=Gtk.Justification.CENTER)
        self.error.add_css_class("error")
        box.append(self.error)
        note = Gtk.Label(label=strings.PTT_NOTE, wrap=True, justify=Gtk.Justification.CENTER)
        note.add_css_class("dim-label")
        note.add_css_class("caption")
        box.append(note)
        view.set_content(box)
        self.set_child(view)

    def _changed(self, value):
        self.save.set_sensitive(value is not None)
        self.error.set_visible(False)

    def _save(self):
        value = self.capture.input
        if value is None:
            return
        self.save.set_sensitive(False)

        async def run():
            error = await save(self.store, value)
            if error:
                self.error.set_label(error)
                self.error.set_visible(True)
                self.save.set_sensitive(True)
                return
            self.window.toast(strings.PTT_CREATED.format(key=value.title))
            self.close()

        aio.spawn(run(), on_error=lambda e: self.window.toast(aio.message(e)))
