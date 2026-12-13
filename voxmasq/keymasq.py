"""Push-to-talk through Keymasq, for `voxmasq setup`, `voxmasq push-to-talk`, and the
settings app.

Voxmasq sets up these Keymasq files and nothing else:

- The superkey `superkeys/voxmasq.toml`, named Voxmasq, in overload mode: pressing
  it runs `voxmasq start`, releasing it `voxmasq stop --wait`. An existing file is
  kept, with the name the user gave it.
- An instruction's own key, `superkeys/voxmasq_NAME.toml`, named Voxmasq NAME,
  which runs `voxmasq start --with NAME` instead. Voxmasq replaces or removes it only
  while it holds exactly what Voxmasq writes.
- The profile named Voxmasq, `profiles/Voxmasq.toml`, active in every application,
  that binds inputs to those superkeys. Voxmasq writes it as Keymasq's own codec
  does, so Keymasq's GUI edits it like any other. It replaces the profile only
  while it holds exactly what Voxmasq writes; a profile changed in Keymasq is left
  alone.

A Keymasq profile maps a button of a device by the id the device's hardware file
gives it, so only inputs of devices set up in Keymasq can be bound. Pressing the
input goes through the Keymasq session's `capture_combo`, which listens on every
such device at once without stopping the user's profiles. Keymasq watches its
folders and loads both files by itself.

A superkey names the voxmasq it runs. Moving to another installation, as the
AppImage's installer does, points every superkey that holds exactly what Voxmasq
wrote at the new one, keeping its file and name (`refresh_superkeys`).
"""

import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import tomlkit

from .config import atomic_write
from .locations import executable
from .process import host_environment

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


def definition(program=None):
    """The push-to-talk superkey as Voxmasq writes it, running `program`, by default
    this installation's voxmasq."""
    command = shlex.quote(program or _command())
    return {
        "name": SUPERKEY,
        "mode": "overload",
        "actions": {
            "overload_down": [{"action": "exec", "cmd": f"{command} start"}],
            "overload_up": [{"action": "exec", "cmd": f"{command} stop --wait"}],
        },
    }


def install_superkey():
    path = superkey_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x") as target:
            target.write(tomlkit.dumps(definition()))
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


# Instruction keys: superkeys that dictate with an instruction applied


class SuperkeyChanged(Error):
    """An instruction's superkey file holds what Voxmasq did not write."""


# The instruction superkeys' names, which profiles bind them by.
INSTRUCTION_NAME = re.compile(rf"{SUPERKEY} ([A-Za-z0-9_-]{{1,32}})")


def instruction_superkey_name(name):
    return f"{SUPERKEY} {name}"


def instruction_superkey_path(name):
    # Keymasq names a superkey's file after it: lowercase, other characters as _.
    return config_dir() / f"superkeys/{SUPERKEY.lower()}_{name.lower()}.toml"


def _command():
    """This installation's voxmasq, as superkeys run it. Without an installed one,
    such as under `nix run`, Keymasq looks `voxmasq` up on PATH."""
    return str(executable() or "voxmasq")


def choice_arguments(name, slots):
    """`voxmasq start` arguments that choose an instruction with its slot values."""
    if not slots:
        return ["--with", name]
    return [part for slot, value in slots.items() for part in ("--with", f"{name}:{slot}={value}")]


def instruction_superkey(name, slots=None, correction=False, superkey=None, program=None):
    """The superkey that runs `voxmasq start --with NAME` on press and
    `voxmasq stop --wait` on release, as Keymasq writes a superkey. `correction`
    turns the correction pass on for the dictation, which a prompt needs,
    `superkey` keeps the name of one a profile of the user's binds, and `program`
    is the voxmasq it runs, by default this installation's."""
    program = program or _command()
    start = [program, "start", *(["--correction"] if correction else [])]
    return {
        "name": superkey or instruction_superkey_name(name),
        "mode": "overload",
        "actions": {
            "overload_down": [
                {
                    "action": "exec",
                    "cmd": shlex.join([*start, *choice_arguments(name, slots or {})]),
                }
            ],
            "overload_up": [{"action": "exec", "cmd": shlex.join([program, "stop", "--wait"])}],
        },
    }


