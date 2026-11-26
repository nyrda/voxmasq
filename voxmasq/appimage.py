"""The AppImage's installer and updater, as the settings app runs them.

Inside the AppImage, the launcher (packaging/appimage/runtime) sets
`VOXMASQ_LAUNCHER` to the command that runs it: the AppImage file itself when it
runs loose, the installed `voxmasq` wrapper once installed. The launcher takes
`--appimage-status`, `--install`, `--check-update`, and `--self-update`, prints
`==> ` before each step of a long command, `error: ` before a failure, and
`key=value` lines for status, as packaging/appimage/README.md describes. Other
installations, from Nix, a distribution package, or a wheel, have no launcher,
and `detect` returns None for them.

Nothing here touches GTK or blocks: `run` reads the launcher's output on the
running asyncio loop, and `release_notes` is meant for a thread.
"""

import asyncio
import contextlib
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .firstrun import state_dir
from .process import host_environment

# The install layout the launcher implements, which this module speaks.
INTEGRATION_VERSION = "1"
ASSETS = Path("share/voxmasq/appimage")
CHECK_SECONDS = 24 * 60 * 60
RELEASES = "https://api.github.com/repos/nyrda/voxmasq/releases/tags/v{version}"
RELEASES_PAGE = "https://github.com/nyrda/voxmasq/releases"
VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,63}")
STEP = "==> "
ERROR = "error: "
# Bytes of release notes read at most.
NOTES_LIMIT = 256 * 1024


@dataclass(frozen=True)
class Launcher:
    path: str
    appdir: str

    def command(self, *arguments):
        return [self.path, *arguments]

    def environment(self):
        """The user's environment, without what the running AppImage set for itself.
        The launcher sets VOXMASQ_EXECUTABLE for the command it installs."""
        env = host_environment()
        env.pop("VOXMASQ_EXECUTABLE", None)
        return env


def detect(env=None):
    """The launcher of the AppImage this process runs from, or None outside one."""
    env = os.environ if env is None else env
    path, appdir = env.get("VOXMASQ_LAUNCHER", ""), env.get("VOXMASQ_APPDIR", "")
    if not path.startswith("/") or not appdir.startswith("/"):
        return None
    marker = Path(appdir) / ASSETS / "integration-version"
    try:
        if marker.read_text().strip() != INTEGRATION_VERSION:
            return None
    except OSError:
        return None
    return Launcher(path, appdir)


def fields(text):
    """The `key=value` lines of the launcher's output."""
    found = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and re.fullmatch(r"[a-z_]+", key):
            found[key] = value.strip()
    return found


@dataclass(frozen=True)
class Status:
    """What `--appimage-status` reports."""

    # "appimage" for a loose AppImage, "installed" for the installed runtime
    launch: str
    version: str
    installed: bool
    installed_version: str
    signing_key: bool
    missing_install_tools: tuple
    missing_update_tools: tuple
    architecture: str
    wrapper: str
    # "managed" once the installer wrote it, else "missing" or "foreign"
    wrapper_state: str
    on_path: bool
    # The active runtime was switched to, but its wrapper, menu entry, superkeys,
    # or service were not written, as when an update was cut off; --self-update
    # finishes it.
    pending: bool

    @property
    def loose(self):
        return self.launch == "appimage"

    @property
    def updates(self):
        """Whether this installation updates itself: the installed runtime of an
        AppImage built with the release signing key."""
        return self.installed and self.launch == "installed" and self.signing_key


def parse_status(text):
    found = fields(text)
    if "installed" not in found or "launch" not in found:
        return None
    return Status(
        launch=found["launch"],
        version=found.get("version", ""),
        installed=found["installed"] == "yes",
        installed_version=found.get("installed_version", ""),
        signing_key=found.get("update_signing_key") == "yes",
        missing_install_tools=tuple(found.get("missing_install_tools", "").split()),
        missing_update_tools=tuple(found.get("missing_update_tools", "").split()),
        architecture=found.get("architecture", ""),
        wrapper=found.get("wrapper", ""),
        wrapper_state=found.get("wrapper_state", ""),
        on_path=found.get("bin_dir_on_path") == "yes",
        pending=found.get("integration_pending") == "yes",
    )


