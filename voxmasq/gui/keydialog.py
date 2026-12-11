"""Setting up a provider: what it runs and where, how to get a key, then the key,
pasted, checked with the provider, and saved privately."""

import os
import urllib.parse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import configure, doclinks
from ..backends import BACKENDS, vercel
from . import aio, strings, widgets


def link_markup(url, text):
    return f'<a href="{widgets.escape(url)}">{widgets.escape(text)}</a>'


class ProviderIntro(Gtk.Box):
    """The model, where it is hosted with a link to its section in the docs, and
    numbered steps to get a key, the first linking to the provider's console.

    Used by the dialog and inline in the first run."""

    def __init__(self, backend, store):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        spec = BACKENDS[backend]
        self.backend = backend
        self.model = Gtk.Label(label=store.model_name(backend), wrap=True, xalign=0)
        self.model.add_css_class("heading")
        self.append(self.model)
        # The catalog may name the model once it was read.
        store.listen(self._update)
        docs = doclinks.url(*doclinks.backend(backend))
        about = Gtk.Label(
            label=(
                widgets.escape(strings.PROVIDER_HOSTING[backend])
                + " "
                + link_markup(docs, strings.KEY_DOCS.format(provider=spec.provider) + " ↗")
            ),
            use_markup=True,
            wrap=True,
            xalign=0,
        )
        about.add_css_class("muted-copy")
        about.connect("activate-link", self._open)
        self.append(about)
        site = urllib.parse.urlsplit(spec.console).netloc
        steps = (
            widgets.escape(strings.KEY_SIGN_UP).format(site=link_markup(spec.console, site + " ↗")),
            widgets.escape(strings.PROVIDER_KEY_STEP[backend]),
            widgets.escape(strings.KEY_PASTE.format(provider=spec.provider)),
        )
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=8)
        for number, step in enumerate(steps, 1):
            line = Gtk.Box(spacing=6)
            mark = Gtk.Label(label=f"{number}.", valign=Gtk.Align.START)
            mark.add_css_class("dim-label")
            mark.add_css_class("numeric")
            line.append(mark)
            text = Gtk.Label(label=step, use_markup=True, wrap=True, xalign=0, hexpand=True)
            text.connect("activate-link", self._open)
            line.append(text)
            listing.append(line)
        self.append(listing)

    def _open(self, _label, uri):
        widgets.open_uri(self, uri)
        return True

    def _update(self, store):
        self.model.set_label(store.model_name(self.backend))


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
        # Gemini's Smart transcription, which matters only for live typing. Vercel
        # offers it only with Google's models.
        self.smart = None
        options = (
            config.options(backend) if config else {k: f.default for k, f in spec.fields.items()}
        )
        if "mode" in spec.fields and (backend != "vercel-api" or vercel.google(options["model"])):
            self.smart = Adw.SwitchRow(title=strings.KEY_SMART, subtitle=strings.KEY_SMART_ABOUT)
            self.smart.set_active(options["mode"] == "smart")
            rows.append(self.smart)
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
        changes = {}
        if self.region is not None:
            changes["region"] = self.regions[self.region.get_selected()]
        if self.smart is not None:
            changes["mode"] = self.mode()
        return changes

    def mode(self):
        return "smart" if self.smart.get_active() else "verbatim"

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
    """Set up a provider, or change its key. `on_done(saved)` runs once the dialog
    closes."""

    def __init__(self, window, store, backend, on_done=None, select=True):
        provider = BACKENDS[backend].provider
        super().__init__(title=provider, content_width=460)
        self.window, self.store, self.backend = window, store, backend
        self.on_done, self.saved, self.task = on_done, False, None
        self.select = select
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(widgets.button(strings.CANCEL, self.close))
        self.save = widgets.button(strings.KEY_CHECK, self._save, style="suggested-action")
        self.save.set_sensitive(False)
        header.pack_end(self.save)
        view.add_top_bar(header)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        box.append(ProviderIntro(backend, store))
        self.form = KeyForm(backend, store.config)
        self.form.entry.connect("changed", lambda *_: self._update_save())
        self.form.entry.connect("entry-activated", lambda *_: self._save())
        if self.form.smart is not None:
            self.form.smart.connect("notify::active", lambda *_: self._smart_changed())
        box.append(self.form)
        scrolled = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True
        )
        scrolled.set_child(box)
        view.set_content(scrolled)
        self.set_child(view)
        self.set_focus(self.form.entry)
        self.connect("closed", self._closed)

    def _smart_changed(self):
        # With a key saved, the switch applies at once rather than with a new key.
        if not self.store.keys.get(self.backend):
            return
        mode = self.form.mode()

        async def run():
            await self.store.change_backend(self.backend, mode=mode)
            state = "on" if mode == "smart" else "off"
            self.window.toast(strings.KEY_SMART_SAVED.format(state=state))

        aio.spawn(run(), on_error=lambda error: self.window.toast(aio.message(error)))

    def _update_save(self):
        self.save.set_sensitive(self.task is None and bool(self.form.key().strip()))

    def _save(self):
        if self.task is not None or not self.form.key().strip():
            return
        self.save.set_sensitive(False)

        async def run():
            try:
                error = await self.form.check_and_save(self.store, select=self.select)
            finally:
                self.task = None
                self._update_save()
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
