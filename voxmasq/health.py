"""Checks that `doctor` and the daemon's `health` report share."""

import asyncio
import shutil

KEYMASQ_SECONDS = 2


def keymasq_needed(config):
    """Whether delivery uses a Keymasq session; clipboard-only delivery does not."""
    return config.output == "keymasq" and not (config.corrector() and config.insert == "clipboard")


def display_needed(config):
    """Whether the daemon needs a Wayland display: for the overlay, and for the
    clipboard, which delivery after correction uses."""
    corrected = config.output == "keymasq" and config.corrector() is not None
    return corrected or bool(config.indicator())


async def keymasq(config):
    """Whether the Keymasq session answers and is connected to keymasqd.

    Only these fields are read from its status, which also names windows and players."""
    from .output import Session

    report = {
        "needed": keymasq_needed(config),
        "socket": str(config.keymasq_socket()),
        "reachable": False,
        "connected": False,
        "version": None,
        "error": None,
    }
    session = None
    try:
        async with asyncio.timeout(KEYMASQ_SECONDS):
            session = await Session().connect(config.keymasq_socket())
            response = await session.request({"command": "get_status"})
        report["reachable"] = True
        report["connected"] = bool(
            response.get(
                "keymasqd_connected",
                response.get("daemon_connected", response.get("connected", False)),
            )
        )
        if isinstance(response.get("version"), str):
            report["version"] = response["version"]
        if not report["connected"]:
            report["error"] = "The Keymasq session is not connected to keymasqd"
    except TimeoutError:
        report["error"] = "The Keymasq session did not answer"
    except Exception as error:
        report["error"] = str(error)
    finally:
        if session is not None:
            await session.close()
    return report


def correction(config):
    """The correction engine in use, and whether its command is found; `engines`
    says the same of each engine, the one in use with its configured command."""
    from .backends import BACKENDS, model_name
    from .config import ENGINES

    settings = config.corrector()
    engine = config.value("correction", "engine")
    command = config.correction.get("command") or engine
    path = shutil.which(command)
    engines = {}
    for name in ENGINES:
        program = command if name == engine else name
        found = path if name == engine else shutil.which(program)
        engines[name] = {"command": program, "found": found is not None, "path": found}
    report = {
        "enabled": settings is not None,
        "engine": engine,
        "model": settings["model"] if settings else None,
        "command": command,
        "found": path is not None,
        "path": path,
        "engines": engines,
        "error": None,
    }
    if path is None:
        report["error"] = f"Correction engine {command!r} is not on PATH"
    if settings and BACKENDS[config.backend].one_pass:
        report.update(
            engine=config.backend,
            model=model_name(config.backend, config.options()),
            command=None,
            path=None,
            found=True,
            error=None,
            one_pass=True,
        )
    return report


def superkey():
    """Whether Voxmasq's push-to-talk superkey for Keymasq is installed."""
    from .keymasq import superkey_path

    path = superkey_path()
    return {"path": str(path), "installed": path.is_file()}
