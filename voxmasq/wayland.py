"""The Wayland display the daemon's clipboard and overlay connect to.

A systemd user service keeps the environment it started with. At login, the
user manager often starts the service before the compositor exports
`WAYLAND_DISPLAY` to it, and a compositor that restarts may get a new socket.
So before each recording, and when asked for its health, the daemon checks that
its display's socket exists, and otherwise takes the user manager's current
`WAYLAND_DISPLAY`, which programs it starts then inherit.
"""

import asyncio
import errno
import os
import socket as _socket
import stat
import sys
from pathlib import Path

MANAGER_SECONDS = 2
IMPORT_HINT = (
    "import it into the systemd user manager with "
    "`systemctl --user import-environment WAYLAND_DISPLAY`, or have the compositor run "
    "`dbus-update-activation-environment --systemd WAYLAND_DISPLAY` at login"
)


def _connectable(path):
    """True when a compositor is actively listening on Unix socket `path`."""
    probe = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    try:
        probe.setblocking(False)
        probe.connect(str(path))
        return True
    except BlockingIOError:
        return True
    except OSError as error:
        return error.errno == errno.EAGAIN
    finally:
        probe.close()


def socket(display, env=None):
    """The socket `display` names, as libwayland finds it, if a compositor listens on it."""
    env = os.environ if env is None else env
    if not display:
        return None
    if display.startswith("/"):
        path = Path(display)
    elif runtime := env.get("XDG_RUNTIME_DIR"):
        path = Path(runtime) / display
    else:
        return None
    try:
        if not stat.S_ISSOCK(path.stat().st_mode):
            return None
    except OSError:
        return None
    return path if _connectable(path) else None


def identity(display=None, env=None):
    """(display, dev, ino) of `display`'s live socket, or None when it is missing."""
    env = os.environ if env is None else env
    display = env.get("WAYLAND_DISPLAY") if display is None else display
    path = socket(display, env)
    if path is None:
        return None
    try:
        info = path.stat()
    except OSError:
        return None
    return (display, info.st_dev, info.st_ino)


def problem(display, env=None):
    """Why `display` cannot be reached, or None when its socket exists."""
    if socket(display, env):
        return None
    if not display:
        return f"No Wayland display: WAYLAND_DISPLAY is not set; {IMPORT_HINT}"
    return f"Wayland display {display} is gone; {IMPORT_HINT}, then restart voxmasq.service"


async def manager_display():
    """The systemd user manager's `WAYLAND_DISPLAY`, or None."""
    from .service import systemctl

    try:
        async with asyncio.timeout(MANAGER_SECONDS):
            code, output = await systemctl("show-environment")
    except (OSError, TimeoutError):
        return None
    if code != 0:
        return None
    for line in output.splitlines():
        name, _, value = line.partition("=")
        # systemctl quotes values with special characters as $'…'; socket names have none.
        if name == "WAYLAND_DISPLAY" and value and not value.startswith("$'"):
            return value
    return None


async def refresh():
    """Make the daemon's display reachable if the user manager knows a live one;
    return the display, whether it is `connected`, and the `error` when it is not."""
    own = os.environ.get("WAYLAND_DISPLAY")
    if socket(own):
        return {"display": own, "connected": True, "error": None}
    found = await manager_display()
    if found and found != own and socket(found):
        os.environ["WAYLAND_DISPLAY"] = found
        print(
            f"Voxmasq: using Wayland display {found} from the systemd user manager",
            file=sys.stderr,
            flush=True,
        )
        return {"display": found, "connected": True, "error": None}
    return {"display": own, "connected": False, "error": problem(own)}
