"""Adding a provider's key: pasted, checked with the provider, then saved privately."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import configure
from ..backends import BACKENDS
from . import aio, strings, widgets


class KeyForm(Gtk.Box):
    """The key field and the provider settings that matter, such as Mistral's region.

    Used by the dialog and inline in the first run."""

    def __init__(self, backend, config):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.backend = backend
        spec = BACKENDS[backend]
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        label = strings.KEY_FIELD_INWORLD if backend == "inworld-api" else strings.KEY_FIELD
        self.entry = Adw.PasswordEntryRow(title=label)
        rows.append(self.entry)
        self.region = None
        if "region" in spec.fields:
            choices = spec.fields["region"].choices
            self.regions = list(choices)
            self.region = Adw.ComboRow(
                title=strings.KEY_REGION,
                model=Gtk.StringList.new([strings.KEY_REGIONS.get(c, c) for c in choices]),
            )
            current = config.options(backend)["region"] if config else spec.fields["region"].default
            self.region.set_selected(self.regions.index(current))
            rows.append(self.region)
        self.append(rows)
        if spec.api_key_env and os.environ.get(spec.api_key_env):
            note = Gtk.Label(
                label=strings.KEY_ENV.format(variable=spec.api_key_env), wrap=True, xalign=0
            )
            note.add_css_class("dim-label")
            note.add_css_class("caption")
            self.append(note)
        self.status = Gtk.Box(spacing=8, visible=False)
        self.spinner = Adw.Spinner()
        self.message = Gtk.Label(wrap=True, xalign=0, hexpand=True)
        self.status.append(self.spinner)
        self.status.append(self.message)
        self.append(self.status)

    def changes(self):
        if self.region is None:
            return {}
        return {"region": self.regions[self.region.get_selected()]}

    def key(self):
        return self.entry.get_text()

    def checking(self):
        self.status.set_visible(True)
        self.spinner.set_visible(True)
        self.message.remove_css_class("error")
        self.message.set_label(strings.KEY_CHECKING)

    def failed(self, text):
        self.status.set_visible(True)
        self.spinner.set_visible(False)
        self.message.add_css_class("error")
        self.message.set_label(text)

    def idle(self):
        self.status.set_visible(False)

    async def check_and_save(self, store, select=True):
        """Check the key with the provider, then save it; returns the error text,
        or None when the key is saved."""
        self.checking()
        # The settings checked are the ones saved, even if the form changes meanwhile.
        changes = self.changes()
        try:
            key = await configure.check_key(store.config, self.backend, self.key(), changes)
            await store.save_key(self.backend, key, changes, select=select)
        except (ValueError, RuntimeError, OSError) as error:
            self.failed(aio.message(error))
            return aio.message(error)
        self.idle()
        return None


class KeyDialog(Adw.Dialog):
    """`on_done(saved)` runs once the dialog closes."""

    def __init__(self, window, store, backend, on_done=None, select=True):
        provider = BACKENDS[backend].provider
        super().__init__(title=strings.KEY_TITLE.format(provider=provider), content_width=440)
        self.window, self.store, self.backend = window, store, backend
        self.on_done, self.saved, self.task = on_done, False, None
        self.select = select
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.save = widgets.button(strings.KEY_CHECK, self._save, style="suggested-action")
        header.pack_end(self.save)
        view.add_top_bar(header)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        hint = Gtk.Label(label=strings.KEY_HINT, wrap=True, xalign=0)
        hint.add_css_class("dim-label")
        box.append(hint)
        self.form = KeyForm(backend, store.config)
        self.form.entry.connect("entry-activated", lambda *_: self._save())
        box.append(self.form)
        link = widgets.button(
            strings.KEY_GET,
            lambda: widgets.open_uri(self.window, BACKENDS[backend].key_url),
            link=True,
        )
        link.set_halign(Gtk.Align.START)
        box.append(link)
        view.set_content(box)
        self.set_child(view)
        self.set_focus(self.form.entry)
        self.connect("closed", self._closed)

    def _save(self):
        if self.task is not None:
            return
        self.save.set_sensitive(False)

        async def run():
            try:
                error = await self.form.check_and_save(self.store, select=self.select)
            finally:
                self.task = None
                self.save.set_sensitive(True)
            if error is None:
                self.saved = True
                provider = BACKENDS[self.backend].provider
                self.window.toast(strings.KEY_STORED.format(provider=provider))
                self.close()

        self.task = aio.spawn(run())

    def _closed(self, *_):
        # Closing while the check runs stops it; nothing is saved then.
        if self.task is not None:
            self.task.cancel()
        if self.on_done:
            self.on_done(self.saved)
