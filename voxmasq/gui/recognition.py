"""Recognition: where speech is recognized, and with which microphone.

Picking a local setup whose model is installed selects it at once; otherwise the
model downloads first and the setup is selected when it is installed, as
`voxmasq model use` does. Picking a provider without a key asks for one.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import models
from ..audio import microphones
from ..backends import BACKENDS
from ..locations import qwen_worker
from . import aio, strings, widgets
from .keydialog import KeyDialog

# The order providers are listed in.
PROVIDERS = ("vercel-api", "openai-api", "muse-api", "inworld-api", "voxtral-api")


def choice_subtitle(choice, store, shown_on):
    """The subtitle of a setup's row and whether its progress shows there.

    `shown_on` is the setup whose row shows its model's download or removal, as the
    two small setups share one model."""
    model = choice.model
    size = models.size_text(choice.size)
    entry = store.downloads.get(model)
    status = store.models.get(model, {})
    if shown_on != choice and (
        status.get("installed") or status.get("downloaded") or entry is not None
    ):
        return strings.MODEL_SHARED, False
    if entry is not None and entry.error:
        return strings.MODEL_FAILED.format(error=entry.error), False
    if entry is not None and entry.running:
        if entry.phase == "checking":
            return strings.MODEL_CHECKING, True
        done, total = models.size_text(entry.done), models.size_text(entry.total)
        return strings.MODEL_PROGRESS.format(done=done, total=total), True
    if status.get("installed"):
        return strings.MODEL_DOWNLOADED.format(size=size), False
    if status.get("downloaded"):
        done = models.size_text(status["downloaded"])
        return strings.MODEL_PARTIAL.format(done=done, total=size), False
    if choice.device == "cpu":
        return strings.MODEL_SIZE_CPU.format(size=size), False
    return strings.MODEL_SIZE.format(size=size), False


def selected(store):
    """The setup or provider shown as chosen: a setup waiting for its download, else
    what the configuration selects."""
    for entry in store.downloads.values():
        if entry.running and entry.select is not None:
            return entry.select
    config = store.config
    if config is None:
        return None
    if config.backend == "qwen-local":
        return models.choice_for(config.options("qwen-local")) or "qwen-local"
    return config.backend


def shown_on(model, current, store):
    """Which of the setups using `model` shows its download and Remove button."""
    users = [choice for choice in models.CHOICES if choice.model == model]
    entry = store.downloads.get(model)
    if entry is not None and entry.select in users:
        return entry.select
    if current in users:
        return current
    return users[0]


class RecognitionPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.updating = False
        self.group = None  # the first radio, which the others join

        local = Adw.PreferencesGroup(title=strings.LOCAL_GROUP)
        self.add(local)
        self.choices = {}
        if qwen_worker() is None:
            local.add(Adw.ActionRow(title=strings.LOCAL_UNAVAILABLE))
        else:
            for choice in models.CHOICES:
                row = self._row(choice.label, lambda c=choice: self._pick_choice(c))
                row.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER, visible=False)
                row.progress.set_size_request(100, -1)
                row.suffixes.append(row.progress)
                row.action = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
                row.suffixes.append(row.action)
                local.add(row)
                self.choices[choice] = row

        hosted = Adw.PreferencesGroup(title=strings.PROVIDER_GROUP)
        self.add(hosted)
        self.providers = {}
        for name in PROVIDERS:
            row = self._row(BACKENDS[name].provider, lambda n=name: self._pick_provider(n))
            row.action = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
            row.suffixes.append(row.action)
            hosted.add(row)
            self.providers[name] = row

        microphone = Adw.PreferencesGroup()
        self.add(microphone)
        self.sources = ["auto"]
        self.microphone = Adw.ComboRow(
            title=strings.MICROPHONE_DEFAULT, model=Gtk.StringList.new([strings.MICROPHONE_DEFAULT])
        )
        self.microphone.set_title(strings.MICROPHONE_GROUP)
        self.microphone.connect("notify::selected", self._pick_microphone)
        microphone.add(self.microphone)

        self.connect("map", lambda *_: aio.spawn(self._load_microphones()))
        store.listen(self.update)

    def _row(self, title, on_pick):
        row = Adw.ActionRow(title=widgets.escape(title))
        row.radio = Gtk.CheckButton(valign=Gtk.Align.CENTER)
        if self.group is None:
            self.group = row.radio
        else:
            row.radio.set_group(self.group)
        row.radio.connect("toggled", lambda radio: radio.get_active() and self._picked(on_pick))
        row.add_prefix(row.radio)
        row.set_activatable_widget(row.radio)
        # Buttons wrap onto a second line on a narrow window.
        row.suffixes = Adw.WrapBox(
            child_spacing=6, line_spacing=6, valign=Gtk.Align.CENTER, halign=Gtk.Align.END
        )
        row.add_suffix(row.suffixes)
        row.shown = None
        return row

    def _picked(self, on_pick):
        if not self.updating:
            on_pick()

    # Picking

    def _pick_choice(self, choice):
        if self.store.config is None:
            self.update(self.store)
            return
        if self.store.models.get(choice.model, {}).get("installed"):
            self.store.forget_pending()
            aio.spawn(self._apply(self.store.select_choice(choice)), on_error=self._failed)
        else:
            self.store.forget_pending(keep=choice.model)
            self.store.download(choice.model, select=choice)

    def _pick_provider(self, name):
        if self.store.config is None:
            self.update(self.store)
            return
        # A setup waiting for its download is no longer wanted.
        self.store.forget_pending()
        if self.store.keys.get(name):
            aio.spawn(self._apply(self.store.select_backend(name)), on_error=self._failed)
        else:
            self._ask_key(name, select=True)

    def _ask_key(self, name, select):
        def done(saved):
            if not saved:
                self.update(self.store)

        # Changing the key of a provider not in use keeps the selection.
        KeyDialog(self.window, self.store, name, on_done=done, select=select).present(self.window)

    async def _apply(self, change):
        await change
        self.window.toast(strings.RECOGNITION_SAVED)

    def _failed(self, error):
        self.window.toast(aio.message(error))
        self.update(self.store)

    def _remove(self, choice):
        config = self.store.config
        in_use = config is not None and choice.model in models.users(config)
        dialog = Adw.AlertDialog(
            heading=strings.MODEL_REMOVE_HEADING,
            body=strings.MODEL_REMOVE_IN_USE if in_use else strings.MODEL_REMOVE_BODY,
        )
        dialog.add_response("cancel", strings.CANCEL)
        dialog.add_response("remove", strings.MODEL_REMOVE)
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response != "remove":
                return
            label = models.MODELS[choice.model].label

            async def run():
                await self.store.remove_model(choice.model, force=in_use)
                self.window.toast(strings.MODEL_REMOVED.format(label=label))

            aio.spawn(run(), on_error=self._failed)

        dialog.connect("response", respond)
        dialog.present(self.window)

    # Microphone

    async def _load_microphones(self):
        try:
            sources = await microphones()
        except (OSError, RuntimeError, ValueError):
            sources = []
        current = self.store.config.microphone if self.store.config else "auto"
        names = ["auto", *(s["name"] for s in sources)]
        labels = [strings.MICROPHONE_DEFAULT, *(s["description"] for s in sources)]
        if current not in names:
            names.append(current)
            labels.append(current)
        self.updating = True
        try:
            self.sources = names
            self.microphone.set_model(Gtk.StringList.new(labels))
            self.microphone.set_selected(names.index(current))
        finally:
            self.updating = False

    def _pick_microphone(self, *_):
        if self.updating or self.store.config is None:
            return
        index = self.microphone.get_selected()
        if index >= len(self.sources) or self.sources[index] == self.store.config.microphone:
            return

        async def run():
            await self.store.set_microphone(self.sources[index])
            self.window.toast(strings.MICROPHONE_SAVED)

        aio.spawn(run(), on_error=self._failed)

    # Updates

    def update(self, store):
        self.updating = True
        try:
            self._update(store)
        finally:
            self.updating = False

    def _update(self, store):
        current = selected(store)
        for choice, row in self.choices.items():
            row.radio.set_active(current == choice)
            on = shown_on(choice.model, current, store)
            subtitle, progress = choice_subtitle(choice, store, on)
            row.set_subtitle(widgets.escape(subtitle))
            entry = store.downloads.get(choice.model)
            row.progress.set_visible(progress)
            if progress and entry is not None:
                row.progress.set_fraction(entry.share)
            installed = store.models.get(choice.model, {}).get("installed")
            if on != choice:
                key = "none"
            elif entry is not None and entry.running:
                key = "cancel"
            elif entry is not None and entry.error:
                key = "retry"
            elif installed:
                key = "remove"
            elif store.models.get(choice.model, {}).get("downloaded"):
                key = "resume"
            elif current == choice:
                # Selected, but its model was removed.
                key = "download"
            else:
                key = "none"
            if row.shown != key:
                row.shown = key
                widgets.clear(row.action)
                if key == "cancel":
                    row.action.append(
                        widgets.button(
                            strings.CANCEL, lambda m=choice.model: store.cancel_download(m)
                        )
                    )
                elif key in {"retry", "resume", "download"}:
                    label = {
                        "retry": strings.RETRY,
                        "resume": strings.DOWNLOAD_RESUME,
                        "download": strings.DOWNLOAD,
                    }[key]
                    row.action.append(
                        widgets.button(label, lambda c=choice: store.download(c.model, select=c))
                    )
                elif key == "remove":
                    remove = widgets.button(strings.MODEL_REMOVE, lambda c=choice: self._remove(c))
                    remove.add_css_class("destructive-action")
                    row.action.append(remove)
        for name, row in self.providers.items():
            row.radio.set_active(current == name)
            has_key = store.keys.get(name, False)
            narrow = getattr(self.window, "narrow", False)
            if row.shown != (has_key, narrow):
                row.shown = (has_key, narrow)
                widgets.clear(row.action)
                if has_key:
                    saved = Gtk.Label(label="✓ " + strings.KEY_SAVED)
                    saved.add_css_class("success")
                    row.action.append(saved)
                    row.action.append(
                        widgets.button(
                            strings.KEY_CHANGE, lambda n=name: self._ask_key(n, select=False)
                        )
                    )
                else:
                    row.action.append(
                        widgets.button(
                            strings.KEY_GET,
                            lambda n=name: widgets.open_uri(self, BACKENDS[n].key_url),
                            link=True,
                            compact=narrow,
                        )
                    )
                    row.action.append(
                        widgets.button(
                            strings.KEY_ADD, lambda n=name: self._ask_key(n, select=True)
                        )
                    )
        if store.config is not None and store.config.microphone in self.sources:
            self.microphone.set_selected(self.sources.index(store.config.microphone))