def _launcher(program):
    """Whether a command runs voxmasq: any installation of it, an AppImage of it run
    without installing, or this one by the name it was installed under."""
    name = Path(program).name
    return (
        name == "voxmasq"
        or (name.lower().startswith("voxmasq") and name.endswith(".AppImage"))
        or program == _command()
    )


@dataclass(frozen=True)
class Parsed:
    instruction: str
    slots: dict
    correction: bool


def parse_instruction_superkey(data):
    """The instruction, slot values, and correction override an overload superkey
    dictates with, or None when it does something else."""
    if not isinstance(data, dict) or data.get("mode") != "overload":
        return None
    actions = data.get("actions")
    if not isinstance(actions, dict) or set(actions) != {"overload_down", "overload_up"}:
        return None
    commands = []
    for key in ("overload_down", "overload_up"):
        steps = actions[key]
        if (
            not isinstance(steps, list)
            or len(steps) != 1
            or not isinstance(steps[0], dict)
            or set(steps[0]) != {"action", "cmd"}
            or steps[0]["action"] != "exec"
            or not isinstance(steps[0]["cmd"], str)
        ):
            return None
        try:
            commands.append(shlex.split(steps[0]["cmd"]))
        except ValueError:
            return None
    down, up = commands
    if len(down) < 4 or down[1] != "start" or up[1:] not in (["stop"], ["stop", "--wait"]):
        return None
    if not _launcher(down[0]) or not _launcher(up[0]):
        return None
    correction = down[2] == "--correction"
    arguments = down[3:] if correction else down[2:]
    flags, choices = arguments[::2], arguments[1::2]
    if not choices or len(flags) != len(choices) or set(flags) != {"--with"}:
        return None
    name, slots = None, {}
    for choice in choices:
        chosen, _, slot = choice.partition(":")
        if name not in (None, chosen):
            return None
        name = chosen
        if slot:
            key, sep, value = slot.partition("=")
            if not sep:
                return None
            slots[key] = value
    return Parsed(name, slots, correction)


@dataclass(frozen=True)
class InstructionKey:
    """A superkey in Keymasq that dictates with an instruction applied."""

    instruction: str
    slots: dict
    path: str
    superkey: str
    # As Voxmasq wrote it, so it may replace or remove it.
    ours: bool
    bindings: tuple


def _ours(data, name):
    """Whether a superkey is one Voxmasq writes for instruction `name`, from any
    installation of voxmasq, also under the name it kept when the instruction was
    renamed while a profile of the user's bound it."""
    parsed = parse_instruction_superkey(data)
    if parsed is None or parsed.instruction != name:
        return False
    release = shlex.split(data["actions"]["overload_up"][0]["cmd"])
    return (
        release[1:] == ["stop", "--wait"]
        and isinstance(data.get("name"), str)
        and INSTRUCTION_NAME.fullmatch(data["name"]) is not None
        and data
        == {
            **instruction_superkey(name, parsed.slots, parsed.correction),
            "name": data["name"],
            "actions": data["actions"],
        }
    )


def instruction_keys():
    """Every superkey that dictates with an instruction, by instruction: the one
    Voxmasq wrote first, then the user's own."""
    found = {}
    folder = config_dir() / "superkeys"
    with contextlib.suppress(OSError):
        for path in sorted(folder.glob("*.toml")):
            data = read(path)
            parsed = parse_instruction_superkey(data)
            if parsed is None:
                continue
            superkey = data.get("name") if isinstance(data.get("name"), str) else path.stem
            key = InstructionKey(
                parsed.instruction,
                parsed.slots,
                str(path),
                superkey,
                _ours(data, parsed.instruction),
                tuple(bindings(superkey)),
            )
            found.setdefault(parsed.instruction, []).append(key)
    for keys in found.values():
        keys.sort(key=lambda k: not k.ours)
    return found


