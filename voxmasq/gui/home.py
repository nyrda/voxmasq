"""Home: whether everything works, what fixes it if not, and "Try it"."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw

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
    backend = (store.health or {}).get("backend") or {}
    if recognition.backend == "qwen-local":
        choice = recognition.choice
        # With `auto` settings: the model auto loads, which the daemon chooses.
        users = models.users(config)
        model = choice.model if choice else (users[0] if users else None)
        title = choice.label if choice else strings.LOCAL_GROUP
        download = store.downloads.get(model) if model else None
        if download is not None and download.running:
            return (
                "warning",
                title,
                strings.TRANSCRIPTION_DOWNLOADING.format(
                    label=models.MODELS[model].label, percent=widgets.percent(download.share)
                ),
            )
        if recognition.problem == "worker":
            return "error", strings.TRANSCRIPTION_NO_WORKER, None
        if recognition.problem == "model":
            return "error", strings.TRANSCRIPTION_NO_MODEL, title
    else:
        title = BACKENDS[recognition.backend].provider or recognition.backend
        if recognition.problem == "codex":
            return "error", title, strings.CODEX_LOGIN
        if recognition.problem == "key":
            return "error", strings.TRANSCRIPTION_NO_KEY.format(provider=title), None
    if backend.get("status") == "error":
        return "error", title, strings.TRANSCRIPTION_ERROR.format(error=backend.get("error") or "")
    if backend.get("status") == "loading":
        return "warning", title, strings.TRANSCRIPTION_LOADING
    if recognition.backend == "qwen-local" and recognition.choice is None and model:
        return "ok", title, models.MODELS[model].label
    if recognition.backend != "qwen-local":
        return "ok", title, store.model_name(recognition.backend)
    return "ok", title, None


class HomePage(Adw.PreferencesPage):
    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        status = Adw.PreferencesGroup(title=strings.HOME_STATUS)
        self.add(status)
        self.service = widgets.status_row()
        self.keymasq = widgets.status_row()
        self.transcription = widgets.status_row()
        self.correction = widgets.status_row()
        self.push = widgets.status_row()
        # Only for the installed AppImage, which updates itself.
        self.updates = widgets.status_row()
        self.updates.set_visible(False)
        for row in (
            self.service,
            self.keymasq,
            self.transcription,
            self.correction,
            self.push,
            self.updates,
        ):
            status.add(row)
        self.busy = False

        trying = Adw.PreferencesGroup(title=strings.TRY_TITLE)
        trying.add(TryIt(window, store))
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

    def update(self, store):
        if store.service is not None:
            state, action = store.service.state, store.service.action
            dot, title, subtitle = SERVICE[state]
            if state == "running":
                action = "restart"
            buttons = (
                [widgets.button(ACTIONS[action], lambda: self._fix_service(action))]
                if action
                else []
            )
            widgets.set_status(self.service, (state, action), dot, title, subtitle, buttons)

        report = store.keymasq
        if report is None:
            widgets.set_status(self.keymasq, "unknown", "idle", strings.KEYMASQ_CHECKING, None, [])
        elif report["reachable"] and report["connected"]:
            widgets.set_status(self.keymasq, "ok", "ok", strings.KEYMASQ_CONNECTED, None, [])
        else:
            missing = not report["reachable"]
            widgets.set_status(
                self.keymasq,
                ("missing" if missing else "disconnected"),
                "error",
                strings.KEYMASQ_MISSING if missing else strings.KEYMASQ_DISCONNECTED,
                strings.KEYMASQ_MISSING_DETAIL if missing else strings.KEYMASQ_DISCONNECTED_DETAIL,
                [
                    widgets.button(
                        strings.KEYMASQ_GET,
                        lambda: widgets.open_uri(self, strings.KEYMASQ_URL),
                        link=True,
                    ),
                    widgets.button(strings.KEYMASQ_CHECK, store.wake),
                ]
                if missing
                else [widgets.button(strings.KEYMASQ_CHECK, store.wake)],
            )

        dot, title, subtitle = transcription_status(store)
        widgets.set_status(
            self.transcription,
            "transcription",
            dot,
            title,
            subtitle,
            [widgets.button(strings.CHANGE, lambda: self.window.show_page("transcription"))],
        )

        correction = store.correction
        if correction is not None:
            engine = strings.ENGINE_NAMES.get(correction["engine"], correction["engine"])
            if correction.get("one_pass"):
                engine = correction["model"]
            if not correction["enabled"]:
                detail = (
                    strings.ONE_PASS_OFF
                    if store.config and BACKENDS[store.config.backend].one_pass
                    else strings.CORRECTION_OFF_DETAIL
                )
                values = ("idle", strings.CORRECTION_OFF, detail)
            elif not correction["found"]:
                values = (
                    "error",
                    strings.CORRECTION_MISSING.format(engine=engine),
                    strings.CORRECTION_MISSING_DETAIL,
                )
            else:
                values = ("ok", strings.CORRECTION_ON.format(engine=engine), None)
            widgets.set_status(
                self.correction,
                "correction",
                *values,
                [widgets.button(strings.CHANGE, lambda: self.window.show_page("correction"))],
            )

        self._update_push(store)
        self._update_updates(store)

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
        reachable = bool(store.keymasq and store.keymasq["reachable"])
        bindings = [b for b in store.bindings if b.enabled]
        ours = next((b for b in store.bindings if b.profile == "Voxmasq"), None)
        buttons = []
        # The Voxmasq profile is set up here; a binding in the user's own profiles
        # or a changed Voxmasq profile belongs to Keymasq.
        if reachable and ours is not None and ours.ours:
            buttons.append(widgets.button(strings.PTT_CHANGE, self._set_up))
        elif reachable and ours is None and not bindings:
            buttons.append(widgets.button(strings.PTT_SET_UP, self._set_up))
        buttons.append(widgets.button(strings.KEYMASQ_OPEN, self.window.open_keymasq))
        if bindings:
            binding = bindings[0]
            subtitle = None if binding.profile == "Voxmasq" else strings.PTT_ELSEWHERE
            widgets.set_status(
                self.push,
                ("bound", reachable, ours.ours if ours else None),
                # Keymasq runs the key, so it does nothing while Keymasq is away.
                "ok" if reachable else "warning",
                strings.PTT_HOLD.format(key=binding.input.title),
                subtitle,
                buttons,
            )
        else:
            disabled = ours is not None and not ours.enabled
            widgets.set_status(
                self.push,
                ("unbound", reachable, ours.ours if ours else None),
                "warning",
                strings.PTT_DISABLED if disabled else strings.PTT_MISSING,
                None if disabled else strings.PTT_MISSING_DETAIL,
                buttons,
            )

    def _set_up(self):
        PushToTalkDialog(self.window, self.store).present(self.window)
