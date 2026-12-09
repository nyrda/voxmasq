"""Installing the AppImage and updating it, for the settings app run from one.

A loose AppImage opens on `InstallPage`, which installs it or opens the
installed Voxmasq. The installed one checks for a release once a day, shows it
on Home (`update_status`), and updates in `UpdatesDialog`. Both show the
launcher's steps from the Store's `Operation` as they arrive. Every other
installation shows none of this: its Store has no `appimage`.
"""

import re
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import appimage
from . import aio, strings, widgets

APP_ICON = "tools.keymasq.Voxmasq"


def update_status(store):
    """How Home and the updates dialog show updates: `(key, dot, title, subtitle,
    action)`, the action "check", "update", or None. None without updates."""
    status = store.appimage_status
    if status is None or not status.installed or status.loose:
        return None
    installed = status.installed_version or status.version
    if status.pending and status.signing_key:
        return (
            "pending",
            "warning",
            strings.UPDATES_PENDING,
            strings.UPDATES_PENDING_DETAIL,
            "update",
        )
    if not status.signing_key:
        return ("no-key", "idle", strings.UPDATES_NO_KEY, strings.UPDATES_NO_KEY_DETAIL, None)
    if status.missing_update_tools:
        tools = ", ".join(status.missing_update_tools)
        return (
            ("tools", tools),
            "warning",
            strings.UPDATES_MISSING_TOOLS.format(tools=tools),
            strings.UPDATES_MISSING_TOOLS_DETAIL,
            None,
        )
    if store.update_checking:
        return ("checking", "idle", strings.UPDATES_CHECKING, None, None)
    update = store.update
    if update is not None and update.available:
        return (
            ("available", update.available_version),
            "warning",
            strings.UPDATES_AVAILABLE.format(version=update.available_version),
            strings.UPDATES_AVAILABLE_DETAIL.format(installed=installed),
            "update",
        )
    if update is not None:
        return ("current", "ok", strings.UPDATES_CURRENT.format(version=installed), None, "check")
    if store.update_error:
        return (
            ("failed", store.update_error),
            "warning",
            strings.UPDATES_FAILED,
            store.update_error,
            "check",
        )
    return (
        "unchecked",
        "idle",
        strings.UPDATES_UNCHECKED.format(version=installed),
        strings.UPDATES_UNCHECKED_DETAIL,
        "check",
    )


def notes_markup(text):
    """Release notes in Markdown as Pango markup: headings in bold, lists with
    bullets, links and emphasis as plain text."""
    lines = []
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        # [text](url) reads as its text.
        stripped = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", stripped)
        stripped = stripped.replace("**", "").replace("`", "")
        if heading := re.match(r"#{1,6}\s+(.*)", stripped):
            lines.append(f"<b>{widgets.escape(heading.group(1))}</b>")
        elif bullet := re.match(r"[*+-]\s+(.*)", stripped):
            lines.append(f"• {widgets.escape(bullet.group(1))}")
        else:
            lines.append(widgets.escape(stripped))
    return "\n".join(lines).strip()


