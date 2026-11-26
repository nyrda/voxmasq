"""Push-to-talk through Keymasq, for `voxmasq setup`, `voxmasq push-to-talk`, and the
settings app.

Voxmasq sets up two Keymasq files and nothing else:

- The superkey `superkeys/voxmasq.toml`, named Voxmasq, in overload mode: pressing
  it runs `voxmasq start`, releasing it `voxmasq stop --wait`. An existing file is
  kept, with the name the user gave it.
- The profile named Voxmasq, `profiles/Voxmasq.toml`, active in every application,
  that binds one input to that superkey. Voxmasq writes it as Keymasq's own codec
  does, so Keymasq's GUI edits it like any other. It replaces the profile only
  while it holds exactly what Voxmasq writes; a profile changed in Keymasq is left
  alone.

A Keymasq profile maps a button of a device by the id the device's hardware file
gives it, so only inputs of devices set up in Keymasq can be bound. Pressing the
input goes through the Keymasq session's `capture_combo`, which listens on every
such device at once without stopping the user's profiles. Keymasq watches its
folders and loads both files by itself.
"""

import asyncio
import contextlib
import json
import os
import shlex
import shutil
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import tomlkit

from .config import atomic_write
from .locations import executable

PROFILE = "Voxmasq"
SUPERKEY = "Voxmasq"
# Below the user's own profiles at the default priority 0, so theirs win on the same input.
PRIORITY = -1
# Seconds a capture listens before it is asked again. The session waits at most
# 10 seconds for keymasqd, and a capture left behind keeps taking presses on
# grabbed devices until it times out, so it stays short.
CAPTURE_SECONDS = 5
REQUEST_SECONDS = 5
LINE_LIMIT = 16 * 1024 * 1024
# The evdev names that the kernel gives two names, as Keymasq canonicalises them.
ALIASES = {"btn_a": "btn_south", "btn_b": "btn_east", "btn_x": "btn_north", "btn_y": "btn_west"}
GAMEPAD_LABELS = {
    "btn_south": "A",
    "btn_east": "B",
    "btn_north": "X",
    "btn_west": "Y",
    "btn_tl": "LB",
    "btn_tr": "RB",
    "btn_tl2": "LT",
    "btn_tr2": "RT",
    "btn_select": "Select",
    "btn_start": "Start",
    "btn_mode": "Guide",
    "btn_thumbl": "LS",
    "btn_thumbr": "RS",
    "btn_dpad_up": "D-Up",
    "btn_dpad_down": "D-Down",
    "btn_dpad_left": "D-Left",
    "btn_dpad_right": "D-Right",
}
MOUSE_LABELS = {
    "btn_left": "Left Click",
    "btn_right": "Right Click",
    "btn_middle": "Middle Click",
    "btn_side": "Back",
    "btn_extra": "Forward",
}


class Error(Exception):
    """A Keymasq request or file change failed."""


class Unavailable(Error):
    """The Keymasq session does not answer."""


class NotConfigured(Error):
    """The pressed input belongs to no device, or no button, set up in Keymasq."""

    def __init__(self, message, event):
        super().__init__(message)
        self.event = event


class ProfileChanged(Error):
    """The Voxmasq profile holds more than Voxmasq writes, so it is not replaced."""


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "keymasq"


def superkey_path():
    return config_dir() / "superkeys/voxmasq.toml"


def profile_path():
    # Keymasq names a profile's file after it, keeping case.
    return config_dir() / f"profiles/{PROFILE}.toml"


def read(path):
    """A TOML file as a dict, or None when it is missing or invalid."""
    try:
        with open(path, "rb") as source:
            return tomllib.load(source)
    except (OSError, tomllib.TOMLDecodeError):
        return None


