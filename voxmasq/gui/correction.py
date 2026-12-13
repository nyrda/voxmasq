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
from dataclasses import replace

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import configure, engines
from ..backends import BACKENDS
from ..config import ENGINES, SPEEDS
from ..recording import (
    CHECK_TEXT,
    daemon_correction,
    daemon_suggest,
    local_correction,
    local_suggest,
)
from . import aio, strings, widgets
from .picker import Item, Loaded, PickerDialog, PickerRow

# One correction at a time without the daemon: see `correct`.
LOCAL = threading.Lock()


def engines_found(store):
    """Whether each engine's command is found, as the daemon or this app sees it."""
    report = store.correction or {}
    found = {name: info["found"] for name, info in (report.get("engines") or {}).items()}
    if report.get("engine") in ENGINES and "found" in report:
        found[report["engine"]] = report["found"]
    return found


def model_items(listing, engine, current):
    """The picker's items for a listing from `engines.offered`: the fixed ones, the
    default and a configured model no list has, then the listed models. pi's are
    grouped by provider, the configured model's provider first."""
    name = strings.ENGINE_NAMES.get(engine, engine)
    default = listing["default"]
    fixed = [
        Item(
            "default",
            strings.MODEL_DEFAULT,
            strings.MODEL_DEFAULT_DETAIL.format(
                model=model_name(listing, engine, default), engine=name
            ),
        )
    ]
    items = []
    for model in listing["models"]:
        if model.get("listed") is False:
            fixed.append(Item(model["id"], model["name"], model["detail"]))
        elif engine == "pi":
            items.append(Item(model["id"], model["name"], model["detail"], model["provider"]))
        else:
            detail = " · ".join(filter(None, (model["provider"], model["detail"])))
            items.append(Item(model["id"], model["name"], detail))
    if engine == "pi":
        provider = (current or default).partition("/")[0]
        items.sort(key=lambda item: item.group != provider)
    return fixed, items


def model_name(listing, engine, model):
    """A model as the row shows it: its name, with pi's provider, else its ID."""
    if (listing or {}).get("engine") != engine:
        listing = None
    entry = next((m for m in (listing or {}).get("models", []) if m["id"] == model), None)
    if entry is None:
        return engines.own_name(engine, model)
    if engine == "claude" and entry.get("resolved"):
        return f"{entry['name']} · {engines.own_name(engine, entry['resolved'])}"
    if entry["provider"] and engine == "pi":
        return f"{entry['name']} · {entry['provider']}"
    return entry["name"]


def model_picker(engine, command, current, *, listing, on_pick, setup=False):
    """The same search, provider groups and manual ID field on both pages.
    First run promotes a few available pi models instead of a generic default."""
    name = strings.ENGINE_NAMES[engine]

    def choices(data):
        fixed, items = model_items(data, engine, current)
        if setup:
            fixed = [item for item in fixed if item.value != "default"]
            by_id = {item.value: item for item in items}
            for value, tag in strings.MODEL_RECOMMENDATIONS.items():
                if item := by_id.pop(value, None):
                    fixed.append(replace(item, tag=tag))
            items = list(by_id.values())
        return fixed, items

    if (listing or {}).get("engine") != engine:
        listing = {
            "engine": engine,
            "default": ENGINES[engine][0],
            "models": engines.with_current([], current, engine),
        }
    fixed, _ = choices(listing)

    async def load():
        data = await engines.offered(engine, command, current)
        top, items = choices(data)
        return Loaded(items, data["error"] or data["note"], top)

    return PickerDialog(
        strings.CORRECTION_MODEL,
        fixed=fixed,
        load=load,
        current=current if setup else current or "default",
        near=None if setup else ENGINES[engine][0],
        on_pick=on_pick,
        loading=strings.MODEL_LOADING.format(engine=name),
        other=(strings.MODEL_OTHER, strings.MODEL_OTHER_HINT.format(engine=name)),
        list_title=strings.MODEL_BROWSE if setup else "",
    )


