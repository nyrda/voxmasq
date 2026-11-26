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
        self.box = Gtk.Box(spacing=12)
        self.box.add_css_class("keymasq-banner")
        self.dot = Dot()
        self.dot.set("error")
        self.text = Gtk.Label(xalign=0, wrap=True, hexpand=True, use_markup=True)
        self.buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.box.append(self.dot)
        self.box.append(self.text)
        self.box.append(self.buttons)
        self.set_child(self.box)
        self.shown = None

    def show(self, key, title, detail, buttons):
        """Show a message once; the same `key` again keeps the widgets as they are."""
        if self.shown != key:
            self.shown = key
            self.text.set_markup(f"<b>{escape(title)}</b> {escape(detail)}")
            clear(self.buttons)
            for widget in buttons:
                self.buttons.append(widget)
        self.set_reveal_child(True)

    def hide(self):
        self.shown = None
        self.set_reveal_child(False)


def escape(text):
    return GLib.markup_escape_text(text)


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
        child_spacing=6, line_spacing=6, valign=Gtk.Align.CENTER, halign=Gtk.Align.END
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
        if subtitle:
            labels.append(caption(subtitle))
        self.box.append(labels)
        self.group = Adw.ToggleGroup(valign=Gtk.Align.CENTER, halign=Gtk.Align.END)
        self.group.add_css_class("round")
        for value, label in options.items():
            # A toggle's name cannot be empty; the empty value stands for "default".
            self.group.add(Adw.Toggle(name=value or "-", label=label))
        self.group.connect("notify::active-name", self._changed)
        self.box.append(self.group)
        self.set_child(self.box)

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