def need(status):
    """What a loose AppImage asks before the settings app opens: "install" when
    Voxmasq is not installed, or its `voxmasq` command is not the installer's,
    "open" when this version is, "other" when another version is. None for the
    installed AppImage, which needs nothing."""
    if status is None or not status.loose:
        return None
    if not status.installed or status.wrapper_state != "managed":
        return "install"
    return "open" if status.installed_version == status.version else "other"


@dataclass(frozen=True)
class Update:
    """What `--check-update` reports."""

    installed_version: str
    available_version: str
    available: bool
    release_url: str


def parse_update(text):
    found = fields(text)
    installed, available = found.get("installed_version", ""), found.get("available_version", "")
    if not VERSION.fullmatch(installed) or not VERSION.fullmatch(available):
        return None
    url = found.get("release_url", "")
    if not url.startswith(RELEASES_PAGE + "/"):
        url = RELEASES_PAGE
    return Update(installed, available, found.get("update_available") == "yes", url)


def step(line):
    """The step a `==> ` line names, or None."""
    return line.removeprefix(STEP).strip() if line.startswith(STEP) else None


def failure(code, lines):
    """The launcher's last `error: ` line, as a sentence, or its exit code."""
    for line in reversed(lines):
        if line.startswith(ERROR) and (message := line.removeprefix(ERROR).strip()):
            return message[0].upper() + message[1:]
    return f"The command failed with exit code {code}"


async def run(launcher, *arguments, on_line=None):
    """Run the launcher with `arguments` and return its exit code and output lines,
    stdout and stderr together. `on_line(line)` sees each line as it arrives."""
    # Resolving the environment's paths can wait on a slow mount.
    env = await asyncio.to_thread(launcher.environment)
    process = await asyncio.create_subprocess_exec(
        *launcher.command(*arguments),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=env,
    )
    lines = []
    try:
        async for raw in process.stdout:
            line = raw.decode(errors="replace").rstrip("\n")
            lines.append(line)
            if on_line is not None:
                on_line(line)
        return await process.wait(), lines
    except asyncio.CancelledError:
        # An install or update left running finishes by itself, holding its lock;
        # a status or update check is only read.
        if arguments and arguments[0] in {"--appimage-status", "--check-update"}:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
        raise


# The daily update check


def check_path():
    return state_dir() / "appimage-update-check.json"


def last_check():
    """When the settings app last checked for an update, and what it found:
    `(seconds since the epoch, Update)`, or `(None, None)`."""
    try:
        data = json.loads(check_path().read_text())
        update = Update(
            data["installed_version"],
            data["available_version"],
            bool(data["update_available"]),
            data["release_url"],
        )
        return float(data["checked"]), update
    except (OSError, ValueError, LookupError, TypeError):
        return None, None


def check_due(now=None):
    """Whether a day passed since the settings app last checked for an update."""
    now = time.time() if now is None else now
    last, _ = last_check()
    return last is None or last > now or now - last >= CHECK_SECONDS


def checked(update, now=None):
    """Remember a check and what it found, so the next start shows it again."""
    path = check_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"checked": time.time() if now is None else now, **update.__dict__}
    data["update_available"] = data.pop("available")
    path.write_text(json.dumps(data) + "\n")


def release_notes(version, timeout=10):
    """The notes of the GitHub release of `version` as its Markdown, or None when
    they cannot be read. Blocks; run it in a thread."""
    if not VERSION.fullmatch(version):
        return None
    request = urllib.request.Request(
        RELEASES.format(version=version),
        headers={"Accept": "application/vnd.github+json", "User-Agent": "voxmasq"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read(NOTES_LIMIT))
    except (OSError, ValueError):
        return None
    body = data.get("body") if isinstance(data, dict) else None
    return (body.strip() or None) if isinstance(body, str) else None
