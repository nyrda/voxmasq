import json
import sys

import pytest

from voxmasq import correction
from voxmasq.process import host_environment

RUNTIME = "/home/user/.local/share/voxmasq/runtime/0123"
APPIMAGE = {
    "VOXMASQ_APPDIR": RUNTIME,
    "APPDIR": "/tmp/.mount_Voxmasq",
    "APPIMAGE": "/home/user/Voxmasq.AppImage",
    "ARGV0": "Voxmasq.AppImage",
    "VOXMASQ_LAUNCHER": "/home/user/Voxmasq.AppImage",
    "PYTHONHOME": RUNTIME,
    "GI_TYPELIB_PATH": f"{RUNTIME}/lib/girepository-1.0",
    "VOXMASQ_TOOLS_DIR": f"{RUNTIME}/bin",
    "XDG_DATA_DIRS": f"{RUNTIME}/share:/usr/local/share:/usr/share",
    "PATH": "/tmp/.mount_Voxmasq/bin:/home/user/.local/bin:/usr/bin",
}
HOST = {
    "HOME": "/home/user",
    "DISPLAY": ":0",
    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
    "VOXMASQ_EXECUTABLE": "/home/user/.local/bin/voxmasq",
}


def test_host_programs_get_the_environment_without_the_appimage():
    assert host_environment({**HOST, **APPIMAGE}) == {
        **HOST,
        "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
        "PATH": "/home/user/.local/bin:/usr/bin",
    }


def test_outside_the_appimage_the_environment_is_unchanged():
    # APPDIR alone may come from another AppImage that started Voxmasq.
    env = {**HOST, "APPDIR": "/tmp/.mount_Other", "PATH": "/tmp/.mount_Other/bin:/usr/bin"}
    assert host_environment(env) == env


@pytest.mark.asyncio
async def test_correction_engines_start_without_the_appimage(monkeypatch):
    for name, value in APPIMAGE.items():
        monkeypatch.setenv(name, value)
    show = "import json, os; print(json.dumps(dict(os.environ)))"
    process = await correction.spawn([sys.executable, "-c", show])
    output, _ = await process.communicate()
    started = json.loads(output)
    assert not [value for value in started.values() if RUNTIME in value or ".mount_" in value]
    assert started["XDG_DATA_DIRS"] == "/usr/local/share:/usr/share"
