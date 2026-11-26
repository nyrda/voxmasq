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
