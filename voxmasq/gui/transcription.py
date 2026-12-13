"""Transcription: the microphone, with its level, and where speech is transcribed.

The microphone comes first, with a meter that shows its level while the page
shows, the app has the focus, and no dictation runs, so the user sees it hears
them. The meter keeps its place while it rests, so nothing below it moves.
Picking a local setup whose model is installed selects it at once; otherwise
the model downloads first and the setup is selected when it is installed, as `voxmasq model use` does. Picking a provider without a key opens
its setup. Expanding a provider shows its settings without selecting it.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import doclinks, firstrun, models
from ..audio import levels, microphones
from ..backends import BACKENDS, vercel
from ..locations import qwen_worker
from . import aio, strings, widgets
from .keydialog import KeyDialog
from .picker import Item, Loaded, PickerDialog, PickerRow

# The order providers are listed in.
PROVIDERS = (
    "vercel-api",
    "openai-api",
    "openai-responses",
    "openai-codex",
    "gemini-api",
    "muse-api",
    "inworld-api",
    "voxtral-api",
)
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


def provider_subtitle(name, store):
    """The provider's model and whether it has a key."""
    model = store.model_name(name)
    if name == "openai-codex":
        return strings.CODEX_AUDIO.format(model=model)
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
        # Always shown, so the rows below never move; empty and dimmed while it rests.
        self.meter = Gtk.LevelBar(min_value=0, max_value=1, margin_top=6)
        self.meter.add_css_class("microphone-level")
        self.rest()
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

    def level(self, value):
        self.meter.set_value(value)
        self.meter.remove_css_class("resting")

    def rest(self):
        self.meter.set_value(0)
        self.meter.add_css_class("resting")


