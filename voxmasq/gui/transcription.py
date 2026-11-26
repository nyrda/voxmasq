"""Transcription: the microphone, with its level, and where speech is transcribed.

The microphone comes first, with a meter that shows its level while the page
shows in the focused window and no dictation runs, so the user sees it hears
them. Picking a local setup whose model is installed selects it at once;
otherwise the model downloads first and the setup is selected when it is
installed, as `voxmasq model use` does. Picking a provider without a key opens
its setup. Every choice names its model, and providers link to their console
and to their section in the docs.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

from .. import doclinks, models
from ..audio import levels, microphones
from ..backends import BACKENDS, model_name, vercel
from ..locations import qwen_worker
from . import aio, strings, widgets
from .keydialog import KeyDialog
from .picker import Item, Loaded, PickerDialog

# The order providers are listed in.
PROVIDERS = ("vercel-api", "openai-api", "muse-api", "inworld-api", "voxtral-api")
# How much of the meter's last level stays for the next reading, 20 a second, so
# it falls back smoothly.
METER_DECAY = 0.8


def choice_subtitle(choice, store, shown_on):
    """The subtitle of a setup's row and whether its progress shows there.

    `shown_on` is the setup whose row shows its model's download or removal, as the
    two small setups share one model."""
    model = choice.model
    kind = models.MODELS[model].kind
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
        return strings.MODEL_DOWNLOADED.format(kind=kind, size=size), False
    if status.get("downloaded"):
        done = models.size_text(status["downloaded"])
        return strings.MODEL_PARTIAL.format(done=done, total=size), False
    if choice.device == "cpu":
        return strings.MODEL_SIZE_CPU.format(kind=kind, size=size), False
    return strings.MODEL_SIZE.format(kind=kind, size=size), False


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


def microphone_shown(sources, current):
    """(title, subtitle) of the configured microphone's row: the system default and
    the source it stands for now, or the source and how it is connected."""
    sources = sources or []
    if current == "auto":
        default = next((s["description"] for s in sources if s["default"]), None)
        if default:
            return strings.MICROPHONE_DEFAULT, strings.MICROPHONE_DEFAULT_ITEM.format(name=default)
        return strings.MICROPHONE_DEFAULT, strings.MICROPHONE_DEFAULT_DETAIL
    found = next((s for s in sources if s["name"] == current), None)
    if found is None:
        return current, strings.MICROPHONE_UNLISTED if sources else ""
    return found["description"], found["detail"]


def provider_subtitle(name, store, names=None):
    """The provider's model and whether it has a key."""
    config = store.config
    model = model_name(name, config.options(name) if config is not None else None, names)
    if store.keys.get(name):
        return strings.PROVIDER_KEY_SAVED.format(model=model)
    return strings.PROVIDER_NO_KEY.format(model=model)


def described_group(title, description, link):
    """A group with a line below its title that ends in a link to the docs."""
    url = doclinks.url(*link[1])
    group = Adw.PreferencesGroup(title=widgets.escape(title))
    group.set_description(
        f'{widgets.escape(description)} <a href="{widgets.escape(url)}">'
        f"{widgets.escape(link[0])} ↗</a>"
    )
    return group


class MicrophoneRow(Adw.PreferencesRow):
    """The microphone in full, its level below, and a button that changes it."""

    def __init__(self, on_change):
        super().__init__(title=strings.MICROPHONE_GROUP, activatable=False, focusable=False)
        box = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        texts = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER
        )
        self.title = Gtk.Label(xalign=0, wrap=True)
        self.subtitle = widgets.caption()
        self.subtitle.set_visible(False)
        texts.append(self.title)
        texts.append(self.subtitle)
        self.meter = Gtk.LevelBar(min_value=0, max_value=1, margin_top=6, visible=False)
        self.meter.add_css_class("microphone-level")
        # One colour, without the default's warning and full offsets.
        for name in ("low", "high", "full"):
            self.meter.remove_offset_value(name)
        self.meter.update_property([Gtk.AccessibleProperty.LABEL], [strings.MICROPHONE_LEVEL])
        texts.append(self.meter)
        box.append(texts)
        box.append(widgets.button(strings.MICROPHONE_CHANGE, on_change))
        self.set_child(box)

    def show(self, title, subtitle):
        self.title.set_label(title)
        self.subtitle.set_label(subtitle or "")
        self.subtitle.set_visible(bool(subtitle))


class TranscriptionPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.updating = False
        self.group = None  # the first radio, which the others join

        microphone = Adw.PreferencesGroup(title=strings.MICROPHONE_GROUP)
        self.add(microphone)
        # PipeWire's sources, read when the page shows and when the picker opens.
        self.sources = None
        self.microphone = MicrophoneRow(self._open_microphones)
        microphone.add(self.microphone)
        # The level meter's stream: the source it reads, or None while it is off,
        # and the sources whose level could not be read since the page showed.
        self.meter_target = None
        self.meter_task = None
        self.meter_failed = set()
        self.watched = None

        local = described_group(
            strings.LOCAL_GROUP, strings.LOCAL_ABOUT, (strings.LOCAL_DOCS, doclinks.LOCAL_MODELS)
        )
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

        hosted = described_group(
            strings.PROVIDER_GROUP,
            strings.PROVIDER_ABOUT,
            (strings.PROVIDER_DOCS, doclinks.PRIVACY),
        )
        self.add(hosted)
        self.providers = {}
        # Display names of Vercel AI Gateway's models, from its catalog once read.
        self.vercel_names = {}
        for name in PROVIDERS:
            row = self._row(BACKENDS[name].provider, lambda n=name: self._pick_provider(n))
            row.action = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
            row.suffixes.append(row.action)
            row.more = self._menu(name)
            row.model = (
                widgets.button(strings.PROVIDER_MODEL, self._open_vercel_models)
                if name == "vercel-api"
                else None
            )
            hosted.add(row)
            self.providers[name] = row

        self.connect("map", lambda *_: self._mapped())
        self.connect("unmap", lambda *_: self._unmapped())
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

    def _menu(self, name):
        """The ⋯ button of a provider with a key: its console, its docs, and its key."""
        spec = BACKENDS[name]
        actions = Gio.SimpleActionGroup()
        for action, callback in (
            ("console", lambda: widgets.open_uri(self, spec.console)),
            ("docs", lambda: widgets.open_uri(self, doclinks.url(*doclinks.backend(name)))),
            ("change", lambda: self._ask_key(name, select=False)),
            ("remove", lambda: self._remove_key(name)),
        ):
            item = Gio.SimpleAction(name=action)
            item.connect("activate", lambda *_, c=callback: c())
            actions.add_action(item)
        menu = Gio.Menu()
        links = Gio.Menu()
        links.append(strings.PROVIDER_CONSOLE, "provider.console")
        links.append(strings.PROVIDER_DOCS_LINK, "provider.docs")
        menu.append_section(None, links)
        key = Gio.Menu()
        key.append(strings.KEY_CHANGE, "provider.change")
        key.append(strings.KEY_REMOVE, "provider.remove")
        menu.append_section(None, key)
        button = Gtk.MenuButton(
            icon_name="view-more-horizontal-symbolic", menu_model=menu, valign=Gtk.Align.CENTER
        )
        button.add_css_class("flat")
        label = strings.PROVIDER_MORE.format(provider=spec.provider)
        button.set_tooltip_text(label)
        button.update_property([Gtk.AccessibleProperty.LABEL], [label])
        button.insert_action_group("provider", actions)
        return button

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

    def _remove_key(self, name):
        config = self.store.config
        if config is None:
            return
        provider = BACKENDS[name].provider
        in_use = config.backend == name
        dialog = Adw.AlertDialog(
            heading=strings.KEY_REMOVE_HEADING.format(provider=provider),
            body=(
                strings.KEY_REMOVE_IN_USE.format(provider=provider)
                if in_use
                else strings.KEY_REMOVE_BODY
            ),
        )
        dialog.add_response("cancel", strings.CANCEL)
        dialog.add_response("remove", strings.MODEL_REMOVE)
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response != "remove":
                return

            async def run():
                await self.store.remove_key(name, force=in_use)
                self.window.toast(strings.KEY_REMOVED.format(provider=provider))

            aio.spawn(run(), on_error=self._failed)

        dialog.connect("response", respond)
        dialog.present(self.window)

    async def _apply(self, change):
        await change
        self.window.toast(strings.TRANSCRIPTION_SAVED)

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

    # Vercel AI Gateway's model

    async def _vercel_models(self):
        """The catalog's streaming models, whose names the row shows too."""
        found = await aio.blocking(vercel.streaming_models)
        self.vercel_names.update({model: entry["name"] for model, entry in found.items()})
        self.update(self.store)
        return found

    def _open_vercel_models(self):
        if self.store.config is None:
            return
        current = self.store.config.options("vercel-api")["model"]

        async def load():
            try:
                found = await self._vercel_models()
            except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
                note = strings.PROVIDER_MODELS_FAILED.format(error=aio.message(error))
                return Loaded([], note, [Item(current, current)])
            items = [Item(model, entry["name"], model) for model, entry in found.items()]
            fixed = (
                []
                if current in found
                else [Item(current, current, strings.PROVIDER_MODEL_UNLISTED)]
            )
            return Loaded(items, strings.PROVIDER_MODELS_NOTE, fixed)

        PickerDialog(
            strings.PROVIDER_MODELS_TITLE,
            fixed=[],
            load=load,
            current=current,
            on_pick=self._pick_vercel_model,
            loading=strings.PROVIDER_MODELS_LOADING,
        ).present(self.window)

    def _pick_vercel_model(self, model):
        name = self.vercel_names.get(model, model)

        async def run():
            changes = {"model": model}
            if model in vercel.RATES:
                changes["sample_rate"] = vercel.RATES[model]
            await self.store.change_backend("vercel-api", **changes)
            self.window.toast(strings.PROVIDER_MODEL_SAVED.format(model=name))

        aio.spawn(run(), on_error=self._failed)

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

    # The level meter. It reads only while the page shows in the focused window and
    # no dictation runs, and hides when the level cannot be read.

    def _mapped(self):
        self.meter_failed.clear()
        root = self.get_root()
        if root is not None and self.watched is None:
            self.watched = (root, root.connect("notify::is-active", lambda *_: self._meter()))
        aio.spawn(self._load_microphones())
        config = self.store.config
        model = config.options("vercel-api")["model"] if config is not None else None
        default = BACKENDS["vercel-api"].fields["model"].default
        if model not in (None, default) and model not in self.vercel_names:
            # A model other than the default is named by the catalog.
            aio.spawn(self._vercel_models(), on_error=lambda _: None)
        self._meter()

    def _unmapped(self):
        if self.watched is not None:
            root, handler = self.watched
            root.disconnect(handler)
            self.watched = None
        self._meter()

    def _meter(self):
        root = self.get_root()
        config = self.store.config
        wanted = None
        if (
            self.get_mapped()
            and root is not None
            and root.is_active()
            and config is not None
            and not self.store.dictating
            and config.microphone not in self.meter_failed
        ):
            wanted = config.microphone
        if wanted == self.meter_target:
            return
        if self.meter_task is not None:
            self.meter_task.cancel()
            self.meter_task = None
        self.meter_target = wanted
        self.microphone.meter.set_visible(False)
        if wanted is not None:
            self.meter_task = aio.spawn(
                self._read_levels(wanted), on_error=lambda _, m=wanted: self._meter_failed(m)
            )

    async def _read_levels(self, microphone):
        shown = 0.0
        async for value in levels(microphone):
            shown = max(value, shown * METER_DECAY)
            self.microphone.meter.set_value(shown)
            self.microphone.meter.set_visible(True)

    def _meter_failed(self, microphone):
        self.meter_failed.add(microphone)
        if self.meter_target == microphone:
            self.meter_task, self.meter_target = None, None
            self.microphone.meter.set_visible(False)

    # Updates

    def update(self, store):
        self.updating = True
        try:
            self._update(store)
        finally:
            self.updating = False
        self._meter()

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
            row.set_subtitle(widgets.escape(provider_subtitle(name, store, self.vercel_names)))
            has_key = store.keys.get(name, False)
            if row.shown != has_key:
                row.shown = has_key
                widgets.clear(row.action)
                if has_key:
                    if row.model is not None:
                        row.action.append(row.model)
                    row.action.append(row.more)
                else:
                    row.action.append(
                        widgets.button(
                            strings.PROVIDER_SET_UP,
                            lambda n=name: self._pick_provider(n),
                            style="suggested-action",
                        )
                    )
        if store.config is not None:
            self.microphone.show(*microphone_shown(self.sources, store.config.microphone))
