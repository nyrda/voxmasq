"""Where Voxmasq's own programs are, for every way of installing it.

Each lookup takes its environment variable first, which packaging wrappers and
tests set, then the install layout, then PATH. Packages install the Qwen worker
with its libraries, and the overlay with its font, in `<prefix>/lib/voxmasq`, a
directory of their own, and the Python package anywhere the interpreter finds
it.
"""

import ctypes.util
import importlib.util
import os
import shutil
import site
import sys
from pathlib import Path

WORKER = "qwen-live-worker"
OVERLAY = "voxmasq-overlay"
# Relative to an install prefix, as VOXMASQ_PRIVATE_DIR in native/qwen/CMakeLists.txt.
PRIVATE_DIR = Path("lib/voxmasq")


def prefixes():
    """Install prefixes to search for Voxmasq's programs, the Python package's own first."""
    package = Path(__file__).resolve().parent
    found = []
    # <prefix>/lib/pythonX.Y/site-packages/voxmasq, or lib/python3/dist-packages.
    if len(package.parents) > 3 and package.parents[2].name in {"lib", "lib64"}:
        found.append(package.parents[3])
    found += [Path(sys.prefix), Path(site.getuserbase()), Path("/usr/local"), Path("/usr")]
    return list(dict.fromkeys(found))


def find(name, variable):
    """One of Voxmasq's programs: the variable's path, then the private
    directory of each prefix, then PATH, or None when none is installed."""
    if path := os.environ.get(variable):
        return path
    for prefix in prefixes():
        path = prefix / PRIVATE_DIR / name
        if os.access(path, os.X_OK) and path.is_file():
            return str(path)
    return shutil.which(name)


def qwen_worker():
    """The Qwen worker's path, or None when qwen-local is not installed."""
    return find(WORKER, "VOXMASQ_QWEN_WORKER")


def tool(name):
    """A helper program such as pw-record: the copy beside Voxmasq where the
    installation bundles one, as the AppImage does, otherwise the name for PATH."""
    if directory := os.environ.get("VOXMASQ_TOOLS_DIR"):
        path = Path(directory) / name
        if os.access(path, os.X_OK) and path.is_file():
            return str(path)
    return name


def default_backend():
    """qwen-local where its worker is installed, the hosted Voxtral backend otherwise."""
    if name := os.environ.get("VOXMASQ_DEFAULT_BACKEND"):
        return name
    return "qwen-local" if qwen_worker() else "voxtral-api"


def overlay():
    """The overlay's path, or None when it is not installed."""
    return find(OVERLAY, "VOXMASQ_OVERLAY")


def gui_command():
    """The command that runs the settings app: the same interpreter by default."""
    if path := os.environ.get("VOXMASQ_GUI"):
        return [path]
    return [sys.executable, "-m", "voxmasq.gui"]


def gui_installed():
    """Whether the settings app can start, without loading GTK: PyGObject with
    GTK 4 and libadwaita."""
    if path := os.environ.get("VOXMASQ_GUI"):
        return shutil.which(path) is not None
    return (
        importlib.util.find_spec("gi") is not None
        and ctypes.util.find_library("gtk-4") is not None
        and ctypes.util.find_library("adwaita-1") is not None
    )


def executable():
    """The `voxmasq` command that runs this installation, for the service and the
    Keymasq superkey, or None when there is none, such as under `nix run`.

    VOXMASQ_EXECUTABLE names it for packages whose program path is not stable,
    such as an AppImage. Otherwise it is the script that started this process,
    then `voxmasq` on PATH. Nix's Python wrapper reports the store path of the
    unwrapped script, which skips the package's wrapper and disappears on
    garbage collection, so a Nix store script counts only from PATH. A path on
    PATH is kept as found, not resolved, so a profile link such as
    ~/.nix-profile/bin/voxmasq survives upgrades.
    """
    if path := os.environ.get("VOXMASQ_EXECUTABLE"):
        return Path(path)
    started = sys.argv[0] if sys.argv else ""
    if (
        "/" in started
        and Path(started).name == "voxmasq"
        and not Path(started).absolute().is_relative_to("/nix/store")
        and os.access(started, os.X_OK)
    ):
        return Path(started).absolute()
    found = shutil.which("voxmasq")
    return Path(found).absolute() if found else None
