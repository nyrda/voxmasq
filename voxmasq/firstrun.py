"""Decisions of the first run and the settings app's status, shared with the CLI.

What to suggest for recognition, whether recognition can run, and what the
service needs: these read the configuration, the models, and systemd, and
decide nothing about how they are shown.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import models
from .backends import BACKENDS
from .config import ENGINES
from .locations import qwen_worker

# pi providers spell the same release as v4.1, v4-1 or v4p1.
DEEPSEEK_FLASH = re.compile(
    r"(?<![a-z0-9])deepseek[ /_-]*v?4[.p_-]1[ _-]*flash(?![a-z0-9])", re.IGNORECASE
)


def deepseek_models(listing):
    """Interactive DeepSeek V4.1 Flash options across all listed pi providers."""
    return [
        model
        for model in listing["models"]
        if model.get("listed", True)
        and (DEEPSEEK_FLASH.search(model["id"]) or DEEPSEEK_FLASH.search(model["name"]))
        and not model["id"].lower().endswith(":batch")
    ]


def state_dir():
    data = os.environ.get("XDG_STATE_HOME", "")
    # The XDG specification ignores a relative path.
    base = Path(data) if os.path.isabs(data) else Path.home() / ".local" / "state"
    return base / "voxmasq"


def marker_path():
    """Exists once the first run was finished or skipped."""
    return state_dir() / "first-run-done"


def should_open(config_path):
    """Whether the settings app starts with the first run: for a new user, whose
    configuration does not exist and who has not finished or skipped it before."""
    return not marker_path().exists() and not Path(config_path).exists()


def mark_done():
    path = marker_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def suggested_engine(config, installed):
    """Prefer a working installation of the configured command. On a repeat
    setup, respect a previous choice to type live even if an engine appeared."""
    if not installed or not config.value("correction", "enabled"):
        return None
    current = config.value("correction", "engine")
    return current if current in installed else installed[0]


def suggested_model(engine, current, listing):
    """Keep explicit choices. Never substitute a different pi provider just
    because its model happens to be listed first."""
    if current:
        return current
    available = [m["id"] for m in listing["models"] if m.get("listed", True)]
    default = ENGINES[engine][0]
    if engine == "pi":
        return default if default in available else None
    if engine == "codex":
        terra = {
            tuple(map(int, match.groups())): model
            for model in available
            if (match := re.fullmatch(r"gpt-(\d+)\.(\d+)-terra", model))
        }
        return terra[max(terra)] if terra else default
    return "sonnet" if "sonnet" in available else default


async def suggested_choice():
    """The local setup that fits this computer: the large model where the worker
    finds a GPU, the small one on the CPU otherwise, or None without the worker."""
    from .backends.qwen import check_gpu

    worker = qwen_worker()
    if worker is None:
        return None
    try:
        gpu = (await check_gpu(worker))[0]
    except OSError:
        gpu = False
    return models.CHOICES[0] if gpu else models.CHOICES[-1]


@dataclass(frozen=True)
class Recognition:
    """How recognition is set up: `ready` when it can run, else `problem` says why."""

    backend: str
    choice: object  # a models.Choice for qwen-local with one, else None
    ready: bool
    problem: str | None  # "worker", "model", "codex", or "key"


def recognition(config):
    """Whether the selected backend can recognize speech without asking anything:
    qwen-local needs its worker and model, hosted services need a key or Codex login."""
    from .configure import has_key

    name = config.backend
    if name == "qwen-local":
        choice = models.choice_for(config.options(name))
        if qwen_worker() is None:
            return Recognition(name, choice, False, "worker")
        if not models.users(config):
            return Recognition(name, choice, False, "model")
        return Recognition(name, choice, True, None)
    if name == "openai-codex":
        try:
            BACKENDS[name].create(config).validate()
        except ValueError:
            return Recognition(name, None, False, "codex")
    if BACKENDS[name].api_key_env and not has_key(config, name):
        return Recognition(name, None, False, "key")
    return Recognition(name, None, True, None)


@dataclass(frozen=True)
class Service:
    """What the service needs. `action` is None when nothing does, else what fixes
    it: "install" writes this installation's unit, "start" starts the unit systemd
    has, "restart" restarts it. `state` names the situation for the message."""

    state: str
    action: str | None


def service(daemon, report, reached):
    """Decide from the daemon's answer and `service.status()`.

    `daemon` is "running", "not_running", or "mismatch", the last for a daemon of
    another protocol version, such as one from before an upgrade."""
    if not reached:
        # No systemd user manager: the daemon runs only when started by hand.
        return Service("running" if daemon == "running" else "no_systemd", None)
    loaded = bool(report.get("loaded_from"))
    active = report.get("active") == "active"
    # Our own unit that runs another installation's voxmasq, such as a moved venv.
    stale = report.get("managed") and not report.get("current")
    if daemon == "running":
        if active and stale:
            # Compatible, but started from another installation, such as a moved venv.
            return Service("outdated", "install")
        if active:
            return Service("running", None)
        # Started by hand, such as `voxmasq daemon` in a terminal.
        return Service("outside", None)
    if daemon == "mismatch":
        if stale:
            return Service("mismatch", "install")
        if active:
            # Upgraded while the old daemon kept running.
            return Service("mismatch", "restart")
        return Service("foreign", None)
    if not loaded:
        return Service("missing", "install")
    if stale:
        return Service("stopped", "install")
    if report.get("active") in {"activating", "reloading"}:
        return Service("starting", None)
    if active:
        # Running but not answering yet, such as while it starts; a restart helps
        # one that hangs.
        return Service("starting", "restart")
    return Service("failed" if report.get("active") == "failed" else "stopped", "start")