class Progress(Gtk.Box):
    """An install or update while it runs and once it ended: its step, the
    launcher's output under Details, and the buttons that follow."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.spinner = Adw.Spinner(halign=Gtk.Align.CENTER)
        self.spinner.set_size_request(32, 32)
        self.append(self.spinner)
        self.buffer = Gtk.TextBuffer()
        view = Gtk.TextView(
            buffer=self.buffer, editable=False, cursor_visible=False, monospace=True
        )
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        for side in ("top", "bottom", "left", "right"):
            getattr(view, f"set_{side}_margin")(8)
        scrolled = Gtk.ScrolledWindow(min_content_height=160, max_content_height=240)
        scrolled.set_child(view)
        scrolled.add_css_class("card")
        self.details = Gtk.Expander(label=strings.DETAILS)
        self.details.set_child(scrolled)
        self.append(self.details)
        self.buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        self.append(self.buttons)
        self.operation = None
        self.shown_lines = 0
        self.shown = None

    def show(self, operation, buttons_key, buttons):
        """Follow `operation`; the buttons are rebuilt when `buttons_key` changes."""
        if operation is not self.operation:
            self.operation, self.shown_lines = operation, 0
            self.buffer.set_text("")
            self.details.set_expanded(False)
        for line in operation.lines[self.shown_lines :]:
            self.buffer.insert(self.buffer.get_end_iter(), line + "\n")
        self.shown_lines = len(operation.lines)
        self.spinner.set_visible(operation.running)
        if operation.error and buttons_key != self.shown:
            self.details.set_expanded(True)
        if buttons_key != self.shown:
            self.shown = buttons_key
            widgets.clear(self.buttons)
            for widget in buttons:
                self.buttons.append(widget)


class InstallPage(Adw.Bin):
    """What a loose AppImage shows before the settings: install it, or open the
    installed Voxmasq."""

    def __init__(self, window, store):
        super().__init__()
        self.window, self.store = window, store
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.page = Adw.StatusPage(icon_name=APP_ICON, vexpand=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp = Adw.Clamp(maximum_size=520, child=box)
        self.notes = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False)
        box.append(self.notes)
        self.offer = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        box.append(self.offer)
        self.progress = Progress()
        box.append(self.progress)
        self.checking = Adw.Spinner(halign=Gtk.Align.CENTER)
        self.checking.set_size_request(32, 32)
        box.append(self.checking)
        self.page.set_child(clamp)
        view.set_content(self.page)
        self.set_child(view)
        # The install whose outcome was dismissed with Back.
        self.dismissed = None
        self.shown = None
        store.listen(self.update)
        self.update(store)

    def _buttons(self, key, buttons):
        if self.shown != key:
            self.shown = key
            widgets.clear(self.offer)
            for widget in buttons:
                widget.add_css_class("pill")
                self.offer.append(widget)

    def _set(self, title, description, mode):
        self.page.set_title(title)
        self.page.set_description(widgets.escape(description or ""))
        self.checking.set_visible(mode == "checking")
        self.offer.set_visible(mode == "offer")
        self.progress.set_visible(mode == "progress")
        if mode != "offer":
            self.notes.set_visible(False)

    def update(self, store):
        operation = store.operation
        if (
            operation is not None
            and operation.kind == "install"
            and operation is not self.dismissed
        ):
            self._show_operation(operation)
            return
        status = store.appimage_status
        if status is None:
            if store.appimage_error:
                self._set(
                    strings.INSTALL_FAILED,
                    strings.INSTALL_FAILED_STATUS.format(error=store.appimage_error),
                    "offer",
                )
                self._buttons(
                    "error",
                    [
                        widgets.button(strings.INSTALL_QUIT, self.window.close),
                        widgets.button(strings.INSTALL_CONTINUE, self.window.skip_install),
                    ],
                )
            else:
                self._set(strings.INSTALL_CHECKING, None, "checking")
            return
        wanted = appimage.need(status)
        install = widgets.button(
            strings.INSTALL, lambda: store.run_appimage("install"), style="suggested-action"
        )
        if wanted == "install":
            self._set(strings.INSTALL_TITLE, strings.INSTALL_BODY, "offer")
            self._buttons(
                "install", [widgets.button(strings.INSTALL_QUIT, self.window.close), install]
            )
        elif wanted == "open":
            self._set(
                strings.INSTALLED_TITLE.format(version=status.installed_version),
                strings.INSTALLED_BODY,
                "offer",
            )
            self._buttons(
                "open",
                [
                    widgets.button(strings.INSTALLED_AGAIN, lambda: store.run_appimage("install")),
                    self._open_button(strings.INSTALLED_OPEN),
                ],
            )
        elif wanted == "other":
            self._set(
                strings.OTHER_TITLE.format(installed=status.installed_version),
                strings.OTHER_BODY.format(version=status.version),
                "offer",
            )
            self._buttons(
                ("other", status.installed_version),
                [
                    widgets.button(
                        strings.OTHER_INSTALL.format(version=status.version),
                        lambda: store.run_appimage("install"),
                    ),
                    self._open_button(
                        strings.OTHER_OPEN.format(installed=status.installed_version)
                    ),
                ],
            )
        self._notes(status, wanted)

    def _open_button(self, label):
        button = widgets.button(label, self.window.restart_installed, style="suggested-action")
        button.add_css_class("pill")
        return button

    def _notes(self, status, wanted):
        notes = []
        if wanted == "install":
            home = str(Path.home())
            wrapper = status.wrapper
            if wrapper.startswith(home + "/"):
                wrapper = "~" + wrapper.removeprefix(home)
            notes.append(strings.INSTALL_WHERE.format(wrapper=wrapper))
            if not status.on_path:
                notes.append(strings.INSTALL_NOT_ON_PATH)
        if status.missing_install_tools:
            notes.append(
                strings.INSTALL_MISSING_TOOLS.format(tools=", ".join(status.missing_install_tools))
            )
        self.notes.set_label(" ".join(notes))
        self.notes.set_visible(bool(notes))
        for name in ("warning", "dim-label"):
            self.notes.remove_css_class(name)
        self.notes.add_css_class("warning" if status.missing_install_tools else "dim-label")

    def _show_operation(self, operation):
        if operation.running:
            step = f"{operation.step}…" if operation.step else strings.STARTING
            self._set(strings.INSTALLING, step, "progress")
            self.progress.show(operation, "running", [])
        elif operation.error:
            self._set(strings.INSTALL_FAILED, operation.error, "progress")
            self.progress.show(
                operation,
                "failed",
                [widgets.button(strings.BACK, lambda: self._dismiss(operation))],
            )
        else:
            self._set(strings.INSTALL_DONE, strings.INSTALL_DONE_BODY, "progress")
            self.progress.show(operation, "done", [self._open_button(strings.INSTALLED_OPEN)])
        self.shown = None

    def _dismiss(self, operation):
        self.dismissed = operation
        self.update(self.store)


class UpdatesDialog(Adw.Dialog):
    """The installed AppImage's version, a check for a new release with its notes,
    and the update."""

    def __init__(self, window, store):
        super().__init__(title=strings.UPDATES_TITLE, content_width=560)
        self.window, self.store = window, store
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_vhomogeneous(False)
        view.set_content(self.stack)
        self.set_child(view)

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        page.add(group)
        self.version = Adw.ActionRow(title=strings.UPDATES_INSTALLED)
        self.version.add_css_class("property")
        group.add(self.version)
        self.row = widgets.status_row()
        group.add(self.row)
        self.notes_group = Adw.PreferencesGroup(title=strings.UPDATES_NOTES)
        self.notes = Gtk.Label(
            wrap=True, xalign=0, selectable=True, use_markup=True, margin_top=12, margin_bottom=12
        )
        self.notes.set_margin_start(12)
        self.notes.set_margin_end(12)
        notes_card = Gtk.Box()
        notes_card.add_css_class("card")
        notes_card.append(self.notes)
        self.notes_group.add(notes_card)
        page.add(self.notes_group)
        self.stack.add_named(page, "overview")

        # A box rather than an Adw.StatusPage, whose scrolling would keep the
        # dialog at the overview's height.
        running = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=12,
            margin_top=12,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
        )
        running.append(Gtk.Image(icon_name=APP_ICON, pixel_size=64))
        self.title = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.title.add_css_class("title-2")
        running.append(self.title)
        self.description = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        running.append(self.description)
        self.progress = Progress()
        running.append(self.progress)
        self.stack.add_named(running, "progress")
        self.dismissed = None
        store.listen(self.update)
        self.update(store)

    def update(self, store):
        operation = store.operation
        if operation is not None and operation.kind == "update" and operation is not self.dismissed:
            self.stack.set_visible_child_name("progress")
            self.set_can_close(not operation.running)
            if operation.running:
                self.title.set_label(strings.UPDATING)
                self.description.set_label(
                    f"{operation.step}…" if operation.step else strings.STARTING
                )
                self.progress.show(operation, "running", [])
            elif operation.error:
                self.title.set_label(strings.UPDATE_FAILED)
                self.description.set_label(operation.error)
                self.progress.show(
                    operation,
                    "failed",
                    [widgets.button(strings.BACK, lambda: self._dismiss(operation))],
                )
            else:
                self.title.set_label(strings.UPDATE_DONE)
                self.description.set_label(strings.UPDATE_DONE_BODY)
                restart = widgets.button(
                    strings.RESTART, self.window.restart_installed, style="suggested-action"
                )
                restart.add_css_class("pill")
                self.progress.show(operation, "done", [restart])
            return
        self.stack.set_visible_child_name("overview")
        status = store.appimage_status
        self.version.set_subtitle(
            widgets.escape((status.installed_version or status.version) if status else "")
        )
        shown = update_status(store)
        if shown is None:
            self.row.set_visible(False)
            self.notes_group.set_visible(False)
            return
        key, dot, title, subtitle, action = shown
        buttons = []
        if action == "check":
            label = strings.UPDATES_RETRY if store.update_error else strings.UPDATES_CHECK
            buttons.append(widgets.button(label, lambda: aio.spawn(store.check_update())))
        elif action == "update":
            buttons.append(
                widgets.button(
                    strings.UPDATES_UPDATE,
                    lambda: store.run_appimage("update"),
                    style="suggested-action",
                )
            )
        widgets.set_status(self.row, key, dot, title, subtitle, buttons)
        self._show_notes(store)

    def _show_notes(self, store):
        update = store.update
        if update is None or not update.available:
            self.notes_group.set_visible(False)
            return
        self.notes_group.set_visible(True)
        notes = store.release_notes.get(update.available_version)
        if notes is None:
            self.notes.set_markup(widgets.escape(strings.UPDATES_NOTES_LOADING))
        elif notes:
            self.notes.set_markup(notes_markup(notes))
        else:
            self.notes.set_markup(widgets.escape(strings.UPDATES_NOTES_MISSING))
        link = (update.release_url, strings.UPDATES_ON_GITHUB)
        if getattr(self, "link", None) != link:
            self.link = link
            if hasattr(self, "link_button"):
                self.notes_group.set_header_suffix(None)
            self.link_button = widgets.button(
                strings.UPDATES_ON_GITHUB,
                lambda: widgets.open_uri(self, update.release_url),
                link=True,
            )
            self.notes_group.set_header_suffix(self.link_button)

    def _dismiss(self, operation):
        self.dismissed = operation
        self.update(self.store)