def _instruction_key_file(name):
    """The path of the superkey Voxmasq wrote for instruction `name` and what it
    holds, or its usual path and None. Raises SuperkeyChanged when a file at that
    path is not Voxmasq's."""
    path = instruction_superkey_path(name)
    if path.exists():
        data = read(path)
        if not _ours(data, name):
            raise SuperkeyChanged(
                f"{path} was changed in Keymasq or written by someone else, so Voxmasq "
                "leaves it alone; change it in Keymasq"
            )
        return path, data
    # One that kept its name through a rename.
    with contextlib.suppress(OSError):
        for other in sorted(path.parent.glob("*.toml")):
            data = read(other)
            if _ours(data, name):
                return other, data
    return path, None


def set_instruction_key(name, slots=None, target=None, correction=False):
    """Write the superkey that dictates with instruction `name` and its slot values,
    replacing one Voxmasq wrote, and bind `target` to it in the Voxmasq profile when
    given. Return the superkey's path."""
    path, current = _instruction_key_file(name)
    wanted = instruction_superkey(name, slots, correction, current and current["name"])
    if target is not None:
        # Checked before anything is written.
        _profile()
    if current != wanted:
        atomic_write(path, tomlkit.dumps(wanted), mode=0o644)
    if target is not None:
        # The superkey file is written first: a profile loaded before its superkey would
        # turn the binding into one that blocks the button.
        _bind(target, wanted["name"])
    return path


def _refers(value, superkey):
    """Whether a profile's table runs `superkey` anywhere, in a mapping or a combo."""
    if isinstance(value, dict):
        if value.get("superkey_name") == superkey:
            return True
        value = list(value.values())
    return isinstance(value, list) and any(_refers(item, superkey) for item in value)


def _users(superkey):
    """Profiles other than the Voxmasq profile Voxmasq wrote that run `superkey`."""
    found = []
    with contextlib.suppress(OSError):
        for path in sorted((config_dir() / "profiles").glob("*.toml")):
            data = read(path)
            profile = (data or {}).get("profile")
            title = (profile.get("name") if isinstance(profile, dict) else None) or path.stem
            if _refers(data, superkey) and not (title == PROFILE and owned(data)):
                found.append(title)
    return found


def check_removable(name):
    """Raise ProfileChanged when the superkey Voxmasq wrote for instruction `name`
    cannot be removed, since a profile of the user's runs it."""
    _, current = _instruction_key_file(name)
    if current is not None and (users := _users(current["name"])):
        raise ProfileChanged(
            f"The {current['name']} superkey is used in {', '.join(users)}; remove it there first"
        )
    return current


def remove_instruction_key(name):
    """Remove the superkey Voxmasq wrote for instruction `name` and its binding in the
    Voxmasq profile. Returns whether there was one. Refuses one that a profile of the
    user's runs, since Keymasq would block that button."""
    current = check_removable(name)
    if current is None:
        return False
    path, _ = _instruction_key_file(name)
    _unbind(current["name"])
    path.unlink(missing_ok=True)
    return True


def rename_instruction_key(old, new):
    """Follow an instruction renamed from `old` to `new` with the superkey Voxmasq
    wrote for it. A superkey that a profile of the user's runs keeps its name and
    file, and only runs the new name."""
    path, current = _instruction_key_file(old)
    if current is None:
        return None
    parsed = parse_instruction_superkey(current)
    superkey = current["name"]
    if _users(superkey):
        kept = instruction_superkey(new, parsed.slots, parsed.correction, superkey)
        atomic_write(path, tomlkit.dumps(kept), mode=0o644)
        return path
    wanted = instruction_superkey(new, parsed.slots, parsed.correction)
    target = instruction_superkey_path(new)
    # Names that differ only in case share a file.
    if target != path and target.exists():
        raise SuperkeyChanged(f"{target} exists already")
    atomic_write(target, tomlkit.dumps(wanted), mode=0o644)
    _rebind(superkey, wanted["name"])
    if target != path:
        path.unlink(missing_ok=True)
    return target


# Moving between installations, such as to the AppImage


