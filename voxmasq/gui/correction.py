"""Correction: whether the correction pass runs, with which engine and model, and
whether it works.

The engines are separate tools the user installs and logs into; the page says
which are installed and links to their setup. "Check correction" runs one
correction in the daemon, or here when no daemon answers, as `voxmasq correction
check` does.
"""

import asyncio
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import configure
from ..config import ENGINES, SPEEDS
from ..recording import CHECK_TEXT, daemon_correction, local_correction
from . import aio, strings, widgets

# One correction at a time without the daemon: see `correct`.
LOCAL = threading.Lock()


def engines_found(store):
    """Whether each engine's command is found, as the daemon or this app sees it."""
    report = store.correction or {}
    found = {name: info["found"] for name, info in (report.get("engines") or {}).items()}
    if report.get("engine") and "found" in report:
        found[report["engine"]] = report["found"]
    return found


def model_options(engine, current):
    """The models offered for `engine` as (value, label); `default` is the engine's
    default, and a model set in the file that is not offered is kept."""
    options = [("default", strings.MODEL_DEFAULT)]
    options += list(strings.ENGINE_MODELS.get(engine, {}).items())
    if current and current not in dict(options) and current != ENGINES[engine][0]:
        options.append((current, current))
    options.append(("other", strings.MODEL_OTHER))
    return options


async def correct(store, text, names=()):
    """Correct text in the daemon, or here in a thread when no daemon answers."""
    result = await daemon_correction(store.config_path, text, names)
    if result is not None:
        return result
    config = store.config

    def run():
        # Both pages may check at once, and every run here shares the one Codex
        # server, which belongs to the loop that started it.
        with LOCAL:
            return asyncio.run(local_correction(config, store.config_path, text, names))

    return await aio.blocking(run)


class ModelDialog(Adw.AlertDialog):
    """Asks for any model the engine accepts."""

    def __init__(self, engine, current, on_done):
        name = strings.ENGINE_NAMES.get(engine, engine)
        super().__init__(
            heading=strings.MODEL_DIALOG, body=strings.MODEL_DIALOG_HINT.format(engine=name)
        )
        self.entry = Adw.EntryRow(
            title=strings.MODEL_FIELD, text=current or "", activates_default=True
        )
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        rows.append(self.entry)
        self.set_extra_child(rows)
        self.add_response("cancel", strings.CANCEL)
        self.add_response("save", strings.SAVE)
        self.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        self.set_default_response("save")

        def respond(_, response):
            text = self.entry.get_text().strip()
            on_done(text if response == "save" and text else None)

        self.connect("response", respond)


