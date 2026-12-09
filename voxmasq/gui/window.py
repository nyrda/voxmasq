"""The main window: a sidebar of pages, the Keymasq banner, and the first run.

A loose AppImage opens on the install page instead, until it is installed or the
installed Voxmasq is opened."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from .. import __version__, appimage, firstrun, keymasq
from . import aio, strings, widgets
from .appimage import InstallPage, UpdatesDialog
from .correction import CorrectionPage
from .home import HomePage
from .instructions import InstructionsPage
from .output import OutputPage
from .transcription import TranscriptionPage
from .vocabulary import VocabularyPage
from .welcome import Welcome

PAGES = (
    ("home", strings.HOME, "user-home-symbolic", HomePage),
    ("transcription", strings.TRANSCRIPTION, "voxmasq-microphone-symbolic", TranscriptionPage),
    ("correction", strings.CORRECTION, "document-edit-symbolic", CorrectionPage),
    ("instructions", strings.INSTRUCTIONS, "chat-message-new-symbolic", InstructionsPage),
    ("vocabulary", strings.VOCABULARY, "accessories-dictionary-symbolic", VocabularyPage),
    ("output", strings.OUTPUT, "insert-text-symbolic", OutputPage),
)


class Window(Adw.ApplicationWindow):
    def __init__(self, application, store, setup=False):
        super().__init__(application=application, title=strings.APP_NAME)
        self.set_default_size(880, 680)
        self.set_size_request(360, 480)
        self.store = store
        self.closing = False

        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        self.stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE, hhomogeneous=False
        )
        self.toasts.set_child(self.stack)

        self.split = Adw.NavigationSplitView(min_sidebar_width=180, max_sidebar_width=240)
        self.stack.add_named(self.split, "main")
        self.split.set_sidebar(self._sidebar())
        self.split.set_content(self._content())
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 600sp"))
        breakpoint.add_setter(self.split, "collapsed", True)
        # Pages show shorter buttons on a narrow window.
        self.narrow = False
        breakpoint.connect("apply", lambda *_: self._set_narrow(True))
        breakpoint.connect("unapply", lambda *_: self._set_narrow(False))
        self.add_breakpoint(breakpoint)

        self.welcome = None
        self._actions()
        self.connect("close-request", self._close_request)
        store.listen(self.update)
        self.first = setup or firstrun.should_open(store.config_path)
        self.install = None
        if store.appimage is not None:
            # Until the launcher says whether this AppImage is installed.
            self.install = InstallPage(self, store)
            self.stack.add_named(self.install, "install")
            self.stack.set_visible_child_name("install")
        else:
            self._open()

    def _open(self):
        if self.first:
            self.show_setup()
        else:
            self.stack.set_visible_child_name("main")

    # Layout

    def _sidebar(self):
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        view.add_top_bar(header)
        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("navigation-sidebar")
        for name, title, icon, _ in PAGES:
            row = Gtk.ListBoxRow()
            row.name = name
            box = Gtk.Box(spacing=12, margin_start=6, margin_end=6, margin_top=4, margin_bottom=4)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=title, xalign=0))
            row.set_child(box)
            self.sidebar.append(row)
        self.sidebar.connect("row-activated", lambda _, row: self.show_page(row.name))
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scrolled.set_child(self.sidebar)
        view.set_content(scrolled)
        return Adw.NavigationPage(title=strings.APP_NAME, child=view)

    def _content(self):
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        menu = Gio.Menu()
        menu.append(strings.MENU_SETUP, "win.setup")
        menu.append(strings.MENU_FOLDER, "win.folder")
        menu.append(strings.MENU_CONFIG, "win.config")
        if self.store.appimage is not None:
            menu.append(strings.MENU_UPDATES, "win.updates")
        menu.append(strings.MENU_ABOUT, "win.about")
        header.pack_end(
            Gtk.MenuButton(
                icon_name="open-menu-symbolic",
                menu_model=menu,
                tooltip_text=strings.MENU_MAIN,
            )
        )
        view.add_top_bar(header)
        self.banner = widgets.Banner()
        self.config_banner = widgets.Banner()
        view.add_top_bar(self.banner)
        view.add_top_bar(self.config_banner)
        self.pages = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE, hhomogeneous=False
        )
        self.page_widgets = {name: page(self, self.store) for name, _, _, page in PAGES}
        for name, page in self.page_widgets.items():
            self.pages.add_named(page, name)
        view.set_content(self.pages)
        self.content = Adw.NavigationPage(title=strings.HOME, child=view)
        self.sidebar.select_row(self.sidebar.get_row_at_index(0))
        return self.content

    def _actions(self):
        for name, callback in (
            ("setup", lambda *_: self.show_setup()),
            ("folder", lambda *_: self._open_folder()),
            ("config", lambda *_: self._open_config()),
            ("about", lambda *_: self._about()),
            ("updates", lambda *_: self.show_updates()),
        ):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", callback)
            self.add_action(action)

    def _set_narrow(self, narrow):
        self.narrow = narrow
        self.store.changed()

    # Navigation

    def show_page(self, name):
        self.pages.set_visible_child_name(name)
        title = next(title for page, title, *_ in PAGES if page == name)
        self.content.set_title(title)
        for index, (page, *_) in enumerate(PAGES):
            if page == name:
                self.sidebar.select_row(self.sidebar.get_row_at_index(index))
        self.split.set_show_content(True)
        self._update_banner(self.store)

    def show_setup(self):
        if self.welcome is not None:
            self.stack.remove(self.welcome)
        self.welcome = Welcome(self, self.store)
        self.stack.add_named(self.welcome, "setup")
        self.stack.set_visible_child_name("setup")

    def finish_setup(self):
        aio.spawn(aio.blocking(firstrun.mark_done))
        self.stack.set_visible_child_name("main")
        self.show_page("home")
        if self.welcome is not None:
            welcome, self.welcome = self.welcome, None
            # Removed once the transition ended, which also releases its capture.
            GLib.timeout_add(400, lambda: self.stack.remove(welcome) or False)

    def skip_install(self):
        if self.install is not None:
            self.stack.remove(self.install)
            self.install = None
            self._open()

    def show_updates(self):
        UpdatesDialog(self, self.store).present(self)

    def restart_installed(self):
        """Close, and open the installed Voxmasq's settings in this window's place."""
        status = self.store.appimage_status
        if status is None or not status.wrapper:
            return

        async def run():
            wrapper = status.wrapper
            if not await aio.blocking(os.access, wrapper, os.X_OK):
                raise OSError(f"{wrapper} is missing")
            env = await aio.blocking(self.store.appimage.environment)
            argv = [wrapper, "--config", str(self.store.config_path), "gui"]
            self.get_application().restart = (argv, env)
            self._quit()

        aio.spawn(
            run(),
            on_error=lambda e: self.toast(
                strings.UPDATES_RESTART_FAILED.format(error=aio.message(e))
            ),
        )

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=widgets.escape(text), timeout=4))

    def open_keymasq(self):
        def failed(error):
            self.toast(strings.KEYMASQ_OPEN_FAILED.format(error=aio.message(error)))

        aio.spawn(keymasq.open_gui(), on_error=failed)

    def _open_folder(self):
        folder = Gio.File.new_for_path(str(self.store.config_path.parent))
        Gtk.FileLauncher(file=folder).launch(self, None, None, None)

    def _open_config(self):
        # Before the first change there is no file yet; its folder shows that.
        path = self.store.config_path
        widgets.launch_file(self, path if path.exists() else path.parent)

    def _about(self):
        about = Adw.AboutDialog(
            application_name=strings.APP_NAME,
            application_icon="tools.keymasq.Voxmasq",
            version=__version__,
            developer_name="nyrda",
            website=strings.WEBSITE,
            issue_url=strings.ISSUES,
            license_type=Gtk.License.MIT_X11,
        )
        about.present(self)

    # Updates

    def _update_banner(self, store):
        report = store.keymasq
        if (
            self.pages.get_visible_child_name() == "home"
            or report is None
            or (report["reachable"] and report["connected"])
        ):
            self.banner.hide()
        elif not report["reachable"]:
            self.banner.show(
                "missing",
                strings.KEYMASQ_MISSING,
                strings.KEYMASQ_MISSING_DETAIL,
                [
                    widgets.button(
                        strings.KEYMASQ_GET,
                        lambda: widgets.open_uri(self, strings.KEYMASQ_URL),
                        link=True,
                    ),
                    widgets.button(strings.KEYMASQ_CHECK, store.wake),
                ],
            )
        else:
            self.banner.show(
                "disconnected",
                strings.KEYMASQ_DISCONNECTED,
                strings.KEYMASQ_DISCONNECTED_DETAIL,
                [widgets.button(strings.KEYMASQ_CHECK, store.wake)],
            )

    def update(self, store):
        if self.install is not None and store.appimage_status is not None:
            installing = store.operation is not None and store.operation.kind == "install"
            if appimage.need(store.appimage_status) is None and not installing:
                # The installed AppImage goes on as any other installation.
                self.skip_install()
        self._update_banner(store)
        reload = (store.health or {}).get("reload") or {}
        if store.config_error:
            self.config_banner.show(
                ("config", store.config_error),
                strings.CONFIG_ERROR,
                strings.CONFIG_ERROR_DETAIL.format(error=store.config_error),
                [widgets.button(strings.MENU_FOLDER, self._open_folder)],
            )
        elif reload and not reload.get("ok", True):
            self.config_banner.show(
                ("reload", reload.get("file"), reload.get("error")),
                strings.CONFIG_ERROR,
                strings.CONFIG_RELOAD_ERROR.format(file=reload["file"], error=reload["error"]),
                [widgets.button(strings.MENU_FOLDER, self._open_folder)],
            )
        else:
            self.config_banner.hide()

    def _close_request(self, *_):
        if self.closing:
            return False
        if self.store.appimage_busy():
            # The launcher holds its lock until it finished; let it.
            self.toast(strings.UPDATES_BUSY)
            return True
        running = self.store.downloading()
        if not running:
            self._quit()
            return True
        dialog = Adw.AlertDialog(heading=strings.CLOSE_HEADING, body=strings.CLOSE_BODY)
        dialog.add_response("keep", strings.CLOSE_KEEP)
        dialog.add_response("close", strings.CLOSE_STOP)
        dialog.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _, response: response == "close" and self._quit())
        dialog.present(self)
        return True

    def _quit(self):
        """Stop every task, so downloads end and keep their parts, then close."""
        self.closing = True
        self.set_visible(False)

        async def stop():
            await aio.shutdown()
            # With a dialog open, closing the window closes only the dialog.
            while (dialog := self.get_visible_dialog()) is not None:
                dialog.force_close()
            self.close()

        aio.spawn(stop())
