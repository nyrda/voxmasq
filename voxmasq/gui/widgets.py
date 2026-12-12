"""Small widgets the pages share."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

DOTS = ("ok", "warning", "error", "idle")


class Dot(Gtk.Box):
    """A coloured status dot: ok, warning, error, or idle."""

    def __init__(self):
        super().__init__(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.add_css_class("status-dot")
        self.set_size_request(10, 10)

    def set(self, state):
        for name in DOTS:
            self.remove_css_class(name)
        self.add_css_class(state)


def button(label, callback=None, *, style=None, link=False, compact=False):
    """A button, flat and with an external-link icon for `link`; a `compact` link
    shows only the icon, with the label as its tooltip."""
    widget = Gtk.Button(valign=Gtk.Align.CENTER)
    if link and compact:
        widget.set_icon_name("adw-external-link-symbolic")
        widget.set_tooltip_text(label)
        widget.add_css_class("flat")
    elif link:
        widget.set_child(Adw.ButtonContent(label=label, icon_name="adw-external-link-symbolic"))
        widget.add_css_class("flat")
    else:
        widget.set_label(label)
    if style:
        widget.add_css_class(style)
    if callback:
        widget.connect("clicked", lambda *_: callback())
    return widget


def open_uri(widget, uri):
    Gtk.UriLauncher(uri=uri).launch(widget.get_root(), None, None, None)


def clear(box):
    while child := box.get_first_child():
        box.remove(child)


class Banner(Gtk.Revealer):
    """A message above the pages with buttons, such as Keymasq missing."""

    def __init__(self):
        super().__init__(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        # The message and its buttons share a line while they fit, and the buttons
        # go below it, at the end, on a narrow window.
        self.box = Adw.WrapBox(
            child_spacing=12, line_spacing=6, justify=Adw.JustifyMode.FILL, justify_last_line=True
        )
        self.box.add_css_class("keymasq-banner")
        message = Gtk.Box(spacing=10, valign=Gtk.Align.CENTER)
        self.dot = Dot()
        self.dot.set("error")
        # In line with the text's first line.
        self.dot.set_valign(Gtk.Align.START)
        self.dot.set_margin_top(5)
        self.text = Gtk.Label(xalign=0, wrap=True, hexpand=True, use_markup=True)
        message.append(self.dot)
        message.append(self.text)
        self.buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER, halign=Gtk.Align.END)
        self.box.append(message)
        self.box.append(self.buttons)
        self.set_child(self.box)
        self.shown = None

    def show(self, key, title, detail, buttons):
        """Show a message once; the same `key` again keeps the widgets as they are."""
        if self.shown != key:
            self.shown = key
            heading = title if title.endswith((".", "!", "?")) else f"{title}."
            self.text.set_markup(f"<b>{escape(heading)}</b> {escape(detail)}")
            clear(self.buttons)
            for widget in buttons:
                self.buttons.append(widget)
        self.set_reveal_child(True)

    def hide(self):
        self.shown = None
        self.set_reveal_child(False)


def escape(text):
    return GLib.markup_escape_text(text)


# Milliseconds the app may look unfocused before `AppFocus` counts it, so a popover
# taking focus from its window or a brief flip does not.
FOCUS_GRACE_MS = 400


def focused_popover(window):
    """The popover of `window` that shows and holds the focus, such as a menu, or None."""
    focus = window.get_focus()
    popover = focus.get_ancestor(Gtk.Popover) if focus is not None else None
    return popover if popover is not None and popover.get_mapped() else None


class AppFocus:
    """Whether the user is in this app: one of its windows is active, or the focus is
    in a popover of one. Popovers are surfaces of their own on Wayland, and some
    compositors take the window's focus while one shows. Losing focus counts after
    `FOCUS_GRACE_MS`, so moving it to the app's own popover or a brief flip never
    does; a window minimized or on another workspace counts as not focused. A
    popover that closes, as the compositor closes a menu when another app takes the
    focus, is checked again.

    `watch` follows the widget's application while the widget is mapped, and
    `unwatch` stops; `on_change()` runs when `active` changes."""

    def __init__(self, widget, on_change):
        self.widget, self.on_change = widget, on_change
        self.active = False
        self.app = None
        # Signal handlers by window, and the application's own.
        self.handlers = {}
        self.app_handlers = []
        self.timer = None
        # The popover that holds the focus, and its handler.
        self.popover = None

    def watch(self):
        self.unwatch()
        root = self.widget.get_root()
        if not isinstance(root, Gtk.Window):
            return
        self.app = root.get_application()
        for window in self.app.get_windows() if self.app is not None else [root]:
            self._follow(window)
        if root not in self.handlers:
            self._follow(root)
        if self.app is not None:
            self.app_handlers = [
                self.app.connect("window-added", lambda _, window: self._added(window)),
                self.app.connect("window-removed", lambda _, window: self._removed(window)),
            ]
        self.active = self.focused()

    def unwatch(self):
        self._cancel()
        self._hold(None)
        for window in list(self.handlers):
            self._removed(window, check=False)
        for handler in self.app_handlers:
            self.app.disconnect(handler)
        self.app_handlers, self.app = [], None
        self.active = False

    def focused(self):
        """Whether the app has the focus now, without the grace period."""
        return any(
            window.get_visible()
            and not window.is_suspended()
            and (window.is_active() or focused_popover(window) is not None)
            for window in self.handlers
        )

    def _follow(self, window):
        self.handlers[window] = [
            window.connect(signal, lambda *_: self._check())
            for signal in ("notify::is-active", "notify::suspended", "notify::focus-widget")
        ]

    def _added(self, window):
        if window not in self.handlers:
            self._follow(window)
        self._check()

    def _removed(self, window, check=True):
        for handler in self.handlers.pop(window, []):
            window.disconnect(handler)
        if check:
            self._check()

    def _hold(self, popover):
        """Check again once `popover` closed; it may close without moving the focus."""
        if self.popover is not None and self.popover[0] is not popover:
            self.popover[0].disconnect(self.popover[1])
            self.popover = None
        if popover is not None and self.popover is None:
            handler = popover.connect("unmap", lambda *_: GLib.idle_add(self._idle_check))
            self.popover = (popover, handler)

    def _idle_check(self):
        self._check()
        return GLib.SOURCE_REMOVE

    def _check(self):
        if not self.handlers:
            return
        self._hold(
            next(filter(None, (focused_popover(window) for window in self.handlers)), None)
        )
        if self.focused():
            self._cancel()
            self._set(True)
        elif self.active and self.timer is None:
            self.timer = GLib.timeout_add(FOCUS_GRACE_MS, self._expired)

    def _expired(self):
        self.timer = None
        self._set(self.focused())
        return GLib.SOURCE_REMOVE

    def _cancel(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def _set(self, active):
        if active != self.active:
            self.active = active
            self.on_change()


def key_label(text, large=False):
    label = Gtk.Label(label=text)
    label.add_css_class("key-label" if large else "key-inline")
    return label


def percent(share):
    return f"{share:.0%}"


def status_row(title=""):
    """An action row with a status dot in front."""
    row = Adw.ActionRow(title=title)
    row.dot = Dot()
    row.add_prefix(row.dot)
    # Buttons wrap onto a second line on a narrow window.
    row.suffixes = Adw.WrapBox(
        child_spacing=6, line_spacing=6, valign=Gtk.Align.CENTER, halign=Gtk.Align.END, align=1.0
    )
    row.add_suffix(row.suffixes)
    row.shown = None
    return row


def set_status(row, key, state, title, subtitle, buttons):
    """Update a status row; widgets are rebuilt only when `key` changes."""
    row.dot.set(state)
    row.set_title(escape(title))
    row.set_subtitle(escape(subtitle or ""))
    if row.shown != key:
        row.shown = key
        clear(row.suffixes)
        for widget in buttons:
            row.suffixes.append(widget)


class ToggleRow(Adw.PreferencesRow):
    """A row with a segmented choice, such as Top and Bottom. `on_change(value)` runs
    when the user picks one, not when `set_value` shows one. On a narrow window the
    choice goes below the title, so its labels keep their width."""

    def __init__(self, title, options, on_change, subtitle=None):
        super().__init__(title=title, activatable=False, focusable=False)
        self.on_change = on_change
        self.updating = False
        self.box = Gtk.Box(spacing=12, margin_start=12, margin_end=12)
        self.box.add_css_class("toggle-row")
        labels = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True
        )
        labels.append(Gtk.Label(label=title, xalign=0, wrap=True))
        self.subtitle = caption(subtitle or "")
        self.subtitle.set_visible(bool(subtitle))
        labels.append(self.subtitle)
        self.box.append(labels)
        self.group = Adw.ToggleGroup(valign=Gtk.Align.CENTER, halign=Gtk.Align.END)
        self.group.add_css_class("round")
        self.set_options(options)
        self.group.connect("notify::active-name", self._changed)
        self.box.append(self.group)
        self.set_child(self.box)

    def set_options(self, options):
        """Replace the choices without saving the first one as a user selection."""
        self.updating = True
        try:
            self.group.remove_all()
            for value, label in options.items():
                # A toggle's name cannot be empty; the empty value stands for "default".
                self.group.add(Adw.Toggle(name=value or "-", label=label))
            self.group.set_visible(bool(options))
        finally:
            self.updating = False

    def set_subtitle(self, text):
        self.subtitle.set_label(text or "")
        self.subtitle.set_visible(bool(text))

    def set_narrow(self, narrow):
        self.box.set_orientation(Gtk.Orientation.VERTICAL if narrow else Gtk.Orientation.HORIZONTAL)
        self.group.set_halign(Gtk.Align.FILL if narrow else Gtk.Align.END)
        if narrow:
            self.box.add_css_class("narrow")
        else:
            self.box.remove_css_class("narrow")

    def value(self):
        name = self.group.get_active_name()
        return "" if name == "-" else name

    def set_value(self, value):
        self.updating = True
        try:
            if value is None:
                self.group.set_active(Gtk.INVALID_LIST_POSITION)
            else:
                self.group.set_active_name(value or "-")
        finally:
            self.updating = False

    def _changed(self, *_):
        if not self.updating:
            self.on_change(self.value())


def switch_row(title, on_change, subtitle=None):
    """A switch row whose `on_change(active)` runs when the user flips it, not when
    `row.set_value` shows a state. Adw.SwitchRow cannot be subclassed."""
    row = Adw.SwitchRow(title=escape(title))
    if subtitle:
        row.set_subtitle(escape(subtitle))
    row.updating = False

    def set_value(active):
        row.updating = True
        try:
            row.set_active(bool(active))
        finally:
            row.updating = False

    row.set_value = set_value
    row.connect("notify::active", lambda *_: row.updating or on_change(row.get_active()))
    return row


def chip(label, on_remove, remove_label):
    """A removable word, such as a vocabulary term."""
    box = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
    box.add_css_class("chip")
    box.append(Gtk.Label(label=label, margin_start=10))
    remove = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER)
    remove.add_css_class("flat")
    remove.add_css_class("circular")
    remove.set_tooltip_text(remove_label)
    remove.update_property([Gtk.AccessibleProperty.LABEL], [remove_label])
    remove.connect("clicked", lambda *_: on_remove())
    box.append(remove)
    return box


def caption(text="", css=None):
    """A small wrapping label, such as a note below a field."""
    label = Gtk.Label(label=text, xalign=0, wrap=True)
    label.add_css_class("caption")
    for name in css or ("dim-label",):
        label.add_css_class(name)
    return label


def launch_file(widget, path):
    """Open a file or folder with the user's application for it."""
    from gi.repository import Gio

    Gtk.FileLauncher(file=Gio.File.new_for_path(str(path))).launch(
        widget.get_root(), None, None, None
    )
