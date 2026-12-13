"""The "Try it" box: dictation through the service, captured instead of delivered.

While the box is on screen it arms capture on the store's subscription, so the
next dictation, from the push-to-talk key or the hold button, runs the whole
pipeline and comes back here; nothing is pasted, typed, or copied.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk

from .. import client
from ..backends import BACKENDS
from . import aio, strings, widgets

STATES = {
    "connecting": strings.TRY_STARTING,
    "recording": strings.TRY_LISTENING,
    "flushing": strings.TRY_FINISHING,
    "correcting": strings.TRY_CORRECTING,
}
# Characters of the draft shown, the end of it, as the overlay does.
DRAFT_TAIL = 90


class TryIt(Gtk.Box):
    def __init__(self, window, store):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add_css_class("try-box")
        self.window, self.store = window, store
        self.recording = None
        self.holding = False

        self.top = Gtk.Box(spacing=12)
        self.hint = Gtk.Label(xalign=0, wrap=True, hexpand=True)
        self.hint.add_css_class("dim-label")
        self.top.append(self.hint)
        self.hold = Gtk.Button(label=strings.TRY_HOLD, valign=Gtk.Align.CENTER)
        self.hold.add_css_class("pill")
        # Pressed starts a dictation and released stops it, like the push-to-talk key.
        gesture = Gtk.GestureClick()
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("begin", lambda *_: self._press())
        gesture.connect("end", lambda *_: self._release())
        self.hold.add_controller(gesture)
        self.top.append(self.hold)
        self.append(self.top)

        self.pill = Gtk.Box(spacing=6, halign=Gtk.Align.START, visible=False)
        self.pill.add_css_class("draft-pill")
        dot = Gtk.Label(label="●")
        dot.add_css_class("rec")
        self.pill.append(dot)
        self.draft = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=60)
        self.pill.append(self.draft)
        self.append(self.pill)

        self.final = Gtk.Label(xalign=0, wrap=True, selectable=True, visible=False)
        self.final.add_css_class("final-text")
        self.append(self.final)
        self.detail = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.detail.add_css_class("dim-label")
        self.detail.add_css_class("caption")
        self.append(self.detail)

        # Capture holds every dictation, also from the push-to-talk key in other
        # apps, so it is armed only while this box shows in the focused window.
        self.armed = False
        self.watched = None
        self.connect("map", lambda *_: self._mapped())
        self.connect("unmap", lambda *_: self._unmapped())
        store.listen(self.update)
        store.listen_events(self.on_event)
        self.update(store)

    def _mapped(self):
        root = self.get_root()
        if root is not None and self.watched is None:
            self.watched = (root, root.connect("notify::is-active", lambda *_: self._arm()))
        self._arm()

    def _unmapped(self):
        if self.watched is not None:
            root, handler = self.watched
            root.disconnect(handler)
            self.watched = None
        self._arm()
        if self.holding:
            self._release()

    def _arm(self):
        root = self.get_root()
        wanted = self.get_mapped() and root is not None and root.is_active()
        if wanted != self.armed:
            self.armed = wanted
            self.store.want_capture(wanted)

    def _press(self):
        if not self.store.capture_armed or self.holding or not self.hold.get_sensitive():
            return
        self.holding = True
        options = {"correction": False} if self.store.correction_pending else {}
        aio.spawn(client.request("start", **options), on_error=self._failed)

    def _release(self):
        if not self.holding:
            return
        self.holding = False
        aio.spawn(client.request("stop"), on_error=self._failed)

    def _failed(self, error):
        self._show_detail(strings.TRY_FAILED.format(error=aio.message(error)))

    def _show_detail(self, text):
        self.detail.set_label(text)
        self.detail.set_visible(bool(text))

    def set_narrow(self, narrow):
        self.top.set_orientation(Gtk.Orientation.VERTICAL if narrow else Gtk.Orientation.HORIZONTAL)
        self.hold.set_halign(Gtk.Align.START if narrow else Gtk.Align.END)

    def update(self, store):
        self.set_narrow(getattr(self.window, "narrow", False))
        bound = store.keymasq_ready and any(b.enabled for b in store.bindings)
        downloading = [d for d in store.downloading() if d.select is not None]
        # A previous hosted backend can still be active during a local download.
        active = (store.health or {}).get("backend") or {}
        ready = bool(
            store.recognition
            and store.recognition.ready
            and not downloading
            and active.get("status") != "error"
            and active.get("name", store.recognition.backend) == store.recognition.backend
        )
        self.hold.set_sensitive(store.capture_armed and (ready or self.holding))
        if store.daemon != "running":
            self.hint.set_label(strings.TRY_NOT_RUNNING)
        elif store.capture_error == "taken":
            self.hint.set_label(strings.TRY_TAKEN)
        elif downloading:
            self.hint.set_label(
                strings.TRY_WAIT_MODEL.format(percent=widgets.percent(downloading[0].share))
            )
        elif not ready or not store.config:
            self.hint.set_label(strings.TRY_NO_SPEECH)
        elif self.recording is None:
            send = store.config.instructions.get("send", {})
            if store.correction_pending:
                hint = strings.TRY_PLAIN
            elif store.config.value("correction", "enabled") and "send" in send.get("say", ()):
                hint = strings.TRY_SEND if bound else strings.TRY_NO_KEY_SEND
            else:
                hint = strings.TRY_HINT if bound else strings.TRY_HINT_NO_KEY
            backend = BACKENDS[store.config.backend]
            if backend.provider:
                hint += " " + strings.TRY_HOSTED.format(provider=backend.provider)
            self.hint.set_label(hint)

    def on_event(self, event):
        kind = event.get("event")
        if kind == "state" and event.get("captured"):
            state = event.get("state")
            if state == "connecting" or (state == "recording" and self.recording is None):
                self.recording = event.get("recording_id")
                self.final.set_visible(False)
                self._show_detail("")
                self.draft.set_label("")
                self.pill.set_visible(True)
            if state in STATES:
                self.hint.set_label(STATES[state])
        elif kind == "draft" and event.get("captured"):
            text = " ".join(event.get("text", "").split())
            self.draft.set_label(text[-DRAFT_TAIL:])
            self.pill.set_visible(True)
        elif kind == "result" and event.get("captured") and "text" in event:
            self.recording = None
            self.pill.set_visible(False)
            self.update(self.store)
            self._result(event)

    def _result(self, event):
        if event.get("status") == "cancelled":
            self._show_detail(strings.TRY_CANCELLED)
            return
        if event.get("status") != "completed":
            self._show_detail(strings.TRY_FAILED.format(error=event.get("error") or ""))
            return
        text = event.get("text") or ""
        self.final.set_label(text or strings.TRY_NOTHING)
        self.final.set_visible(True)
        lines = []
        delivery = event.get("delivery") or {}
        if mode := delivery.get("mode"):
            template = strings.TRY_WOULD
            if mode in ("paste", "type") and delivery.get("after") == "<enter>":
                template = strings.TRY_ENTER
            lines.append(template.format(delivery=strings.TRY_DELIVERY.get(mode, mode)))
        if error := (event.get("metrics") or {}).get("correction_error"):
            lines.append(strings.TRY_CORRECTION_FAILED.format(error=error))
        self._show_detail("\n".join(lines))