def install_superkey():
    path = superkey_path()
    # Without an installed voxmasq, such as under `nix run`, Keymasq looks it up on PATH.
    command = shlex.quote(str(executable() or "voxmasq"))
    definition = tomlkit.dumps(
        {
            "name": SUPERKEY,
            "mode": "overload",
            "actions": {
                "overload_down": [{"action": "exec", "cmd": f"{command} start"}],
                "overload_up": [{"action": "exec", "cmd": f"{command} stop --wait"}],
            },
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x") as target:
            target.write(definition)
    except FileExistsError:
        return path, False
    return path, True


def superkey_name():
    """The name profiles bind the Voxmasq superkey by: the `name` in its file, which
    the user may have changed in Keymasq, else Keymasq's fallback, the file stem."""
    data = read(superkey_path())
    if data is None:
        return SUPERKEY
    name = data.get("name")
    return name if isinstance(name, str) and name else superkey_path().stem


# Devices and labels


def evdev_label(name):
    """A label for an evdev name, as Keymasq's GUI makes them."""
    name = canonical(name)
    if name in GAMEPAD_LABELS:
        return GAMEPAD_LABELS[name]
    if name in MOUSE_LABELS:
        return MOUSE_LABELS[name]
    token = name.upper().removeprefix("KEY_").removeprefix("BTN_")
    for old, new in (
        ("LEFT", "Left "),
        ("RIGHT", "Right "),
        ("CTRL", "Ctrl"),
        ("ALT", "Alt"),
        ("META", "Meta"),
        ("SHIFT", "Shift"),
        ("PAGEUP", "Page Up"),
        ("PAGEDOWN", "Page Down"),
    ):
        token = token.replace(old, new)
    return token.replace("_", " ").strip().title()


@dataclass(frozen=True)
class Input:
    """One button of a device set up in Keymasq, as profiles name it."""

    hardware_id: str
    button: str
    label: str
    device: str

    @property
    def title(self):
        return f"{self.label} on {self.device}" if self.device else self.label


def devices():
    """The devices set up in Keymasq, by hardware id: `(name, buttons)`."""
    found = {}
    folder = config_dir() / "hardware"
    with contextlib.suppress(OSError):
        for path in sorted(folder.glob("*.toml")):
            data = read(path)
            hardware = (data or {}).get("hardware")
            if not isinstance(hardware, dict):
                continue
            identity = hardware.get("hardware_id") or (
                f"{hardware.get('vendor_id', '')}:{hardware.get('product_id', '')}"
            )
            layout = hardware.get("layout") if isinstance(hardware.get("layout"), dict) else {}
            buttons = [b for b in layout.get("buttons", []) if isinstance(b, dict) and b.get("id")]
            found[str(identity).lower()] = (str(hardware.get("name") or identity), buttons)
    return found


def describe(hardware_id, button):
    """The Input for a profile's mapping key on a device, labelled as Keymasq shows it."""
    name, buttons = devices().get(hardware_id.lower(), (hardware_id, []))
    for entry in buttons:
        if entry["id"] == button:
            label = entry.get("label") or evdev_label(entry.get("evdev", button))
            return Input(hardware_id, button, label, name)
    return Input(hardware_id, button, evdev_label(button), name)


def canonical(name):
    name = str(name or "").lower()
    return ALIASES.get(name, name)


def resolve(event):
    """The button a captured `{hardware_id, source, evdev}` press is, as Keymasq's
    daemon matches it: the hardware file's button with that evdev name, preferring
    the one on the same source interface. Raises NotConfigured without one."""
    hardware_id = str(event.get("hardware_id") or "").lower()
    evdev = canonical(event.get("evdev"))
    label = evdev_label(evdev)
    known = devices()
    if hardware_id not in known:
        raise NotConfigured(f"{label} is on a device that is not set up in Keymasq", event)
    name, buttons = known[hardware_id]
    matches = [
        entry
        for entry in buttons
        if canonical(entry.get("evdev", entry["id"])) == evdev
        # A wheel direction is not a button that can be held.
        and entry.get("type") != "wheel"
    ]
    if not matches:
        raise NotConfigured(f"{label} is not a button of {name} in Keymasq", event)
    source = event.get("source") or ""
    entry = next((e for e in matches if source and e.get("source") == source), matches[0])
    return Input(hardware_id, entry["id"], entry.get("label") or label, name)


# The profile


def document(target, created_at, superkey=None):
    """The Voxmasq profile binding `target`, as Keymasq's codec writes a profile."""
    return {
        "profile": {
            "name": PROFILE,
            "enabled": True,
            "is_permanent": True,
            "priority": PRIORITY,
            "notify_on_activation": False,
            "created_at": created_at,
        },
        "devices": {
            target.hardware_id: {
                "always_grab_all": False,
                "mapping": {
                    target.button: {
                        "action": "superkey",
                        "superkey_name": superkey or superkey_name(),
                    }
                },
            }
        },
    }


def find_profile():
    """The file of the profile named Voxmasq, wherever Keymasq or the user put it."""
    canonical = profile_path()
    if canonical.exists():
        return canonical
    with contextlib.suppress(OSError):
        for path in sorted(canonical.parent.glob("*.toml")):
            profile = (read(path) or {}).get("profile")
            if isinstance(profile, dict) and profile.get("name") == PROFILE:
                return path
    return canonical


def bound(data):
    """The single (hardware_id, button) that a profile as Voxmasq writes it binds."""
    devices_table = data.get("devices")
    if not isinstance(devices_table, dict) or len(devices_table) != 1:
        return None
    ((hardware_id, layer),) = devices_table.items()
    mapping = layer.get("mapping") if isinstance(layer, dict) else None
    if not isinstance(mapping, dict) or len(mapping) != 1:
        return None
    return hardware_id, next(iter(mapping))


def owned(data):
    """Whether a profile holds exactly what Voxmasq writes for the input it binds,
    so replacing it loses nothing the user set in Keymasq."""
    if not isinstance(data, dict) or not isinstance(data.get("profile"), dict):
        return False
    target = bound(data)
    if target is None:
        return False
    created_at = data["profile"].get("created_at")
    return data == document(Input(*target, "", ""), created_at, superkey_name())


def set_push_to_talk(target):
    """Bind `target` to the Voxmasq superkey in the Voxmasq profile, creating both
    as needed, and return the profile's path. Raises ProfileChanged when the profile
    holds anything else, such as changes made in Keymasq."""
    install_superkey()
    path = find_profile()
    current = read(path) if path.exists() else None
    if path.exists() and not owned(current):
        raise ProfileChanged(
            f"{path} was changed in Keymasq, so Voxmasq leaves it alone; change the "
            "push-to-talk key there"
        )
    created_at = (current or {}).get("profile", {}).get("created_at") or datetime.now().replace(
        microsecond=0
    ).isoformat()
    # The superkey file is written first: a profile loaded before its superkey would
    # turn the binding into one that blocks the button.
    atomic_write(path, tomlkit.dumps(document(target, created_at)), mode=0o644)
    return path


@dataclass(frozen=True)
class Binding:
    """An input bound to the Voxmasq superkey in some Keymasq profile."""

    profile: str
    path: str
    input: Input
    enabled: bool
    permanent: bool
    # The Voxmasq profile as Voxmasq wrote it, which it may replace.
    ours: bool


def bindings():
    """Every input bound to the Voxmasq superkey, the Voxmasq profile's first."""
    name = superkey_name()
    found = []
    folder = config_dir() / "profiles"
    with contextlib.suppress(OSError):
        for path in sorted(folder.glob("*.toml")):
            data = read(path)
            if not isinstance(data, dict):
                continue
            profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
            title = profile.get("name") or path.stem
            layers = data.get("devices") if isinstance(data.get("devices"), dict) else {}
            for hardware_id, layer in layers.items():
                mapping = (layer or {}).get("mapping") if isinstance(layer, dict) else None
                for button, action in (mapping or {}).items():
                    if (
                        isinstance(action, dict)
                        and action.get("action") == "superkey"
                        and action.get("superkey_name") == name
                    ):
                        found.append(
                            Binding(
                                title,
                                str(path),
                                describe(hardware_id, button),
                                profile.get("enabled", True) is not False,
                                bool(profile.get("is_permanent", False))
                                and not profile.get("window_rules"),
                                title == PROFILE and owned(data),
                            )
                        )
    found.sort(key=lambda b: (b.profile != PROFILE, not b.enabled, not b.permanent))
    return found


def profile_names():
    """The names of the profiles in Keymasq's folder."""
    names = []
    with contextlib.suppress(OSError):
        for path in sorted((config_dir() / "profiles").glob("*.toml")):
            profile = (read(path) or {}).get("profile")
            name = profile.get("name") if isinstance(profile, dict) else None
            names.append(name if isinstance(name, str) and name else path.stem)
    return names


# The session socket


async def request(socket, payload, timeout=REQUEST_SECONDS):
    """Send one request to the Keymasq session and return its response, skipping the
    broadcast events that share the connection."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(socket), limit=LINE_LIMIT), REQUEST_SECONDS
        )
    except (OSError, TimeoutError) as error:
        raise Unavailable(f"The Keymasq session does not answer at {socket}: {error}") from None
    try:
        writer.write((json.dumps(payload) + "\n").encode())
        async with asyncio.timeout(timeout):
            await writer.drain()
            while True:
                line = await reader.readline()
                if not line:
                    raise Unavailable("The Keymasq session closed the connection")
                response = json.loads(line)
                if isinstance(response, dict) and "event" not in response:
                    return response
    except TimeoutError:
        raise Unavailable("The Keymasq session did not answer in time") from None
    except (OSError, ValueError) as error:
        raise Unavailable(f"The Keymasq session failed: {error}") from None
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


def failure(response):
    """A response's error message, or None when it succeeded."""
    if response.get("status") == "ok":
        return None
    return str(response.get("message") or response.get("error") or "Keymasq refused the request")


async def capture(socket, profile=None):
    """Wait for one input pressed and released on a device set up in Keymasq and
    return the Input it is. Keymasq asks for a profile to listen with; any of the
    user's does, and it is not changed. Runs until cancelled, asking Keymasq again
    each CAPTURE_SECONDS. Raises NotConfigured for an input no profile can bind,
    and Error when Keymasq cannot listen."""
    loop = asyncio.get_running_loop()
    while True:
        name = profile or next(iter(await asyncio.to_thread(profile_names)), None)
        if name is None:
            raise Error("Keymasq has no profile yet; set up your devices in Keymasq first")
        started = loop.time()
        response = await request(
            socket,
            {"command": "capture_combo", "profile_name": name, "timeout_s": CAPTURE_SECONDS},
            timeout=CAPTURE_SECONDS + REQUEST_SECONDS + 5,
        )
        message = failure(response)
        if message is not None:
            # A capture that ran out says so only in its message; ask again.
            if loop.time() - started >= CAPTURE_SECONDS - 0.5:
                continue
            raise Error(message)
        events = [e for e in response.get("events", []) if isinstance(e, dict)]
        if not events:
            continue
        if len(events) > 1:
            labels = " + ".join(evdev_label(str(e.get("evdev", ""))) for e in events)
            raise NotConfigured(f"{labels} is a combination; press one key", events[0])
        if str(events[0].get("evdev", "")).startswith("wheel_"):
            raise NotConfigured("A scroll wheel cannot be held; press a key or button", events[0])
        return await asyncio.to_thread(resolve, events[0])


async def open_gui():
    """Start Keymasq's own app, which opens on its profiles."""
    program = shutil.which("keymasq")
    if program is None:
        raise Error("Keymasq's app is not on PATH")
    await asyncio.create_subprocess_exec(
        program,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
