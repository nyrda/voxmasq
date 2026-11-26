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
from .picker import Item, Loaded, PickerDialog, PickerRow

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


def microphone_items(sources, current):
    """The picker's items: the system default first, with a configured source that
    PipeWire does not list now, then the sources; `sources` is None before PipeWire
    answers."""
    listed, sources = sources is not None, sources or []
    default = next((s["description"] for s in sources if s["default"]), None)
    fixed = [
        Item(
            "auto",
            strings.MICROPHONE_DEFAULT,
            strings.MICROPHONE_DEFAULT_ITEM.format(name=default)
            if default
            else strings.MICROPHONE_DEFAULT_DETAIL,
        )
    ]
    if current != "auto" and all(s["name"] != current for s in sources):
        fixed.append(Item(current, current, strings.MICROPHONE_UNLISTED if listed else ""))
    items = [
        Item(
            s["name"],
            s["description"],
            s["detail"],
            tag=strings.MICROPHONE_TAG_DEFAULT if s["default"] else "",
        )
        for s in sources
    ]
    return fixed, items


def microphone_text(sources, current):
    """The configured microphone as its row shows it."""
    sources = sources or []
    if current == "auto":
        default = next((s["description"] for s in sources if s["default"]), None)
        if default:
            return strings.MICROPHONE_DEFAULT_NOW.format(name=default)
        return strings.MICROPHONE_DEFAULT
    return next((s["description"] for s in sources if s["name"] == current), current)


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
        # PipeWire's sources, read when the page shows and when the picker opens.
        self.sources = None
        self.microphone = PickerRow(strings.MICROPHONE_GROUP, self._open_microphones)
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
        """Read the sources and return why they cannot be read, else None. Then there
        are none, and the configured one is still shown."""
        error = None
        try:
            self.sources = await microphones()
        except (OSError, RuntimeError, ValueError) as failure:
            self.sources, error = [], aio.message(failure)
        self.update(self.store)
        return error

    def _open_microphones(self):
        if self.store.config is None:
            return
        current = self.store.config.microphone
        sources = self.sources

        async def load():
            note = None
            if error := await self._load_microphones():
                note = strings.MICROPHONE_FAILED.format(error=error)
            fixed, items = microphone_items(self.sources, current)
            if not self.sources and note is None:
                note = strings.MICROPHONE_NONE
            return Loaded(items, note, fixed)

        fixed, _ = microphone_items(sources, current)
        PickerDialog(
            strings.MICROPHONE_GROUP,
            fixed=fixed,
            load=load,
            current=current,
            on_pick=self._pick_microphone,
            loading=strings.MICROPHONE_LOADING,
        ).present(self.window)

    def _pick_microphone(self, name):
        if self.store.config is None or name == self.store.config.microphone:
            return

        async def run():
            await self.store.set_microphone(name)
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
        if store.config is not None:
            self.microphone.show(microphone_text(self.sources, store.config.microphone))
