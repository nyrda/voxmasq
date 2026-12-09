"""The systemd user unit for the daemon, written for the running installation.

Distribution packages install packaging/systemd/voxmasq.service with their own
path. `voxmasq service install` writes the same unit into the user's unit
directory for the `voxmasq` that runs it, for installs without one, such as a
wheel in a virtual environment or an AppImage.
"""

import asyncio
import os
import re
import shutil
from pathlib import Path

from .config import atomic_write
from .locations import executable
from .process import host_environment, terminate

NAME = "voxmasq.service"
MARKER = "# Written by `voxmasq service install`; it runs this installation's voxmasq."
# packaging/systemd/voxmasq.service with @executable@ filled in; a test keeps them equal.
TEMPLATE = """[Unit]
Description=Voxmasq dictation
After=pipewire.service

[Service]
Type=simple
ExecStart=@executable@ daemon
Restart=on-failure
RestartSec=3
TimeoutStopSec=10

[Install]
WantedBy=default.target
"""


def unit_path():
    directory = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return directory / "systemd/user" / NAME


def quote(path):
    """`path` as ExecStart's executable: systemd expands % specifiers in it and
    splits on spaces unless it is quoted. It does not expand $ in the executable."""
    text = str(path).replace("%", "%%")
    if re.fullmatch(r"[\w/.+@:%$-]+", text):
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def unit(program):
    return f"{MARKER}\n{TEMPLATE.replace('@executable@', quote(program))}"


def managed(path):
    """Whether `path` is a unit this command wrote, not a link or a user's own copy."""
    try:
        return not path.is_symlink() and path.read_text().startswith(MARKER + "\n")
    except OSError:
        return False


async def systemctl(*arguments):
    """Run `systemctl --user`, returning its exit code and output."""
    if not shutil.which("systemctl"):
        return None, "systemctl is not installed"
    process = await asyncio.create_subprocess_exec(
        "systemctl",
        "--user",
        *arguments,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=host_environment(),
    )
    try:
        output, _ = await process.communicate()
    finally:
        await terminate(process)
    return process.returncode, output.decode(errors="replace").strip()


async def loaded_from():
    """The unit file systemd uses for the service, or "" when it has none."""
    code, output = await systemctl("show", "--property=FragmentPath", "--value", NAME)
    if code != 0:
        raise RuntimeError(f"Cannot query the systemd user manager: {output}")
    return output


async def run(*arguments):
    code, output = await systemctl(*arguments)
    if code != 0:
        raise RuntimeError(f"systemctl --user {' '.join(arguments)} failed: {output}")


async def install(force=False, say=print):
    """Write the unit for this installation, then enable and (re)start it. `say`
    gets a line for each step, for the CLI to print."""
    program = executable()
    if program is None:
        raise RuntimeError(
            "Cannot tell which voxmasq to run: none is on PATH. Install Voxmasq, "
            "or set VOXMASQ_EXECUTABLE to its path"
        )
    path = unit_path()
    if (path.exists() or path.is_symlink()) and not managed(path) and not force:
        raise RuntimeError(
            f"{path} was not written by `voxmasq service install`, such as a unit from "
            "Home Manager or a copied package unit; remove it or pass --force to replace it"
        )
    # A unit from a package or the NixOS module would be shadowed by this one.
    fragment = await loaded_from()
    if fragment and fragment != str(path) and not force:
        raise RuntimeError(
            f"systemd already runs {NAME} from {fragment}; enable that one with "
            f"`systemctl --user enable --now {NAME}`, or pass --force to override it"
        )
    # In a thread: the settings app runs this on its main loop.
    await asyncio.to_thread(atomic_write, path, unit(program), mode=0o644)
    say(f"Wrote {path}, which runs {program}")
    await run("daemon-reload")
    await run("enable", NAME)
    # A running service picks up a changed executable only on restart.
    await run("restart", NAME)
    say(f"Enabled and started {NAME}")


async def start(restart=False, say=print):
    """Make the service run, as setup and the settings app do: start the unit
    systemd has, enabling it if it is disabled, or install this installation's
    unit when there is none. `restart` restarts a running service."""
    fragment = await loaded_from()
    if not fragment:
        await install(say=say)
        return
    # A unit from a package or the NixOS module, or one written before.
    if (await systemctl("is-enabled", NAME))[1] == "disabled":
        await run("enable", NAME)
    await run("restart" if restart else "start", NAME)
    say(f"{'Restarted' if restart else 'Started'} {NAME} from {fragment}")


async def uninstall():
    """Stop, disable, and remove the unit this command wrote."""
    path = unit_path()
    if not path.exists() and not path.is_symlink():
        print(f"No user unit at {path}")
        return
    if not managed(path):
        raise RuntimeError(
            f"{path} was not written by `voxmasq service install`; remove it where it came from"
        )
    await run("disable", "--now", NAME)
    path.unlink()
    await run("daemon-reload")
    print(f"Stopped, disabled, and removed {path}")


async def status():
    """The unit's file, the command it runs, and its systemd state, and whether
    systemd could be asked."""
    path = unit_path()
    command = None
    try:
        for line in path.read_text().splitlines():
            if line.startswith("ExecStart="):
                command = line.removeprefix("ExecStart=")
    except OSError:
        pass
    program = executable()
    report = {
        "unit": str(path),
        "loaded_from": None,
        "installed": path.exists(),
        "managed": managed(path),
        "command": command,
        "executable": str(program) if program else None,
        "current": bool(program) and command == f"{quote(program)} daemon",
    }
    try:
        report["loaded_from"] = await loaded_from() or None
    except RuntimeError as error:
        report["error"] = str(error)
        return report, False
    # Their exit codes only say disabled or inactive; the output names the state.
    for key, check in (("enabled", "is-enabled"), ("active", "is-active")):
        report[key] = (await systemctl(check, NAME))[1]
    return report, True