async def correct(store, text, names=(), term_lists=(), *, candidate=None):
    """Check a first-run choice before saving it. The daemon only knows the
    saved engine, so run an unsaved choice here, like a check without a daemon."""
    if candidate is None:
        result = await daemon_correction(store.config_path, text, names, term_lists)
        if result is not None:
            return result
        config = store.config
    else:
        config = configure.set_correction(replace(store.config), **candidate)

    def run():
        # Both pages may check at once, and every run here shares the one Codex
        # server, which belongs to the loop that started it.
        with LOCAL:
            return asyncio.run(local_correction(config, store.config_path, text, names, term_lists))

    return await aio.blocking(run)


async def suggest(store, topic, existing=(), count=40):
    """Ask the correction engine for term suggestions in the daemon, or locally."""
    result = await daemon_suggest(store.config_path, topic, existing, count)
    if result is not None:
        return result
    config = store.config

    def run():
        with LOCAL:
            return asyncio.run(local_suggest(config, topic, existing, count))

    return await aio.blocking(run)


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

        self.engines_group = Adw.PreferencesGroup(
            title=strings.CORRECTION_ENGINE, description=strings.CORRECTION_ENGINE_DETAIL
        )
        self.add(self.engines_group)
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
            self.engines_group.add(row)
            self.engines[name] = row

        self.model_group = Adw.PreferencesGroup()
        self.add(self.model_group)
        self.model = PickerRow(strings.CORRECTION_MODEL, self._open_models)
        self.model_group.add(self.model)
        # The engine's list for (engine, command, model), loaded in the background.
        self.listing = None
        self.listing_key = None
        self.speeds = list(SPEEDS)
        self.speed = Adw.ComboRow(
            title=strings.CORRECTION_SPEED,
            subtitle=strings.CORRECTION_SPEED_DETAIL,
            model=Gtk.StringList.new([strings.SPEEDS[s] for s in self.speeds]),
        )
        self.speed.connect("notify::selected", self._pick_speed)
        self.model_group.add(self.speed)

        self.check_group = Adw.PreferencesGroup(title=strings.CORRECTION_CHECK)
        self.add(self.check_group)
        self.check = widgets.status_row()
        self.check.set_subtitle_selectable(True)
        self.spinner = Adw.Spinner(valign=Gtk.Align.CENTER, visible=False)
        self.check.add_prefix(self.spinner)
        self.check_button = widgets.button(
            strings.CORRECTION_CHECK_BUTTON, self._check, style="suggested-action"
        )
        self.check_key = None
        self.checking = None
        self._show_check("idle", strings.CORRECTION_UNCHECKED, strings.CORRECTION_UNCHECKED_DETAIL)
        self.check_group.add(self.check)
        self.connect("map", lambda *_: self.update(store))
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

    def _settings(self):
        """(engine, command, configured model or None) as the configuration says."""
        config = self.store.config
        engine = config.value("correction", "engine")
        return engine, config.correction.get("command") or engine, config.correction.get("model")

    # The model

    def _load_listing(self, key):
        """Ask the engine for its models once per engine, command, and model."""
        if key == self.listing_key:
            return
        self.listing_key = key

        async def run():
            listing = await engines.offered(*key)
            if key == self.listing_key:
                self.listing = listing
                self.update(self.store)

        aio.spawn(run())

    def _open_models(self):
        if self.store.config is None:
            return
        model_picker(
            *self._settings(),
            listing=self.listing,
            on_pick=lambda value: self._change(model=value),
        ).present(self.window)

    def _pick_speed(self, *_):
        if self.updating or self.store.config is None:
            return
        index = self.speed.get_selected()
        if index >= len(self.speeds):
            return
        speed = self.speeds[index]
        if speed != self.store.config.value("correction", "speed"):
            self._change(speed=speed)

    # Checking

    def _check(self):
        if self.checking is not None or self.store.config is None or self.check_key is None:
            return
        self.check_button.set_sensitive(False)
        name = strings.ENGINE_NAMES.get(self.check_key[0], self.check_key[0])
        self._show_check(
            None,
            strings.CORRECTION_CHECKING,
            strings.CORRECTION_CHECKING_DETAIL.format(engine=name),
        )
        checked = self.check_key

        async def run():
            started = time.monotonic()
            try:
                result = await correct(self.store, CHECK_TEXT)
            except (ValueError, RuntimeError, OSError) as error:
                result = {"error": aio.message(error)}
            finally:
                self.checking = None
                self.check_button.set_sensitive(True)
            if checked != self.check_key:
                # The engine or model changed meanwhile; the result is for the old one.
                self._unchecked()
                return
            used = (result.get("engine") or checked[0], result.get("model") or checked[1])
            if used != checked:
                # The service checked what it still runs, such as before a change that
                # it could not load.
                self._show_check(
                    "error",
                    strings.CORRECTION_FAILS,
                    strings.CORRECTION_OTHER.format(
                        engine=strings.ENGINE_NAMES.get(used[0], used[0]),
                        model=model_name(self.listing, used[0], used[1]),
                    ),
                )
                return
            if result.get("error"):
                hint = engines.advice(checked[0], result["error"])
                detail = result["error"] + (f"\n{hint}" if hint else "")
                self._show_check("error", strings.CORRECTION_FAILS, detail)
            else:
                self._show_check(
                    "ok",
                    strings.CORRECTION_WORKS,
                    strings.CORRECTION_WORKS_DETAIL.format(
                        model=model_name(
                            self.listing, checked[0], result.get("model") or checked[1]
                        ),
                        seconds=time.monotonic() - started,
                        text=result.get("text", ""),
                    ),
                )

        self.checking = aio.spawn(run(), on_error=self._failed)

    def _unchecked(self):
        self._show_check("idle", strings.CORRECTION_UNCHECKED, strings.CORRECTION_UNCHECKED_DETAIL)

    def _show_check(self, state, title, detail):
        """Show a check's result: `state` ok or error, idle before a check, or None
        while one runs."""
        self.spinner.set_visible(state is None)
        self.check.dot.set_visible(state is not None)
        widgets.set_status(self.check, "check", state or "idle", title, detail, [self.check_button])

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
        enabled = config.value("correction", "enabled")
        self.enabled.set_value(enabled)
        detail = (
            strings.ONE_PASS_DETAIL
            if BACKENDS[config.backend].one_pass
            else strings.CORRECTION_SWITCH_DETAIL
        )
        self.enabled.set_subtitle(widgets.escape(detail))
        for group in (self.engines_group, self.model_group, self.check_group):
            group.set_sensitive(enabled)
        engine, command, current = self._settings()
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
        # Opening the first run also constructs this page. Don't start an
        # engine to list its models until the user actually visits the page.
        if self.get_mapped():
            self._load_listing((engine, command, current))
        listing = self.listing if self.listing and self.listing["engine"] == engine else None
        model = configure.correction_model(config)
        shown = model_name(listing, engine, model)
        self.model.show(shown if current else strings.MODEL_DEFAULT_ROW.format(model=shown))
        self._update_speed(engine, model, listing)
        name = strings.ENGINE_NAMES.get(engine, engine)
        self.check_group.set_description(
            widgets.escape(strings.CORRECTION_CHECK_DETAIL.format(engine=name, model=shown))
        )
        if self.check_key != (engine, model):
            # A result belongs to the engine and model it checked.
            self.check_key = (engine, model)
            if self.checking is None:
                self._unchecked()

    def _update_speed(self, engine, model, listing):
        """Show Speed where it applies, with the tiers Codex reports for the model."""
        self.speed.set_visible(configure.speed_applies(engine, model))
        speed = self.store.config.value("correction", "speed")
        entry = next((m for m in (listing or {}).get("models", []) if m["id"] == model), None)
        offered = (entry or {}).get("speeds") or SPEEDS
        speeds = [s for s in SPEEDS if s in offered or s == speed]
        if speeds != self.speeds:
            self.speeds = speeds
            self.speed.set_model(Gtk.StringList.new([strings.SPEEDS[s] for s in speeds]))
        self.speed.set_selected(self.speeds.index(speed))