def written_program(data):
    """The voxmasq that a superkey runs when it holds exactly what Voxmasq writes,
    the push-to-talk one or an instruction's, for any installation of voxmasq. None
    for a superkey the user changed or wrote."""
    if not isinstance(data, dict):
        return None
    try:
        down = data["actions"]["overload_down"][0]["cmd"]
        (program, *_) = shlex.split(down)
    except (LookupError, TypeError, ValueError):
        return None
    if not _launcher(program):
        return None
    if data == definition(program):
        return program
    parsed = parse_instruction_superkey(data)
    name = data.get("name")
    if (
        parsed is not None
        and isinstance(name, str)
        and INSTRUCTION_NAME.fullmatch(name)
        and data
        == instruction_superkey(parsed.instruction, parsed.slots, parsed.correction, name, program)
    ):
        return program
    return None


def _written_superkeys():
    """The superkey files Voxmasq wrote, with what each holds and the voxmasq it runs."""
    found = []
    with contextlib.suppress(OSError):
        for path in sorted((config_dir() / "superkeys").glob("*.toml")):
            # Voxmasq writes files; a link leads to something the user set up.
            if path.is_symlink():
                continue
            data = read(path)
            program = written_program(data)
            if program is not None:
                found.append((path, data, program))
    return found


def superkey_state():
    """The push-to-talk superkey: "missing", "custom" when the user changed or wrote
    it, "current" when it runs this installation's voxmasq, or "other" for one
    Voxmasq wrote for another installation."""
    path = superkey_path()
    if not path.exists() and not path.is_symlink():
        return "missing"
    program = None if path.is_symlink() else written_program(read(path))
    if program is None or read(path) != definition(program):
        return "custom"
    return "current" if program == _command() else "other"


def refresh_superkeys():
    """Point every superkey Voxmasq wrote for another installation of voxmasq at
    this one, the push-to-talk superkey and the instructions' own keys, as when
    moving to the AppImage. Each keeps its file and name, so profiles still bind
    it. A superkey the user changed is left alone. Returns `(path, state)` for each
    superkey, state "updated", "current", or "kept"."""
    command = _command()
    results = []
    written = {path: (data, program) for path, data, program in _written_superkeys()}
    with contextlib.suppress(OSError):
        for path in sorted((config_dir() / "superkeys").glob("*.toml")):
            if path not in written:
                if path == superkey_path() or parse_instruction_superkey(read(path)):
                    results.append((path, "kept"))
                continue
            data, program = written[path]
            if program == command:
                results.append((path, "current"))
                continue
            if data == definition(program):
                wanted = definition(command)
            else:
                parsed = parse_instruction_superkey(data)
                wanted = instruction_superkey(
                    parsed.instruction, parsed.slots, parsed.correction, data["name"], command
                )
            atomic_write(path, tomlkit.dumps(wanted), mode=0o644)
            results.append((path, "updated"))
    return results


def remove_all():
    """Remove what Voxmasq wrote in Keymasq, for an uninstall that removes
    everything: the Voxmasq profile while it holds only what Voxmasq writes, then
    each superkey Voxmasq wrote that no profile left runs, since Keymasq would block
    that button. Returns `(removed, kept)` lists of paths."""
    removed, kept = [], []
    profile = find_profile()
    if profile.exists():
        if owned(read(profile)):
            profile.unlink()
            removed.append(profile)
        else:
            kept.append(profile)
    for path, data, _ in _written_superkeys():
        if _users(data["name"]):
            kept.append(path)
        else:
            path.unlink(missing_ok=True)
            removed.append(path)
    return removed, kept


# The profile


