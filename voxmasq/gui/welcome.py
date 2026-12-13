"""The first run: Keymasq, transcription, push-to-talk, correction, and trying it.

It opens for a new user and from the menu, and can be skipped. Each step shows
what is set up already. The model download started in step 2 continues while
the user finishes, and the setup is selected once it is installed. A provider
without a key shows the same setup as its dialog on the Transcription page.
One-pass models skip the separate correction engine. The last step starts the
service, installing its unit when systemd has none.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import doclinks, engines, firstrun, models
from ..backends import BACKENDS
from ..locations import qwen_worker
from ..recording import CHECK_TEXT
from . import aio, correction, strings, widgets
from .keydialog import KeyForm, ProviderIntro
from .picker import Loaded, PickerDialog, PickerRow
from .pushtotalk import Capture, save
from .transcription import PROVIDERS, provider_subtitle
from .tryit import TryIt


def heading(title, detail=None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
    label = Gtk.Label(label=title, wrap=True, justify=Gtk.Justification.CENTER)
    label.add_css_class("title-2")
    box.append(label)
    box.detail = Gtk.Label(label=detail or "", wrap=True, justify=Gtk.Justification.CENTER)
    box.detail.add_css_class("dim-label")
    box.detail.set_visible(bool(detail))
    box.append(box.detail)
    box.title = label
    return box


def radio_row(title, subtitle, group):
    row = Adw.ActionRow(title=widgets.escape(title), subtitle=widgets.escape(subtitle or ""))
    row.radio = Gtk.CheckButton(valign=Gtk.Align.CENTER)
    if group is not None:
        row.radio.set_group(group)
    row.add_prefix(row.radio)
    row.set_activatable_widget(row.radio)
    return row


class Steps(Gtk.Box):
    """The step indicator: done, current, and later steps."""

    def __init__(self):
        super().__init__(spacing=4, halign=Gtk.Align.CENTER)
        self.items = []
        for index, name in enumerate(strings.SETUP_STEPS):
            item = Gtk.Box(spacing=4)
            if index:
                line = Gtk.Separator(valign=Gtk.Align.CENTER)
                line.set_size_request(10, -1)
                item.append(line)
            item.add_css_class("step")
            item.number = Gtk.Label(label=str(index + 1))
            item.number.add_css_class("step-number")
            item.append(item.number)
            item.label = Gtk.Label(label=name, ellipsize=3, width_chars=2)
            item.label.add_css_class("step-name")
            item.append(item.label)
            self.append(item)
            self.items.append(item)

    def show(self, current, done, route, narrow):
        for index, item in enumerate(self.items):
            item.set_visible(index in route)
            if index not in route:
                continue
            item.label.set_visible(not narrow or index == current)
            number = str(route.index(index) + 1)
            for name in ("current", "done"):
                item.remove_css_class(name)
            if index == current:
                item.add_css_class("current")
                item.number.set_label(number)
            elif index in done:
                item.add_css_class("done")
                item.number.set_label("✓")
            else:
                item.number.set_label(number)


class KeymasqStep(Gtk.Box):
    def __init__(self, welcome):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.CENTER)
        self.welcome = welcome
        self.icon = Gtk.Image(pixel_size=64)
        self.append(self.icon)
        self.title = heading(strings.SETUP_KEYMASQ_FOUND)
        self.append(self.title)
        self.buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.buttons.append(
            widgets.button(
                strings.KEYMASQ_GET, lambda: widgets.open_uri(self, strings.KEYMASQ_URL), link=True
            )
        )
        self.buttons.append(widgets.button(strings.KEYMASQ_CHECK, welcome.store.wake))
        self.append(self.buttons)

    def found(self, store):
        report = store.keymasq
        return bool(report and report["reachable"] and report["connected"])

    def ready(self, store):
        # Transcription can be set up while Keymasq is installed; push-to-talk waits.
        return store.keymasq is not None

    def update(self, store):
        report = store.keymasq
        found = self.found(store)
        self.icon.set_from_icon_name(
            "object-select-symbolic" if found else "dialog-warning-symbolic"
        )
        for name in ("success", "warning"):
            self.icon.remove_css_class(name)
        self.icon.add_css_class("success" if found else "warning")
        self.icon.set_visible(report is not None)
        if report is None:
            self.title.title.set_label(strings.KEYMASQ_CHECKING)
            self.title.detail.set_visible(False)
            self.buttons.set_visible(False)
        elif self.found(store):
            self.title.title.set_label(strings.SETUP_KEYMASQ_FOUND)
            self.title.detail.set_label(strings.SETUP_KEYMASQ_FOUND_DETAIL)
            self.title.detail.set_visible(True)
            self.buttons.set_visible(False)
        else:
            self.title.title.set_label(
                strings.SETUP_KEYMASQ_MISSING
                if not report["reachable"]
                else strings.KEYMASQ_DISCONNECTED
            )
            self.title.detail.set_label(
                strings.SETUP_KEYMASQ_MISSING_DETAIL
                if not report["reachable"]
                else strings.SETUP_KEYMASQ_DISCONNECTED_DETAIL
            )
            self.title.detail.set_visible(True)
            self.buttons.set_visible(True)

    def proceed_label(self, store):
        return strings.SETUP_CONTINUE

    async def proceed(self, store):
        return True


class TranscriptionStep(Gtk.Box):
    def __init__(self, welcome):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.welcome = welcome
        store = welcome.store
        self.local_available = qwen_worker() is not None
        self.title = heading(strings.SETUP_WHERE)
        self.append(self.title)

        cards = Gtk.Box(spacing=10, homogeneous=True)
        self.local_card = self._card(strings.LOCAL_GROUP, strings.LOCAL_DESCRIPTION, None)
        self.provider_card = self._card(
            strings.PROVIDER_GROUP, strings.PROVIDER_DESCRIPTION, self.local_card
        )
        self.local_card.set_sensitive(self.local_available)
        cards.append(self.local_card)
        cards.append(self.provider_card)
        self.append(cards)

        self.lists = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE, hhomogeneous=False
        )
        self.lists.set_vhomogeneous(False)
        local = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        local.add_css_class("boxed-list")
        self.choice_rows = {}
        group = None
        for choice in models.CHOICES:
            row = radio_row(choice.label, "", group)
            group = group or row.radio
            row.radio.connect("toggled", lambda r, c=choice: r.get_active() and self._pick(c))
            local.append(row)
            self.choice_rows[choice] = row
        local_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        local_box.append(local)
        self.note = Gtk.Label(label=strings.SETUP_PRESELECTED, wrap=True, xalign=0)
        self.note.add_css_class("dim-label")
        self.note.add_css_class("caption")
        local_box.append(self.note)
        self.lists.add_named(local_box, "local")

        providers = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        providers.add_css_class("boxed-list")
        self.provider_rows = {}
        group = None
        for name in PROVIDERS:
            row = radio_row(BACKENDS[name].provider, "", group)
            group = group or row.radio
            row.radio.connect("toggled", lambda r, n=name: r.get_active() and self._pick(n))
            providers.append(row)
            self.provider_rows[name] = row
        self.form_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        provider_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        provider_box.append(providers)
        provider_box.append(self.form_slot)
        self.lists.add_named(provider_box, "provider")
        self.append(self.lists)

        self.local_card.connect("toggled", lambda b: b.get_active() and self._mode("local"))
        self.provider_card.connect("toggled", lambda b: b.get_active() and self._mode("provider"))
        self.choice = None
        self.provider = None
        self.form = None
        self.preselected = False
        aio.spawn(self._preselect(store))

    def _card(self, title, description, group):
        button = Gtk.ToggleButton()
        button.add_css_class("card")
        button.add_css_class("choice-card")
        if group is not None:
            button.set_group(group)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        label = Gtk.Label(label=title, xalign=0)
        label.add_css_class("heading")
        box.append(label)
        detail = Gtk.Label(label=description, xalign=0, wrap=True)
        detail.add_css_class("dim-label")
        detail.add_css_class("caption")
        box.append(detail)
        button.set_child(box)
        return button

    async def _preselect(self, store):
        """What the configuration holds, else the setup that fits this computer."""
        await store.loaded.wait()
        config = store.config
        current = None
        if config is not None and config.backend == "qwen-local":
            current = models.choice_for(config.options("qwen-local"))
        elif config is not None and config.backend in PROVIDERS:
            current = config.backend
        if current is None and self.local_available:
            current = await firstrun.suggested_choice()
        if current is None:
            current = PROVIDERS[0]
        self.preselected = True
        if isinstance(current, str):
            self.provider_card.set_active(True)
            self.provider_rows[current].radio.set_active(True)
        else:
            self.local_card.set_active(True)
            self.choice_rows[current].radio.set_active(True)
        self.welcome.refresh()

    def _mode(self, mode):
        self.lists.set_visible_child_name(mode)
        self.title.title.set_label(strings.SETUP_WHERE)
        self.welcome.refresh()

    def _pick(self, value):
        if isinstance(value, str):
            self.provider = value
            widgets.clear(self.form_slot)
            self.form = None
            if BACKENDS[value].api_key_env and not self.welcome.store.keys.get(value):
                self.form_slot.append(ProviderIntro(value, self.welcome.store))
                self.form = KeyForm(value, self.welcome.store.config)
                self.form.entry.connect("changed", lambda *_: self.welcome.refresh())
                self.form_slot.append(self.form)
        else:
            self.choice = value
        self.welcome.refresh()

    def mode(self):
        return self.lists.get_visible_child_name()

    def backend(self):
        # A local download might not have replaced the old backend yet.
        return "qwen-local" if self.mode() == "local" else self.provider

    def update(self, store):
        # Only a model that is not installed yet downloads while the user goes on.
        self.note.set_visible(
            self.choice is not None and not store.models.get(self.choice.model, {}).get("installed")
        )
        for choice, row in self.choice_rows.items():
            status = store.models.get(choice.model, {})
            kind, size = models.MODELS[choice.model].kind, models.size_text(choice.size)
            if status.get("installed"):
                text = strings.MODEL_DOWNLOADED.format(kind=kind, size=size)
            elif choice.device == "cpu":
                text = strings.MODEL_SIZE_CPU.format(kind=kind, size=size)
            else:
                text = strings.MODEL_SIZE.format(kind=kind, size=size)
            row.set_subtitle(widgets.escape(text))
        for name, row in self.provider_rows.items():
            row.set_subtitle(widgets.escape(provider_subtitle(name, store)))

    def ready(self, store):
        if not self.preselected or store.config is None:
            return False
        if self.mode() == "local":
            return self.choice is not None
        if self.provider is None:
            return False
        return (
            not BACKENDS[self.provider].api_key_env
            or store.keys.get(self.provider)
            or bool(self.form and self.form.key().strip())
        )

    def proceed_label(self, store):
        if self.mode() == "provider" and self.form is not None:
            return strings.SETUP_CHECK_CONTINUE
        return strings.SETUP_CONTINUE

    async def proceed(self, store):
        if self.mode() == "local":
            if store.models.get(self.choice.model, {}).get("installed"):
                await store.select_choice(self.choice)
            else:
                # Continues while the user finishes; selected once installed.
                store.forget_pending(keep=self.choice.model)
                store.download(self.choice.model, select=self.choice)
            return True
        store.forget_pending()
        if self.form is None:
            await store.select_backend(self.provider)
            return True
        return await self.form.check_and_save(store) is None


class PushStep(Gtk.Box):
    def __init__(self, welcome):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.welcome = welcome
        self.append(heading(strings.PTT_QUESTION, strings.PTT_KINDS))
        self.capture = Capture(welcome.store, lambda _: welcome.refresh())
        self.append(self.capture)
        self.message = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False)
        self.append(self.message)
        note = Gtk.Label(label=strings.PTT_NOTE, wrap=True, justify=Gtk.Justification.CENTER)
        note.add_css_class("dim-label")
        note.add_css_class("caption")
        self.append(note)
        self.shown = False

    def _ours(self, store):
        return next((b for b in store.bindings if b.profile == "Voxmasq"), None)

    def update(self, store):
        ours = self._ours(store)
        reachable = bool(store.keymasq and store.keymasq["reachable"])
        if not self.shown and ours is not None:
            self.shown = True
            self.capture.show_input(ours.input)
        changed = ours is not None and not ours.ours
        elsewhere = [b for b in store.bindings if b.enabled and b.profile != "Voxmasq"]
        self.capture.set_visible(reachable and not changed)
        if not reachable:
            self.message.set_label(f"{strings.KEYMASQ_MISSING}. {strings.KEYMASQ_MISSING_DETAIL}")
        elif changed:
            self.message.set_label(strings.PTT_CHANGED_BY_USER)
        elif elsewhere and ours is None:
            self.message.set_label(strings.PTT_HOLD.format(key=elsewhere[0].input.title))
        self.message.set_visible(not reachable or changed or bool(elsewhere and ours is None))

    def ready(self, store):
        return True

    def _pending(self, store):
        ours = self._ours(store)
        value = self.capture.input
        if value is None or not self.capture.get_visible():
            return None
        if ours is not None and (ours.input.hardware_id, ours.input.button) == (
            value.hardware_id,
            value.button,
        ):
            return None
        return value

    def proceed_label(self, store):
        return strings.PTT_CREATE if self._pending(store) else strings.SETUP_CONTINUE

    async def proceed(self, store):
        value = self._pending(store)
        if value is None:
            return True
        error = await save(store, value)
        if error:
            self.message.set_label(error)
            self.message.set_visible(True)
            return False
        return True


class CorrectionStep(Gtk.Box):
    """Choose live typing or check an installed engine before saving it."""

    def __init__(self, welcome):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.welcome = welcome
        self.append(heading(strings.SETUP_DELIVERY))
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        self.append(rows)
        self.correct = radio_row(strings.SETUP_CORRECT, strings.SETUP_CORRECT_DETAIL, None)
        self.live = radio_row(strings.SETUP_LIVE, strings.SETUP_LIVE_DETAIL, self.correct.radio)
        self.engine = Adw.ComboRow(title=strings.CORRECTION_ENGINE)
        self.model = PickerRow(strings.CORRECTION_MODEL, self._open_models)
        self.deepseek = Adw.ActionRow(
            title=strings.SETUP_DEEPSEEK, subtitle=strings.SETUP_DEEPSEEK_DETAIL, visible=False
        )
        self.deepseek_models = []
        select = widgets.button(strings.SETUP_DEEPSEEK_CHOOSE, self._choose_deepseek)
        self.deepseek.add_suffix(select)
        self.deepseek.set_activatable_widget(select)
        self.model_key = None
        self.listing = None
        self.pi_choice = None
        self.selected_model = None
        rows.append(self.correct)
        rows.append(self.engine)
        rows.append(self.model)
        rows.append(self.deepseek)
        rows.append(self.live)
        self.model_note = widgets.caption()
        self.append(self.model_note)
        self.install = widgets.button(
            strings.SETUP_INSTALL_ENGINE,
            lambda: widgets.open_uri(self, doclinks.url(*doclinks.CORRECTION)),
            link=True,
        )
        self.append(self.install)
        self.privacy = widgets.caption()
        self.append(self.privacy)
        self.waiting = widgets.caption()
        self.append(self.waiting)
        self.error = Gtk.Label(wrap=True, xalign=0, selectable=True, visible=False)
        self.error.add_css_class("error")
        self.append(self.error)
        self.without = widgets.button(strings.SETUP_WITHOUT, self._without, style="pill")
        self.without.set_halign(Gtk.Align.CENTER)
        self.without.set_visible(False)
        self.append(self.without)
        self.installed = None
        self.updating = False
        self.correct.radio.connect("toggled", self._changed)
        self.engine.connect("notify::selected", self._changed)

    def _changed(self, *_):
        if not self.updating:
            self.error.set_visible(False)
            self.without.set_visible(False)
            self.welcome.refresh()

    def _without(self):
        self.live.radio.set_active(True)
        self.welcome._next()

    def _engine(self):
        if self.correct.radio.get_active() and self.installed:
            return self.installed[self.engine.get_selected()]
        return None

    def _open_models(self):
        _, command, _ = self.model_key
        correction.model_picker(
            "pi",
            command,
            self.selected_model,
            listing=self.listing,
            on_pick=self._pick_model,
            setup=True,
        ).present(self.welcome.window)

    def _pick_model(self, value):
        self.pi_choice = value
        # A picker opened after a login failure may have obtained a fresh list.
        if self.listing["error"]:
            self.model_key = None
        self._changed()

    def _set_deepseek_options(self, listing):
        self.deepseek_models = firstrun.deepseek_models(listing)
        title = strings.SETUP_DEEPSEEK
        action = strings.SETUP_DEEPSEEK_CHOOSE
        if len(self.deepseek_models) == 1:
            title = correction.model_name(listing, "pi", self.deepseek_models[0]["id"])
            action = strings.SETUP_DEEPSEEK_SELECT
        self.deepseek.set_title(widgets.escape(title))
        self.deepseek.get_activatable_widget().set_label(action)

    def _choose_deepseek(self):
        if len(self.deepseek_models) == 1:
            self._pick_model(self.deepseek_models[0]["id"])
            return

        listing = {**self.listing, "models": self.deepseek_models}

        async def load():
            _, items = correction.model_items(listing, "pi", None)
            return Loaded(items)

        PickerDialog(
            strings.SETUP_DEEPSEEK,
            fixed=[],
            load=load,
            current=None,
            on_pick=self._pick_model,
            loading=strings.MODEL_LOADING.format(engine="pi"),
        ).present(self.welcome.window)

    def _update_model(self, config):
        engine = self._engine()
        self.model.set_visible(engine == "pi")
        self.model_note.set_visible(False)
        self.engine.set_subtitle("")
        if engine is None:
            self.deepseek.set_visible(False)
            return
        # A custom command and model belong to the configured engine only.
        saved = config.correction if engine == config.value("correction", "engine") else {}
        key = (engine, saved.get("command") or engine, saved.get("model"))
        if self.model_key != key:
            self.model_key = key
            self.listing = None
            self.selected_model = None
            self.deepseek_models = []

            async def load():
                listing = await engines.offered(*key)
                if key == self.model_key:
                    self.listing = listing
                    if engine == "pi":
                        self._set_deepseek_options(listing)
                    self.welcome.refresh()

            aio.spawn(load())
        offer_deepseek = False
        if self.listing is None:
            label = strings.MODEL_LOADING.format(engine=strings.ENGINE_NAMES[engine])
        else:
            current = self.pi_choice if engine == "pi" and self.pi_choice else key[2]
            self.selected_model = firstrun.suggested_model(engine, current, self.listing)
            label = (
                correction.model_name(self.listing, engine, self.selected_model)
                if self.selected_model
                else strings.MODEL_CHOOSE
            )
            note = self.listing["error"] or self.listing["note"]
            offer_deepseek = bool(self.deepseek_models) and not current and not note
            if note:
                self.model_note.set_label(note)
                self.model_note.set_visible(True)
        self.deepseek.set_visible(offer_deepseek)
        if engine == "pi":
            self.model.show(label)
            self.model.set_sensitive(self.listing is not None)
        else:
            self.engine.set_subtitle(widgets.escape(label))

    def _update_engines(self, store):
        found = correction.engines_found(store)
        installed = [name for name in strings.ENGINE_ORDER if found.get(name)]
        if installed == self.installed:
            return
        selected = self._engine()
        if self.installed is None or (selected and selected not in installed):
            selected = firstrun.suggested_engine(store.config, installed)
        self.installed = installed
        self.updating = True
        try:
            self.engine.set_model(Gtk.StringList.new([strings.ENGINE_NAMES[n] for n in installed]))
            if selected:
                self.engine.set_selected(installed.index(selected))
                self.correct.radio.set_active(True)
            else:
                self.live.radio.set_active(True)
        finally:
            self.updating = False
        self.error.set_visible(False)
        self.without.set_visible(False)
        self.correct.set_sensitive(bool(installed))
        self.correct.set_subtitle(
            strings.SETUP_CORRECT_DETAIL if installed else strings.SETUP_NO_ENGINE
        )

    def update(self, store):
        if store.config is None or store.correction is None or self.welcome.busy:
            return
        self._update_engines(store)
        checking = self.correct.radio.get_active()
        self.engine.set_visible(checking)
        if self.welcome.step_widgets[self.welcome.current] is self:
            self._update_model(store.config)
        self.install.set_visible(not self.installed or self.error.get_visible())
        backend = self.welcome.transcription.backend()
        if backend is None:
            return
        if backend == "qwen-local":
            privacy = strings.SETUP_AUDIO_LOCAL if checking else strings.SETUP_LIVE_LOCAL
        else:
            privacy = strings.SETUP_AUDIO_HOSTED.format(provider=BACKENDS[backend].provider)
        if checking:
            privacy += " " + strings.SETUP_CHECK_PRIVACY
        self.privacy.set_label(privacy)
        # A previous hosted backend remains active until the local model is
        # installed. Don't invite a test that would send audio to that provider.
        switching = backend == "qwen-local" and store.config.backend != backend
        self.waiting.set_visible(switching)
        if switching and self.welcome.transcription.choice:
            entry = store.downloads.get(self.welcome.transcription.choice.model)
            if entry and entry.error:
                self.waiting.set_label(strings.MODEL_FAILED.format(error=entry.error))
            else:
                self.waiting.set_label(strings.SETUP_SWITCH_LOCAL)

    def ready(self, store):
        return (
            self.installed is not None
            and store.config is not None
            and (self._engine() is None or self.selected_model is not None)
            and not self.waiting.get_visible()
        )

    def proceed_label(self, store):
        if self._engine() is None:
            return strings.SETUP_CONTINUE
        if self.welcome.busy:
            return strings.CORRECTION_CHECKING
        return strings.SETUP_RETRY if self.error.get_visible() else strings.SETUP_CHECK_CONTINUE

    async def proceed(self, store):
        engine = self._engine()
        if engine is None:
            await store.change_correction(enabled=False)
            return True
        choice = {"enabled": True, "engine": engine, "model": self.selected_model}
        try:
            result = await correction.correct(store, CHECK_TEXT, candidate=choice)
            error = result.get("error")
        except (ValueError, RuntimeError, OSError) as exc:
            error = aio.message(exc)
        if error:
            hint = engines.advice(engine, error)
            self.error.set_label(error + (f"\n{hint}" if hint else ""))
            self.error.set_visible(True)
            self.without.set_visible(True)
            return False
        await store.change_correction(**choice)
        return True


class TryStep(Gtk.Box):
    def __init__(self, welcome):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.welcome = welcome
        self.title = heading(strings.SETUP_TRY_TITLE)
        self.append(self.title)
        self.status = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=False)
        self.spinner = Adw.Spinner()
        self.status_label = Gtk.Label(wrap=True)
        self.status.append(self.spinner)
        self.status.append(self.status_label)
        self.append(self.status)
        self.append(TryIt(welcome.window, welcome.store))
        self.starting = False
        self.connect("map", lambda *_: self._start_service())

    def _start_service(self):
        store = self.welcome.store
        # A service that is starting is left to finish.
        if self.starting or store.service is None or store.service.state == "starting":
            return
        if store.service.action is None:
            return
        self.starting = True
        self.status.set_visible(True)
        self.spinner.set_visible(True)
        self.status_label.set_label(strings.SETUP_SERVICE_STARTING)

        async def run():
            try:
                await store.fix_service(store.service.action)
                self.status.set_visible(False)
            except (RuntimeError, OSError) as error:
                self.spinner.set_visible(False)
                self.status_label.set_label(
                    strings.SETUP_SERVICE_FAILED.format(error=aio.message(error))
                )
            finally:
                self.starting = False

        aio.spawn(run())

    def update(self, store):
        if store.config is None:
            return
        send = store.config.instructions.get("send", {})
        example = store.config.value("correction", "enabled") and "send" in send.get("say", ())
        detail = strings.SETUP_EXAMPLE if example else strings.SETUP_PLAIN_EXAMPLE
        backend = BACKENDS[store.config.backend]
        if backend.one_pass:
            # There was no correction step to explain where the recording goes.
            privacy = strings.SETUP_AUDIO_HOSTED.format(provider=backend.provider)
            if store.config.value("correction", "enabled"):
                privacy += " " + strings.SETUP_ONE_PASS
            detail = privacy + "\n" + detail
        self.title.detail.set_label(detail)
        self.title.detail.set_visible(True)

    def ready(self, store):
        return True

    def proceed_label(self, store):
        return strings.SETUP_FINISH

    async def proceed(self, store):
        return True


class Welcome(Adw.Bin):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        view = Adw.ToolbarView()
        self.set_child(view)
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title=strings.SETUP_TITLE))
        self.skip = widgets.button(strings.SETUP_SKIP, window.finish_setup, style="flat")
        header.pack_end(self.skip)
        view.add_top_bar(header)

        self.steps = Steps()
        self.pages = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
            vhomogeneous=False,
            hhomogeneous=False,
        )
        self.transcription = TranscriptionStep(self)
        self.correction = CorrectionStep(self)
        self.step_widgets = [
            KeymasqStep(self),
            self.transcription,
            PushStep(self),
            self.correction,
            TryStep(self),
        ]
        for index, widget in enumerate(self.step_widgets):
            self.pages.add_named(widget, str(index))
        self.current = 0
        self.done = set()
        self.busy = False

        self.back = widgets.button(strings.SETUP_BACK, self._back, style="pill")
        self.next = widgets.button(strings.SETUP_CONTINUE, self._next, style="pill")
        self.next.add_css_class("suggested-action")
        buttons = Gtk.Box(margin_top=12)
        buttons.append(self.back)
        buttons.append(Gtk.Box(hexpand=True))
        buttons.append(self.next)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.CENTER)
        for side, margin in (("top", 18), ("bottom", 18), ("start", 12), ("end", 12)):
            getattr(box, f"set_margin_{side}")(margin)
        box.append(self.steps)
        box.append(self.pages)
        box.append(buttons)
        clamp = Adw.Clamp(maximum_size=620, child=box)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(clamp)
        view.set_content(scrolled)
        store.listen(self.refresh)
        self.refresh()

    def refresh(self, _store=None):
        store = self.store
        for widget in self.step_widgets:
            widget.update(store)
        step = self.step_widgets[self.current]
        backend = self.transcription.backend()
        one_pass = backend is not None and BACKENDS[backend].one_pass
        self.route = [
            i
            for i, widget in enumerate(self.step_widgets)
            if widget is not self.correction or not one_pass
        ]
        self.steps.show(self.current, self.done, self.route, self.window.narrow)
        self.pages.set_visible_child_name(str(self.current))
        self.back.set_visible(self.current > 0)
        self.back.set_sensitive(not self.busy)
        self.skip.set_sensitive(not self.busy)
        self.pages.set_sensitive(not self.busy)
        self.next.set_label(step.proceed_label(store))
        self.next.set_sensitive(not self.busy and bool(step.ready(store)))

    def _back(self):
        if self.current > 0 and not self.busy:
            self.current = self.route[self.route.index(self.current) - 1]
            self.refresh()

    def _next(self):
        step = self.step_widgets[self.current]
        if self.busy or not step.ready(self.store):
            return
        self.busy = True
        self.refresh()

        async def run():
            try:
                moved = await step.proceed(self.store)
            finally:
                self.busy = False
            if moved:
                self.done.add(self.current)
                if self.current == len(self.step_widgets) - 1:
                    self.window.finish_setup()
                    return
                self.current = self.route[self.route.index(self.current) + 1]
            self.refresh()

        def failed(error):
            self.window.toast(aio.message(error))
            self.refresh()

        aio.spawn(run(), on_error=failed)