class CodexSpeedRow(widgets.ToggleRow):
    """Query the dictation executable when its settings become visible."""

    def __init__(self, on_change, picker):
        super().__init__(strings.PROVIDER_SPEED, {}, on_change, strings.CODEX_SPEED_LOADING)
        self.picker = picker
        self.picker.models = None
        self.picker.set_sensitive(False)
        self.model = None
        self.command = self.saved = self.task = self.speeds = None
        self.connect("map", lambda *_: self._load())
        self.connect("unmap", lambda *_: self._stop())

    def _stop(self):
        if self.task:
            self.task.cancel()
            self.task = None

    def _load(self):
        if not self.command or not self.get_mapped():
            return
        from ..backends import openai_codex

        self._stop()
        self.speeds = None
        self.picker.models = None
        self.picker.set_sensitive(False)
        self.set_options({})
        self.set_subtitle(strings.CODEX_SPEED_LOADING)

        async def run():
            self.picker.models = await openai_codex.audio_models(self.command, self.model)
            self.picker.set_sensitive(bool(self.picker.models))
            self._show_speed()

        def failed(error):
            if self.task is task:
                self.set_subtitle(strings.CODEX_SPEED_FAILED.format(error=aio.message(error)))

        self.task = task = aio.spawn(run(), on_error=failed)

    def update(self, options, narrow):
        self.narrow = narrow
        self.model = options["model"]
        self.saved = options["speed"]
        if self.command != options["command"]:
            self.command = options["command"]
            self._load()
        self._show_speed()

    def _show_speed(self):
        if self.picker.models is None:
            return
        if not self.picker.models:
            self.set_subtitle(strings.CODEX_MODEL_EMPTY)
            return
        model = self.picker.models.get(self.model)
        if model is None:
            self.speeds = None
            self.set_options({})
            self.set_subtitle(strings.CODEX_MODEL_MISSING)
            return
        if self.speeds != model["speeds"]:
            self.speeds = model["speeds"]
            self.set_options({key: strings.SPEEDS[key] for key in self.speeds})
        # All three labels need a full line even with the sidebar expanded.
        self.set_narrow(self.narrow or len(self.speeds) > 2)
        if self.saved not in self.speeds:
            fallback = "fast" if self.saved == "ultrafast" and "fast" in self.speeds else "standard"
            self.set_value(None)
            self.set_subtitle(
                strings.CODEX_SPEED_FALLBACK.format(
                    saved=strings.SPEEDS[self.saved], fallback=strings.SPEEDS[fallback]
                )
            )
        else:
            self.set_value(self.saved)
            self.set_subtitle(
                strings.CODEX_SPEED_USAGE if len(self.speeds) > 1 else strings.CODEX_SPEED_STANDARD
            )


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
        self.focus = widgets.AppFocus(self, self._meter)

        local = described_group(
            strings.LOCAL_GROUP, strings.LOCAL_ABOUT, (strings.LOCAL_DOCS, doclinks.LOCAL_MODELS)
        )
        self.add(local)
        self.choices = {}
        self.recommended = None
        self.probed = False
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
        self.providers = {name: self._provider(name) for name in PROVIDERS}
        self.current = None
        for row in self.providers.values():
            hosted.add(row)

        self.connect("map", lambda *_: self._mapped())
        self.connect("unmap", lambda *_: self._unmapped())
        store.listen(self.update)

    def _radio(self, on_pick):
        radio = Gtk.CheckButton(valign=Gtk.Align.CENTER)
        if self.group is None:
            self.group = radio
        else:
            radio.set_group(self.group)
        radio.connect("toggled", lambda button: button.get_active() and self._picked(on_pick))
        return radio

    def _row(self, title, on_pick):
        row = Adw.ActionRow(title=widgets.escape(title))
        row.radio = self._radio(on_pick)
        row.add_prefix(row.radio)
        row.set_activatable_widget(row.radio)
        # Buttons wrap onto a second line on a narrow window.
        row.suffixes = Adw.WrapBox(
            child_spacing=6,
            line_spacing=6,
            valign=Gtk.Align.CENTER,
            halign=Gtk.Align.END,
            align=1.0,
        )
        row.add_suffix(row.suffixes)
        row.shown = None
        return row

    def _provider(self, name):
        """Opening a provider's settings is independent of choosing it for dictation."""
        spec = BACKENDS[name]
        row = Adw.ExpanderRow(title=widgets.escape(spec.provider))
        row.radio = self._radio(lambda: self._pick_provider(name))
        row.add_prefix(row.radio)

        row.options = {}

        def save_option(field, value):
            if self.store.config is not None:
                save = self.store.change_backend(name, **{field: value})
                aio.spawn(self._apply(save), on_error=self._failed)

        def add_option(field, title, labels, subtitle=None):
            def change(value):
                save_option(field, value)

            choices = {key: labels[key] for key in spec.fields[field].choices}
            option = (
                CodexSpeedRow(change, row.model)
                if name == "openai-codex"
                else widgets.ToggleRow(title, choices, change, subtitle)
            )
            row.options[field] = (option, choices)
            row.add_row(option)

        if name == "vercel-api":
            row.model = PickerRow(strings.PROVIDER_MODEL, self._open_vercel_models)
            row.add_row(row.model)
        if spec.one_pass:
            row.model = PickerRow(strings.PROVIDER_MODEL, lambda: self._open_audio_models(name))
            row.add_row(row.model)
            add_option("speed", strings.PROVIDER_SPEED, strings.SPEEDS, strings.RESPONSES_SPEED)
        if "region" in spec.fields:
            add_option("region", strings.KEY_REGION, strings.KEY_REGIONS)
        if "mode" in spec.fields:
            row.smart = widgets.switch_row(
                strings.KEY_SMART,
                lambda active: save_option("mode", "smart" if active else "verbatim"),
                strings.KEY_SMART_ABOUT,
            )
            row.add_row(row.smart)

        actions = Adw.WrapBox(
            child_spacing=6,
            line_spacing=6,
            margin_start=12,
            margin_end=12,
            margin_top=8,
            margin_bottom=8,
        )
        if spec.api_key_env:
            row.key = widgets.button(strings.KEY_ADD, lambda: self._ask_key(name, select=False))
            actions.append(row.key)
            row.remove_key = widgets.button(
                strings.KEY_REMOVE, lambda: self._remove_key(name), style="flat"
            )
            row.remove_key.add_css_class("destructive-action")
            actions.append(row.remove_key)
            actions.append(
                widgets.button(
                    strings.PROVIDER_CONSOLE,
                    lambda: widgets.open_uri(self, spec.console),
                    link=True,
                )
            )
        else:
            actions.append(widgets.caption(strings.CODEX_UPLOAD))
        url = doclinks.url(*doclinks.backend(name))
        actions.append(
            widgets.button(
                strings.PROVIDER_DOCS_LINK, lambda: widgets.open_uri(self, url), link=True
            )
        )
        row.add_row(Adw.PreferencesRow(child=actions, activatable=False, focusable=False))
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
        if not BACKENDS[name].api_key_env or self.store.keys.get(name):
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

    def _open_audio_models(self, name):
        if self.store.config is None:
            return
        current = self.store.config.options(name)["model"]
        provider = BACKENDS[name].provider
        other = note = None
        if name == "openai-codex":
            found = self.providers[name].model.models
            note = strings.CODEX_MODEL_HINT
        else:
            from ..backends import openai_responses

            found = openai_responses.audio_models(current)
            other = (strings.MODEL_OTHER, strings.RESPONSES_MODEL_HINT)

        async def load():
            return Loaded(
                [
                    Item(key, entry["name"], key if entry["name"] != key else "")
                    for key, entry in found.items()
                ],
                note,
            )

        def pick(model):
            change = self.store.change_backend(name, model=model)
            aio.spawn(self._apply(change), on_error=self._failed)

        PickerDialog(
            strings.OPENAI_MODEL_TITLE.format(provider=provider),
            fixed=[],
            load=load,
            current=current,
            on_pick=pick,
            loading=strings.MODEL_LOADING.format(engine=provider),
            other=other,
        ).present(self.window)

    # Vercel AI Gateway's model

    def _open_vercel_models(self):
        if self.store.config is None:
            return
        current = self.store.config.options("vercel-api")["model"]

        async def load():
            try:
                found = await self.store.vercel_models()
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
        name = self.store.vercel_names.get(model, model)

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

    # The level meter. It reads only while the page shows, the app has the focus, and
    # no dictation runs, and rests empty and dimmed otherwise and when the level
    # cannot be read.

    def _mapped(self):
        if self.choices and not self.probed:
            self.probed = True

            async def recommend():
                self.recommended = await firstrun.suggested_choice()
                self.update(self.store)

            aio.spawn(recommend())
        self.meter_failed.clear()
        self.focus.watch()
        aio.spawn(self._load_microphones())
        self._meter()

    def _unmapped(self):
        self.focus.unwatch()
        self._meter()

    def _meter(self):
        config = self.store.config
        wanted = None
        if (
            self.get_mapped()
            and self.focus.active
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
        self.microphone.rest()
        if wanted is not None:
            self.meter_task = aio.spawn(
                self._read_levels(wanted), on_error=lambda _, m=wanted: self._meter_failed(m)
            )

    async def _read_levels(self, microphone):
        shown = 0.0
        async for value in levels(microphone):
            shown = max(value, shown * METER_DECAY)
            self.microphone.level(shown)

    def _meter_failed(self, microphone):
        self.meter_failed.add(microphone)
        if self.meter_target == microphone:
            self.meter_task, self.meter_target = None, None
            self.microphone.rest()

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
            if (
                choice == self.recommended
                and current == "qwen-local"
                and not progress
                and not (store.recognition and store.recognition.ready)
            ):
                subtitle = strings.LOCAL_RECOMMENDED.format(detail=subtitle)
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
                    remove = widgets.button(
                        strings.MODEL_REMOVE, lambda c=choice: self._remove(c), style="flat"
                    )
                    remove.add_css_class("destructive-action")
                    row.action.append(remove)
        for name, row in self.providers.items():
            row.radio.set_active(current == name)
            if current == name and current != self.current:
                row.set_expanded(True)
            spec = BACKENDS[name]
            model = store.model_name(name)
            label = strings.PROVIDER_USE.format(model=model, provider=spec.provider)
            row.radio.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if spec.api_key_env:
                has_key = store.keys.get(name, False)
                row.key.set_label(strings.KEY_CHANGE if has_key else strings.KEY_ADD)
                row.remove_key.set_visible(has_key)
            if "model" in spec.fields:
                row.model.show(model)
            subtitle = (
                strings.CODEX_PLAN.format(model=model)
                if name == "openai-codex"
                else provider_subtitle(name, store)
            )
            if store.config is not None:
                options = store.config.options(name)
                if "mode" in spec.fields:
                    row.smart.set_visible(name != "vercel-api" or vercel.google(options["model"]))
                    row.smart.set_value(options["mode"] == "smart")
                for field, (option, labels) in row.options.items():
                    if isinstance(option, CodexSpeedRow):
                        option.update(options, self.window.narrow)
                    else:
                        option.set_narrow(self.window.narrow)
                        option.set_value(options[field])
                    subtitle = strings.PROVIDER_OPTION.format(
                        detail=subtitle, value=labels[options[field]]
                    )
            row.set_subtitle(widgets.escape(subtitle))
        self.current = current
        if store.config is not None:
            self.microphone.show(*microphone_shown(self.sources, store.config.microphone))
