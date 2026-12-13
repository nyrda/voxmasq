"""Home: whether everything works, what fixes it if not, and "Try it"."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import models
from ..backends import BACKENDS
from . import aio, strings, widgets
from .appimage import update_status
from .pushtotalk import PushToTalkDialog
from .tryit import TryIt

SERVICE = {
    # state: (dot, title, subtitle)
    "running": ("ok", strings.SERVICE_RUNNING, None),
    "outside": ("ok", strings.SERVICE_OUTSIDE, strings.SERVICE_OUTSIDE_DETAIL),
    "starting": ("warning", strings.SERVICE_STARTING, None),
    "stopped": ("error", strings.SERVICE_STOPPED, None),
    "failed": ("error", strings.SERVICE_FAILED, None),
    "missing": ("error", strings.SERVICE_MISSING, None),
    "mismatch": ("warning", strings.SERVICE_MISMATCH, None),
    "outdated": ("warning", strings.SERVICE_OUTDATED, strings.SERVICE_OUTDATED_DETAIL),
    "foreign": ("error", strings.SERVICE_FOREIGN, strings.SERVICE_FOREIGN_DETAIL),
    "no_systemd": ("error", strings.SERVICE_NO_SYSTEMD, strings.SERVICE_NO_SYSTEMD_DETAIL),
}
ACTIONS = {
    "install": strings.SERVICE_INSTALL,
    "start": strings.SERVICE_START,
    "restart": strings.SERVICE_RESTART,
}


def transcription_status(store):
    """(dot, title, subtitle) for the transcription in use."""
    recognition, config = store.recognition, store.config
    if recognition is None or config is None:
        return "idle", strings.TRANSCRIPTION, None
    if entry := store.speech_download:
        return (
            "warning",
            entry.select.label,
            strings.TRANSCRIPTION_DOWNLOADING.format(
                label=models.MODELS[entry.model].label, percent=widgets.percent(entry.share)
            ),
        )
    if recognition.backend == "qwen-local":
        choice = recognition.choice
        # With `auto` settings: the model auto loads, which the daemon chooses.
        users = models.users(config)
        model = choice.model if choice else (users[0] if users else None)
        title = choice.label if choice else strings.LOCAL_GROUP
        if recognition.problem == "worker":
            return "error", strings.TRANSCRIPTION_NO_WORKER, None
        if recognition.problem == "model":
            # The choice isn't written to config until the download succeeds.
            for entry in store.downloads.values():
                if entry.error and (entry.select or (choice and entry.model == choice.model)):
                    label = entry.select.label if entry.select else title
                    return "error", label, strings.MODEL_FAILED.format(error=entry.error)
            return "idle", strings.HOME_SPEECH, strings.HOME_SPEECH_DETAIL
    else:
        title = BACKENDS[recognition.backend].provider or recognition.backend
        if recognition.problem == "codex":
            return "error", title, strings.CODEX_LOGIN
        if recognition.problem == "key":
            return "error", strings.TRANSCRIPTION_NO_KEY.format(provider=title), None
    if store.backend_status == "error":
        error = store.health["backend"].get("error") or ""
        return "error", title, strings.TRANSCRIPTION_ERROR.format(error=error)
    if store.backend_status in ("loading", "switching"):
        return "warning", title, strings.TRANSCRIPTION_LOADING
    # Keep the active provider visible, especially when it still receives audio.
    for entry in store.downloads.values():
        if entry.select and entry.error:
            return (
                "warning",
                title,
                strings.HOME_DOWNLOAD_FAILED.format(label=entry.select.label, error=entry.error),
            )
    if recognition.backend == "qwen-local" and recognition.choice is None and model:
        return "ok", title, models.MODELS[model].label
    if recognition.backend != "qwen-local":
        return "ok", title, store.model_name(recognition.backend)
    return "ok", title, None


class HomePage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        self.status = Adw.PreferencesGroup(title=strings.HOME_STATUS)
        self.add(self.status)
        self.transcription = widgets.status_row()
        self.service = widgets.status_row()
        self.keymasq = widgets.status_row()
        self.push = widgets.status_row()
        self.correction = widgets.status_row()
        self.rows = (self.transcription, self.service, self.keymasq, self.push, self.correction)
        for row in self.rows:
            row.mark = Gtk.Image(visible=False)
            row.add_prefix(row.mark)
            self.status.add(row)
        self.updates = widgets.status_row()
        self.updates.set_visible(False)
        self.status.add(self.updates)
        self.busy = False

        trying = Adw.PreferencesGroup(title=strings.TRY_TITLE)
        self.try_it = TryIt(window, store)
        trying.add(self.try_it)
        self.add(trying)
        store.listen(self.update)

    def _fix_service(self, action):
        if self.busy:
            return
        self.busy = True

        async def run():
            try:
                await self.store.fix_service(action)
                self.window.toast(strings.SERVICE_STARTED)
            finally:
                self.busy = False

        aio.spawn(
            run(),
            on_error=lambda e: self.window.toast(
                strings.SERVICE_FAILED_TOAST.format(error=aio.message(e))
            ),
        )

    def _start_help(self):
        dialog = Adw.AlertDialog(heading=strings.KEYMASQ_START, body=strings.KEYMASQ_SERVICES)
        commands = [strings.KEYMASQ_SYSTEM]
        if not self.store.keymasq["reachable"]:
            commands.append(strings.KEYMASQ_SESSION)
        label = Gtk.Label(label="\n".join(commands), selectable=True, wrap=True, xalign=0)
        label.add_css_class("monospace")
        dialog.set_extra_child(label)
        dialog.add_response("guide", strings.KEYMASQ_GUIDE)
        dialog.add_response("close", strings.KEYMASQ_CLOSE)
        dialog.set_close_response("close")
        dialog.connect(
            "response",
            lambda _, response: self._guide() if response == "guide" else self.store.wake(),
        )
        dialog.present(self.window)

    def _guide(self):
        widgets.open_uri(self, strings.KEYMASQ_URL)

    def _keymasq_status(self, store):
        report, setup = store.keymasq, store.keymasq_setup
        if not report or not setup:
            return "idle", strings.KEYMASQ_CHECKING, None, []
        if not report["reachable"]:
            if not setup.installed:
                return (
                    "idle",
                    strings.KEYMASQ_INSTALL,
                    strings.KEYMASQ_MISSING_DETAIL,
                    [widgets.button(strings.KEYMASQ_GET, self._guide, link=True)],
                )
            return (
                "warning",
                strings.KEYMASQ_START,
                strings.KEYMASQ_MISSING_DETAIL,
                [widgets.button(strings.KEYMASQ_HOW, self._start_help)],
            )
        if not report["connected"]:
            return (
                "error",
                strings.KEYMASQ_DISCONNECTED,
                strings.KEYMASQ_DISCONNECTED_DETAIL,
                [widgets.button(strings.KEYMASQ_HOW, self._start_help)],
            )
        if not setup.device:
            return (
                "idle",
                strings.KEYMASQ_ADD,
                strings.KEYMASQ_ADD_DETAIL,
                [widgets.button(strings.KEYMASQ_APP, self.window.open_keymasq)],
            )
        return "ok", strings.KEYMASQ_CONNECTED, None, []

    def _live(self):
        aio.spawn(
            self.store.change_correction(enabled=False),
            on_error=lambda error: self.window.toast(aio.message(error)),
        )

    def _correction_status(self, store):
        report = store.correction
        if report is None or store.config is None:
            return "idle", strings.CORRECTION, None
        if not report["enabled"]:
            detail = (
                strings.ONE_PASS_OFF
                if BACKENDS[store.config.backend].one_pass
                else strings.CORRECTION_OFF_DETAIL
            )
            return "ok", strings.CORRECTION_OFF, detail
        if report.get("one_pass"):
            return (
                "ok",
                strings.CORRECTION_ON.format(engine=report["model"]),
                strings.ONE_PASS_DETAIL,
            )
        engine = strings.ENGINE_NAMES[report["engine"]]
        if store.correction_pending:
            if not report["found"] and store.config.correction:
                return (
                    "error",
                    strings.CORRECTION_MISSING.format(engine=engine),
                    strings.CORRECTION_MISSING_DETAIL,
                )
            if not report["found"]:
                return "idle", strings.HOME_CORRECTION, strings.HOME_ENGINE
            if store.correction_check.failed:
                return "error", strings.CORRECTION_FAILS, strings.HOME_CHECK_FAILED
            return "idle", strings.HOME_CORRECTION, strings.HOME_CORRECTION_DETAIL
        if store.correction_check.failed:
            return "warning", strings.CORRECTION_ON.format(engine=engine), strings.HOME_CHECK_RETRY
        return "ok", strings.CORRECTION_ON.format(engine=engine), report.get("model")

    def update(self, store):
        speech = transcription_status(store)
        change = strings.HOME_CHOOSE if speech[0] == "idle" else strings.CHANGE
        widgets.set_status(
            self.transcription,
            change,
            *speech,
            [widgets.button(change, lambda: self.window.show_page("transcription"))],
        )

        service_ok = False
        if store.service is not None:
            state, action = store.service.state, store.service.action
            dot, title, subtitle = SERVICE[state]
            service_ok = dot == "ok" or state == "starting"
            if state == "running":
                action = "restart"
            elif state in ("missing", "stopped"):
                dot, subtitle = "idle", strings.HOME_SERVICE
            buttons = (
                [widgets.button(ACTIONS[action], lambda: self._fix_service(action))]
                if action
                else []
            )
            widgets.set_status(self.service, (state, action), dot, title, subtitle, buttons)

        dot, title, detail, buttons = self._keymasq_status(store)
        widgets.set_status(self.keymasq, title, dot, title, detail, buttons)
        self._update_push(store)

        correction = self._correction_status(store)
        pending = store.correction_pending
        change = strings.HOME_SETUP_BUTTON if pending else strings.CHANGE
        buttons = [widgets.button(change, lambda: self.window.show_page("correction"))]
        if pending:
            buttons.append(widgets.button(strings.HOME_LIVE, self._live))
        widgets.set_status(self.correction, pending, *correction, buttons)
        self._update_updates(store)

        # The same rows serve as the checklist and the everyday status page.
        ready = (
            store.speech_configured,
            service_ok,
            store.keymasq_ready,
            store.keymasq_ready and any(b.enabled for b in store.bindings),
            correction[0] in ("ok", "warning"),
        )
        setup = not all(ready)
        self.status.set_title(strings.HOME_SETUP if setup else strings.HOME_STATUS)
        self.status.set_description(strings.HOME_GUIDE if speech[0] == "idle" else None)
        primary = setup
        for row, done in zip(self.rows, ready, strict=True):
            row.dot.set_visible(not setup)
            row.mark.set_visible(setup)
            row.mark.set_from_icon_name("object-select-symbolic" if done else "radio-symbolic")
            row.mark.set_css_classes(["success"] if done else ["dim-label"])
            button = row.suffixes.get_first_child()
            if button:
                if (
                    primary
                    and not done
                    and not (row is self.transcription and store.speech_download)
                ):
                    button.add_css_class("suggested-action")
                    primary = False
                else:
                    button.remove_css_class("suggested-action")

    def _update_updates(self, store):
        shown = update_status(store)
        self.updates.set_visible(shown is not None)
        if shown is None:
            return
        key, dot, title, subtitle, action = shown
        buttons = []
        if action == "update":
            buttons.append(
                widgets.button(
                    strings.UPDATES_OPEN, self.window.show_updates, style="suggested-action"
                )
            )
        elif action == "check":
            label = strings.UPDATES_RETRY if store.update_error else strings.UPDATES_CHECK
            buttons.append(widgets.button(label, lambda: aio.spawn(store.check_update())))
        widgets.set_status(self.updates, key, dot, title, subtitle, buttons)

    def _update_push(self, store):
        if not store.keymasq_ready:
            widgets.set_status(
                self.push, "waiting", "idle", strings.PTT_WAIT, strings.PTT_WAIT_DETAIL, []
            )
            return
        bindings = [b for b in store.bindings if b.enabled]
        ours = next((b for b in store.bindings if b.profile == "Voxmasq"), None)
        buttons = []
        # The Voxmasq profile is set up here; a binding in the user's own profiles
        # or a changed Voxmasq profile belongs to Keymasq.
        if ours is not None and ours.ours and ours.enabled:
            buttons.append(widgets.button(strings.PTT_CHANGE, self._set_up))
        elif ours is None and not bindings:
            buttons.append(widgets.button(strings.PTT_SET_UP, self._set_up))
        if not buttons or bindings or not self.window.narrow:
            buttons.append(widgets.button(strings.KEYMASQ_OPEN, self.window.open_keymasq))
        if bindings:
            binding = bindings[0]
            subtitle = None if binding.profile == "Voxmasq" else strings.PTT_ELSEWHERE
            widgets.set_status(
                self.push,
                ("bound", bool(ours and ours.ours and ours.enabled)),
                "ok",
                strings.PTT_HOLD.format(key=binding.input.title),
                subtitle,
                buttons,
            )
        else:
            disabled = ours is not None and not ours.enabled
            widgets.set_status(
                self.push,
                ("unbound", ours.ours if ours else None, self.window.narrow),
                "warning",
                strings.PTT_DISABLED if disabled else strings.PTT_MISSING,
                None if disabled else strings.PTT_MISSING_DETAIL,
                buttons,
            )

    def _set_up(self):
        PushToTalkDialog(self.window, self.store).present(self.window)