def document(mappings, created_at):
    """The Voxmasq profile binding each `(hardware_id, button)` in `mappings` to the
    superkey named there, as Keymasq's codec writes a profile."""
    devices_table = {}
    for (hardware_id, button), superkey in mappings.items():
        layer = devices_table.setdefault(hardware_id, {"always_grab_all": False, "mapping": {}})
        layer["mapping"][button] = {"action": "superkey", "superkey_name": superkey}
    return {
        "profile": {
            "name": PROFILE,
            "enabled": True,
            "is_permanent": True,
            "priority": PRIORITY,
            "notify_on_activation": False,
            "created_at": created_at,
        },
        "devices": devices_table,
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


def mappings(data):
    """The superkey each `(hardware_id, button)` of a profile runs, or None when the
    profile maps anything else."""
    devices_table = data.get("devices") if isinstance(data, dict) else None
    if not isinstance(devices_table, dict) or not devices_table:
        return None
    found = {}
    for hardware_id, layer in devices_table.items():
        mapping = layer.get("mapping") if isinstance(layer, dict) else None
        if not isinstance(mapping, dict) or not mapping:
            return None
        for button, action in mapping.items():
            if not isinstance(action, dict) or not isinstance(action.get("superkey_name"), str):
                return None
            found[(hardware_id, button)] = action["superkey_name"]
    return found


def _voxmasq_superkey(name):
    return name == superkey_name() or INSTRUCTION_NAME.fullmatch(name) is not None


def owned(data):
    """Whether a profile holds exactly what Voxmasq writes, only bindings to its own
    superkeys, so replacing it loses nothing the user set in Keymasq."""
    if not isinstance(data, dict) or not isinstance(data.get("profile"), dict):
        return False
    found = mappings(data)
    if not found or not all(_voxmasq_superkey(name) for name in found.values()):
        return False
    # Voxmasq binds each superkey to one input; a second one was added in Keymasq.
    if len(set(found.values())) != len(found):
        return False
    return data == document(found, data["profile"].get("created_at"))


def _profile():
    """The Voxmasq profile's path and its bindings; raises ProfileChanged when it
    holds anything else, such as changes made in Keymasq."""
    path = find_profile()
    if not path.exists():
        return path, None, {}
    current = read(path)
    if not owned(current):
        raise ProfileChanged(
            f"{path} was changed in Keymasq, so Voxmasq leaves it alone; change the key there"
        )
    return path, current, mappings(current)


def _write_profile(path, current, found):
    if not found:
        path.unlink(missing_ok=True)
        return
    created_at = (current or {}).get("profile", {}).get("created_at") or datetime.now().replace(
        microsecond=0
    ).isoformat()
    atomic_write(path, tomlkit.dumps(document(found, created_at)), mode=0o644)


def _bind(target, superkey):
    """Bind `target` to `superkey` in the Voxmasq profile, in place of what the input
    ran and of the superkey's other input."""
    path, current, found = _profile()
    found = {
        key: name
        for key, name in found.items()
        if name != superkey and key != (target.hardware_id, target.button)
    }
    found[(target.hardware_id, target.button)] = superkey
    _write_profile(path, current, found)
    return path


def _unbind(superkey):
    path = find_profile()
    if not path.exists():
        return
    current = read(path)
    found = mappings(current) or {}
    if superkey not in found.values():
        return
    if not owned(current):
        raise ProfileChanged(f"{path} was changed in Keymasq; remove {superkey} there")
    _write_profile(path, current, {k: n for k, n in found.items() if n != superkey})


def _rebind(old, new):
    path = find_profile()
    if not path.exists():
        return
    current = read(path)
    found = mappings(current) or {}
    if old in found.values() and owned(current):
        _write_profile(path, current, {k: new if n == old else n for k, n in found.items()})


def set_push_to_talk(target):
    """Bind `target` to the Voxmasq superkey in the Voxmasq profile, creating both
    as needed, and return the profile's path. Raises ProfileChanged when the profile
    holds anything else, such as changes made in Keymasq."""
    _profile()
    install_superkey()
    # The superkey file is written first: a profile loaded before its superkey would
    # turn the binding into one that blocks the button.
    return _bind(target, superkey_name())


@dataclass(frozen=True)
class Binding:
    """An input bound to a Voxmasq superkey in some Keymasq profile."""

    profile: str
    path: str
    input: Input
    enabled: bool
    permanent: bool
    # The Voxmasq profile as Voxmasq wrote it, which it may replace.
    ours: bool


def bindings(superkey=None):
    """Every input bound to `superkey`, by default the push-to-talk one, the Voxmasq
    profile's first."""
    name = superkey or superkey_name()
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
        # The session creates Default on first run. It may already know it
        # before a profile file is visible here.
        name = profile or next(iter(await asyncio.to_thread(profile_names)), "Default")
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
        env=host_environment(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