class CorrectionPage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.updating = False

        switch = Adw.PreferencesGroup()
        self.add(switch)
        self.enabled = widgets.switch_row(
            strings.CORRECTION_SWITCH,
            lambda active: self._change(enabled=active),
            strings.CORRECTION_SWITCH_DETAIL,
        )
        switch.add(self.enabled)

        engines = Adw.PreferencesGroup(
            title=strings.CORRECTION_ENGINE, description=strings.CORRECTION_ENGINE_DETAIL
        )
        self.add(engines)
        self.engines = {}
        first = None
        for name in strings.ENGINE_ORDER:
            row = Adw.ActionRow(title=strings.ENGINE_NAMES[name])
            row.radio = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first is None:
                first = row.radio
            else:
                row.radio.set_group(first)
            row.radio.connect(
                "toggled",
                lambda radio, n=name: (
                    radio.get_active() and not self.updating and self._change(engine=n)
                ),
            )
            row.add_prefix(row.radio)
            row.set_activatable_widget(row.radio)
            row.action = Gtk.Box(valign=Gtk.Align.CENTER)
            row.add_suffix(row.action)
            row.shown = None
            engines.add(row)
            self.engines[name] = row

        model = Adw.PreferencesGroup()
        self.add(model)
        self.model = Adw.ComboRow(title=strings.CORRECTION_MODEL)
        self.model.options = []
        self.model.connect("notify::selected", self._pick_model)
        model.add(self.model)
        self.speeds = list(SPEEDS)
        self.speed = Adw.ComboRow(
            title=strings.CORRECTION_SPEED,
            subtitle=strings.CORRECTION_SPEED_DETAIL,
            model=Gtk.StringList.new([strings.SPEEDS[s] for s in self.speeds]),
        )
        self.speed.connect("notify::selected", self._pick_speed)
        model.add(self.speed)

        check = Adw.PreferencesGroup()
        self.add(check)
        self.check = Adw.ActionRow(title=strings.CORRECTION_CHECK)
        self.check.set_subtitle_selectable(True)
        self.check_key = None
        self.status = Gtk.Label(valign=Gtk.Align.CENTER, visible=False)
        self.check.add_suffix(self.status)
        self.spinner = Adw.Spinner(valign=Gtk.Align.CENTER, visible=False)
        self.check.add_suffix(self.spinner)
        self.check_button = widgets.button(strings.CORRECTION_CHECK_BUTTON, self._check)
        self.check.add_suffix(self.check_button)
        self.checking = None
        check.add(self.check)
        store.listen(self.update)

    # Changes

    def _change(self, **changes):
        if self.store.config is None:
            return

        async def run():
            await self.store.change_correction(**changes)
            self.window.toast(strings.CORRECTION_CHANGED)

        aio.spawn(run(), on_error=self._failed)

    def _failed(self, error):
        self.window.toast(aio.message(error))
        self.update(self.store)

    def _pick_model(self, *_):
        if self.updating or self.store.config is None:
            return
        index = self.model.get_selected()
        if index >= len(self.model.options):
            return
        value = self.model.options[index][0]
        config = self.store.config
        if value == "other":
            engine = config.value("correction", "engine")

            def done(model):
                if model:
                    self._change(model=model)
                else:
                    self.update(self.store)

            ModelDialog(engine, config.correction.get("model"), done).present(self.window)
            return
        if value != (config.correction.get("model") or "default"):
            self._change(model=value)

    def _pick_speed(self, *_):
        if self.updating or self.store.config is None:
            return
        speed = self.speeds[self.speed.get_selected()]
        if speed != self.store.config.value("correction", "speed"):
            self._change(speed=speed)

    def _check(self):
        if self.checking is not None or self.store.config is None:
            return
        self.spinner.set_visible(True)
        self.check_button.set_sensitive(False)
        self._show_check(None, strings.CORRECTION_CHECKING)

        checked = self.check_key

        async def run():
            started = time.monotonic()
            try:
                result = await correct(self.store, CHECK_TEXT)
            except (ValueError, RuntimeError, OSError) as error:
                result = {"error": aio.message(error)}
            finally:
                self.checking = None
                self.spinner.set_visible(False)
                self.check_button.set_sensitive(True)
            if checked != self.check_key:
                # The engine or model changed meanwhile; the result is for the old one.
                self.check.shown = False
                self.update(self.store)
                return
            if result.get("error"):
                self._show_check(False, result["error"])
            else:
                seconds = time.monotonic() - started
                self._show_check(True, strings.CORRECTION_SECONDS.format(seconds=seconds))

        self.checking = aio.spawn(run(), on_error=self._failed)

    def _show_check(self, works, detail):
        """Show a check's result: `works` true or false, or None while it runs."""
        self.check.set_subtitle(widgets.escape(detail))
        self.status.set_visible(works is not None)
        for name in ("success", "error"):
            self.status.remove_css_class(name)
        if works is not None:
            self.status.set_label(strings.CORRECTION_WORKS if works else strings.CORRECTION_FAILS)
            self.status.add_css_class("success" if works else "error")
        self.check.shown = True

    # Updates

    def update(self, store):
        self.updating = True
        try:
            self._update(store)
        finally:
            self.updating = False

    def _update(self, store):
        config = store.config
        if config is None:
            return
        self.enabled.set_value(config.value("correction", "enabled"))
        engine = config.value("correction", "engine")
        found = engines_found(store)
        for name, row in self.engines.items():
            row.radio.set_active(name == engine)
            installed = found.get(name)
            row.set_subtitle(
                ""
                if installed is None
                else strings.ENGINE_INSTALLED
                if installed
                else strings.ENGINE_MISSING
            )
            if row.shown != installed:
                row.shown = installed
                widgets.clear(row.action)
                if installed is False:
                    row.action.append(
                        widgets.button(
                            strings.ENGINE_INSTALL,
                            lambda n=name: widgets.open_uri(self, strings.ENGINE_URLS[n]),
                            link=True,
                        )
                    )
        current = config.correction.get("model")
        options = model_options(engine, current)
        if options != self.model.options:
            self.model.options = options
            self.model.set_model(Gtk.StringList.new([label for _, label in options]))
        values = [value for value, _ in options]
        self.model.set_selected(values.index(current if current in values else "default"))
        model = configure.correction_model(config)
        self.speed.set_visible(configure.speed_applies(engine, model))
        self.speed.set_selected(self.speeds.index(config.value("correction", "speed")))
        if self.check_key != (engine, model):
            # A result belongs to the engine and model it checked.
            self.check_key = (engine, model)
            self.check.shown = False
            self.status.set_visible(False)
        if not getattr(self.check, "shown", False):
            name = strings.ENGINE_NAMES.get(engine, engine)
            self.check.set_subtitle(
                widgets.escape(strings.CORRECTION_CHECK_DETAIL.format(engine=name))
            )
