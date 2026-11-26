"""The settings app: an Adw.Application with one window, run as `voxmasq gui`.

The application ID makes it single-instance: starting it again presents the
window of the one that runs. `--setup` opens the first run.
"""

import argparse
import logging
import os
import sys
from pathlib import Path

from . import aio

APP_ID = "tools.keymasq.Voxmasq"
# Adw.WrapBox arrived in 1.7.
MINIMUM_ADWAITA = (1, 7)
DATA = Path(__file__).with_name("data")


def main(argv=None):
    argv = sys.argv if argv is None else argv
    options = argparse.ArgumentParser(prog="voxmasq gui", description="Voxmasq settings")
    options.add_argument("--config", type=Path, help="The config.toml to edit")
    options.add_argument("--setup", action="store_true", help="Open the first run")
    args, rest = options.parse_known_args(argv[1:])
    logging.basicConfig(level=logging.INFO, format="voxmasq gui: %(message)s")
    aio.install()
    # GTK_THEME=Adwaita replaces libadwaita's own stylesheet with GTK's older one,
    # which breaks its widgets; its dark variant becomes the dark colour scheme.
    theme = os.environ.get("GTK_THEME", "")
    dark = None
    if theme.split(":")[0].lower() == "adwaita":
        del os.environ["GTK_THEME"]
        dark = theme.lower().endswith(":dark")

    import gi

    try:
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gio, GLib, Gtk
    except (ImportError, ValueError) as error:
        print(f"voxmasq gui: GTK 4 or libadwaita is not installed: {error}", file=sys.stderr)
        return 1
    if (Adw.get_major_version(), Adw.get_minor_version()) < MINIMUM_ADWAITA:
        print(
            "voxmasq gui: the settings app needs libadwaita "
            f"{'.'.join(map(str, MINIMUM_ADWAITA))} or newer, this system has "
            f"{Adw.get_major_version()}.{Adw.get_minor_version()}",
            file=sys.stderr,
        )
        return 1

    from ..config import config_path
    from . import strings
    from .state import Store
    from .window import Window

    class Application(Adw.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.window = None
            self.store = None
            self.set_option_context_parameter_string(None)

        def do_startup(self):
            Adw.Application.do_startup(self)
            GLib.set_application_name(strings.APP_NAME)
            if dark:
                Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
            display = Gdk.Display.get_default()
            Gtk.IconTheme.get_for_display(display).add_search_path(str(DATA / "icons"))
            css = Gtk.CssProvider()
            css.load_from_path(str(DATA / "style.css"))
            Gtk.StyleContext.add_provider_for_display(
                display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            quit_action = Gio.SimpleAction(name="quit")
            quit_action.connect("activate", lambda *_: self.window and self.window.close())
            self.add_action(quit_action)
            self.set_accels_for_action("app.quit", ["<Control>q"])
            self.set_accels_for_action("window.close", ["<Control>w"])

        def do_command_line(self, command_line):
            # Arguments of a second start reach the running instance here.
            ours, _ = options.parse_known_args(command_line.get_arguments()[1:])
            wanted = (ours.config or config_path()).expanduser().absolute()
            if self.store is not None and wanted != self.store.config_path.expanduser().absolute():
                command_line.printerr(
                    f"Voxmasq's settings are open for {self.store.config_path}; close them "
                    f"to open {wanted}\n"
                )
                return 1
            self.open(wanted, ours.setup)
            return 0

        def open(self, config, setup=False):
            if self.window is None:
                self.store = Store(config)
                self.window = Window(self, self.store, setup=setup)
                self.store.start()
                self.store.refresh_soon()
            elif setup:
                self.window.show_setup()
            self.window.present()

    application = Application()
    forwarded = [
        *(["--setup"] if args.setup else []),
        "--config",
        str(args.config or config_path()),
    ]
    return application.run([argv[0], *forwarded, *rest])


if __name__ == "__main__":
    sys.exit(main())
