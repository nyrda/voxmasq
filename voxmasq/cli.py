import argparse
import asyncio
import getpass
import json
import os
import signal
import sys
import time
import uuid
from pathlib import Path

from . import __version__
from .audio import microphones
from .backends import BACKENDS
from .config import OVERLAY_STYLES, atomic_write, config_path, credential_path, load, save
from .daemon import Daemon, control
from .process import instance_lock, terminate
from .recording import record


def parser():
    p = argparse.ArgumentParser(prog="voxmasq", description="Voxmasq streaming dictation")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", type=Path, default=config_path())
    sub = p.add_subparsers(dest="command", required=True)
    for name, help_text in {
        "daemon": "Run the dictation service in the foreground",
        "demo": "Transcribe in the terminal",
    }.items():
        s = sub.add_parser(name, help=help_text)
        s.add_argument("--backend", choices=BACKENDS)
        s.add_argument("--microphone")
        if name == "daemon":
            s.add_argument("--output", choices=["keymasq", "stdout"])
        else:
            s.add_argument("--seconds", type=float)
            s.add_argument("--sample", type=Path)
            s.add_argument("--fast", action="store_true")
            s.add_argument("--no-correction", action="store_true", help="Print the raw draft")
    for name, help_text in {
        "start": "Start recording",
        "stop": "Stop recording and finish recognition and typing",
        "toggle": "Start or stop recording",
        "cancel": "Discard pending dictation",
        "status": "Show the current state",
        "shutdown": "Cancel recording and exit the daemon",
    }.items():
        s = sub.add_parser(name, help=help_text)
        s.add_argument("--json", action="store_true")
        if name in {"start", "stop", "cancel"}:
            s.add_argument("--wait", action="store_true")
            s.add_argument("--timeout", type=float, default=30)
        if name in {"start", "toggle"}:
            s.add_argument(
                "--with",
                dest="chosen",
                action="append",
                default=[],
                metavar="NAME[:SLOT=VALUE]",
                help="Apply an instruction or modifier to this dictation, as if said first; "
                "fill a modifier's slot as translate:language=English",
            )
            s.add_argument(
                "--correction",
                action=argparse.BooleanOptionalAction,
                help="Turn the correction pass on or off for this dictation",
            )
    sub.add_parser("setup", help="Configure Voxmasq and install its Keymasq push-to-talk superkey")
    b = sub.add_parser("backend", help="List, select, and configure backends").add_subparsers(
        dest="action", required=True
    )
    b.add_parser("list")
    b.add_parser("set").add_argument("name", choices=BACKENDS)
    s = b.add_parser("configure")
    s.add_argument("name", choices=BACKENDS)
    s.add_argument("--set", nargs=2, action="append", default=[], metavar=("FIELD", "VALUE"))
    m = sub.add_parser("microphone", help="List and select the microphone").add_subparsers(
        dest="action", required=True
    )
    m.add_parser("list")
    m.add_parser("set").add_argument("name", nargs="?")
    v = sub.add_parser("vocabulary", help="Manage corrections and train vocabulary").add_subparsers(
        dest="action", required=True
    )
    v.add_parser("list")
    a = v.add_parser("add")
    a.add_argument("source")
    a.add_argument("target")
    a.add_argument("--force", action="store_true")
    v.add_parser("remove").add_argument("source")
    v.add_parser("test").add_argument("text")
    v.add_parser("teach").add_argument("phrase")
    sub.add_parser("doctor", help="Check tools, backend configuration, and Keymasq")
    s = sub.add_parser("correct", help="Run the correction pass on a draft and print the result")
    s.add_argument("text")
    s = sub.add_parser("overlay", help="Preview the recording overlay with synthetic speech")
    s.add_argument("--style", choices=OVERLAY_STYLES)
    s.add_argument("--state", choices=("recording", "correcting", "done", "error"))
    return p


def note(text):
    print(text, file=sys.stderr, flush=True)


def result(response, as_json=False):
    if response.get("status") != "ok":
        note(response.get("message", "Operation failed"))
        return 3 if response.get("status") == "timeout" else 1
    if as_json:
        print(json.dumps(response))
    else:
        print(f"{response['state']} | {response['backend']} | output={response['output']}")
        if response.get("error"):
            note(response["error"])
    return 0


def prompt(label, default):
    if not sys.stdin.isatty():
        raise ValueError("Interactive setup needs a terminal; use configuration fields or --set")
    return input(f"{label} [{default}]: ").strip() or str(default)


def configure_fields(config, name, assignments=()):
    spec = BACKENDS[name]
    options = config.options(name)
    credentials = {}
    if assignments:
        for key, value in assignments:
            if key not in spec.fields:
                raise ValueError(f"Unknown field for {name}: {key}")
            f = spec.fields[key]
            options[key] = int(value) if type(f.default) is int else value
    else:
        for key, f in spec.fields.items():
            if f.secret:
                if not sys.stdin.isatty():
                    raise ValueError("API key entry needs a terminal; use --set api_key_file PATH")
                secret = getpass.getpass(
                    f"{name} API key, blank keeps current credentials: "
                ).strip()
                if secret:
                    if any(c.isspace() for c in secret):
                        raise ValueError("API key cannot contain whitespace")
                    credentials[name] = secret
            else:
                value = prompt(f.label, options[key])
                options[key] = int(value) if type(f.default) is int else value
    config.backends[name] = options
    config.validate()
    return credentials


async def check_online(config, name):
    """Free provider checks before saving, such as a model catalog lookup.

    A rejected setting fails; an unreachable service only warns.
    """
    check = getattr(BACKENDS[name].create(config), "check", None)
    if check:
        try:
            await check()
        except RuntimeError as error:
            note(f"{error}; saving without checking the model")


# Local runtimes report whether their GPU backend is usable without loading a model.
GPU_CHECKS = {
    "qwen-local": (
        "qwen-live-worker",
        "--check-gpu",
        "gpu",
        (
            "qwen-local needs a GPU with a Vulkan driver, or an NVIDIA GPU with the qwen-cuda "
            "package; without one, use a hosted backend"
        ),
    ),
}


async def choose_microphone():
    sources = await microphones()
    print("auto: PipeWire default")
    for source in sources:
        print(f"{source['description']}\n  {source['name']}")
    return sources


async def pick_microphone(config, name=None):
    if name is None:
        sources = await choose_microphone()
        name = prompt("Microphone node name", config.microphone)
    else:
        sources = await microphones()
    if name != "auto" and all(name != source["name"] for source in sources):
        raise ValueError(f"Unknown PipeWire source {name!r}; run `voxmasq microphone list`")
    config.microphone = name


async def apply_config(config, path, *, backend_name=None, credentials=None):
    # New files keep rejected changes from replacing a key used by the daemon.
    staged = []
    try:
        for name, secret in (credentials or {}).items():
            key_path = credential_path(name).with_name(f"{name}-{uuid.uuid4().hex}")
            atomic_write(key_path, secret + "\n")
            staged.append(key_path)
            config.backends.setdefault(name, {})["api_key_file"] = str(key_path)
        return await _apply_config(config, path, backend_name=backend_name, staged=staged)
    finally:
        if staged:
            # Keep files referenced by the saved configuration, and retain them
            # if the configuration cannot be read safely.
            try:
                persisted = load(path)
            except (OSError, ValueError, TypeError):
                pass
            else:
                referenced = {persisted.options(name).get("api_key_file") for name in BACKENDS}
                for key_path in staged:
                    if str(key_path) not in referenced:
                        key_path.unlink(missing_ok=True)


async def _apply_config(config, path, *, backend_name=None, staged):
    config.validate()
    request = {
        "command": "configure",
        "config": config.as_dict(),
        "config_path": str(path.resolve()),
    }
    if backend_name is not None:
        request["backend_name"] = backend_name
    try:
        response = await control(request, optional=True)
    except BaseException:
        # The daemon may still commit after the client disconnects or times out.
        # Retain the new file when acceptance is unknown.
        staged.clear()
        raise
    if response is not None:
        return result(response)
    BACKENDS[backend_name or config.backend].create(config).validate()
    save(config, path)
    print(f"Saved {path}")
    return 0


async def demo(config, args):
    config.output = "stdout"
    if args.seconds is not None and not 0 < args.seconds <= BACKENDS[config.backend].max_seconds:
        raise ValueError("--seconds must be greater than zero and at most 60")
    if args.fast and not args.sample:
        raise ValueError("--fast requires --sample")
    interactive = args.seconds is None and args.sample is None
    if interactive and not sys.stdin.isatty():
        raise ValueError("Use a terminal, --seconds, or --sample")
    backend = BACKENDS[config.backend].create(config)
    with instance_lock():
        lines = asyncio.Queue()
        loop = asyncio.get_running_loop()
        reader_added = False
        current = None
        interrupted = False
        stop = None
        current_state = "idle"

        from .indicator import Indicator

        indicator = Indicator(config.indicator()) if config.indicator() else None

        def on_state(value):
            nonlocal current_state
            current_state = value
            note(value)
            if indicator:
                indicator.show(value)

        def interrupt():
            nonlocal interrupted
            if interrupted or current is None:
                if current:
                    current.cancel()
                else:
                    lines.put_nowait(None)
            else:
                interrupted = True
                stop.set()
                if current_state == "connecting":
                    current.cancel()
                note("Flushing...")

        def read_line():
            value = sys.stdin.readline()
            lines.put_nowait(value if value else None)
            if not value:
                loop.remove_reader(sys.stdin)

        try:
            note(f"Loading {config.backend}...")
            await backend.prepare()
            if getattr(backend, "startup_seconds", None) is not None:
                note(f"Ready in {backend.startup_seconds:.2f}s.")
            else:
                note("Ready.")
            loop.add_signal_handler(signal.SIGINT, interrupt)
            if interactive:
                loop.add_reader(sys.stdin, read_line)
                reader_added = True
            while True:
                if interactive:
                    note("Enter starts recording; q quits.")
                    line = await lines.get()
                    if line is None or line.strip().lower() == "q":
                        break
                stop = asyncio.Event()
                current_state = "connecting"
                from .vocabulary import load as load_vocabulary
                from .vocabulary import path_for

                mappings, terms = await asyncio.to_thread(load_vocabulary, path_for(args.config))
                current = asyncio.create_task(
                    record(
                        config,
                        backend,
                        stop,
                        on_state,
                        sample=args.sample,
                        fast=args.fast,
                        seconds=args.seconds or 60,
                        mappings=mappings,
                        terms=terms,
                        indicator=indicator,
                        on_draft=lambda text: note(f"Draft: {text}"),
                    )
                )
                waiter = asyncio.create_task(lines.get()) if interactive else None
                try:
                    if waiter:
                        done, _ = await asyncio.wait(
                            [current, waiter], return_when=asyncio.FIRST_COMPLETED
                        )
                        if waiter in done:
                            if waiter.result() is None:
                                interrupted = True
                            stop.set()
                            note("Flushing...")
                    stats = await current
                    if indicator:
                        indicator.show("done", "Done")
                    note(json.dumps(stats))
                except asyncio.CancelledError:
                    note("Cancelled.")
                    break
                finally:
                    if waiter:
                        waiter.cancel()
                        await asyncio.gather(waiter, return_exceptions=True)
                    current = None
                if interrupted or not interactive:
                    break
        finally:
            if reader_added:
                loop.remove_reader(sys.stdin)
            loop.remove_signal_handler(signal.SIGINT)
            if current:
                current.cancel()
                await asyncio.gather(current, return_exceptions=True)
            await backend.close()
            if indicator:
                await asyncio.sleep(1.4)  # let the confirmation fade out
                await indicator.close()
    return 0


async def correct(config, path, text):
    settings = config.corrector()
    if settings is None:
        raise ValueError("Correction is disabled; set correction.enabled = true")
    from .correction import Corrector, retire
    from .vocabulary import load as load_vocabulary
    from .vocabulary import path_for, replace

    mappings, terms = await asyncio.to_thread(load_vocabulary, path_for(path))
    # Like a recording's draft, the text gets replacements before correction.
    text = replace(text, mappings)
    corrector = Corrector(settings, terms=[*mappings.values(), *terms])
    started = time.monotonic()
    corrector.start()
    try:
        await asyncio.wait_for(asyncio.shield(corrector.starting), settings["timeout_seconds"])
        warm = time.monotonic() - started
        result = await corrector.finish(text)
    finally:
        await corrector.close()
        await retire()
    result, spoken = corrector.split(result)
    print(result)
    report = {
        "engine": settings["engine"],
        "model": settings["model"],
        "warm_seconds": round(warm, 3),
    }
    if spoken:
        report["instructions"] = spoken
    note(json.dumps({**report, **corrector.metrics}))
    return 1 if corrector.error else 0


async def dispatch(args):
    # Controls work even if the startup config has become invalid.
    if args.command in {"start", "stop", "toggle", "cancel", "status", "shutdown"}:
        request = {
            "command": args.command,
            "wait": getattr(args, "wait", False),
            "timeout": getattr(args, "timeout", 30),
        }
        if getattr(args, "chosen", None):
            request["with"] = args.chosen
        if getattr(args, "correction", None) is not None:
            request["correction"] = args.correction
        return result(await control(request), args.json)
    if args.command == "vocabulary":
        from .vocabulary_cli import dispatch as vocabulary_dispatch

        return await vocabulary_dispatch(args)
    try:
        config = load(args.config)
    except (OSError, ValueError, TypeError) as error:
        if args.command != "doctor":
            raise
        print(
            json.dumps(
                {"backend": None, "checks": {"configuration": False}, "error": str(error)}, indent=2
            )
        )
        return 1
    if args.command == "overlay":
        from .indicator import executable

        path = executable()
        if not path:
            raise RuntimeError("voxmasq-overlay is not installed")
        style = args.style or (config.indicator() or {}).get("style", "pill")
        argv = [path, "--demo", "--style", style]
        if args.state:
            argv += ["--demo-state", args.state]
        os.execv(path, argv)
    if args.command == "correct":
        return await correct(config, args.config, args.text)
    if args.command in {"daemon", "demo"}:
        for key in ("backend", "microphone", "output"):
            if getattr(args, key, None) is not None:
                setattr(config, key, getattr(args, key))
        config.validate()
        if args.command == "daemon":
            await Daemon(config, args.config).run()
            return 0
        if getattr(args, "no_correction", False):
            config.correction = {**config.correction, "enabled": False}
        return await demo(config, args)
    if args.command == "backend":
        if args.action == "list":
            for name, spec in BACKENDS.items():
                print(f"{name}: {spec.description}")
            return 0
        if args.action == "set":
            config.backend = args.name
        else:
            credentials = configure_fields(config, args.name, args.set)
            await check_online(config, args.name)
            return await apply_config(
                config, args.config, backend_name=args.name, credentials=credentials
            )
        return await apply_config(config, args.config)
    if args.command == "microphone":
        if args.action == "list":
            await choose_microphone()
            return 0
        await pick_microphone(config, args.name)
        return await apply_config(config, args.config)
    if args.command == "setup":
        for name, spec in BACKENDS.items():
            print(f"{name}: {spec.description}")
        config.backend = prompt("Backend", config.backend)
        config.validate()
        credentials = configure_fields(config, config.backend)
        await check_online(config, config.backend)
        await pick_microphone(config)
        code = await apply_config(config, args.config, credentials=credentials)
        if code == 0:
            from .keymasq import executable, install_superkey

            path, created = await asyncio.to_thread(install_superkey)
            print(f"{'Installed' if created else 'Kept existing superkey at'} {path}")
            if created and not executable().exists():
                note(
                    f"The superkey runs {executable()}, which is not installed yet; "
                    "`nix run` installs nothing. Install Voxmasq before using the hotkey."
                )
            print("In Keymasq, map a key or button to the Voxmasq superkey for push-to-talk.")
            print("Start the service with `systemctl --user enable --now voxmasq.service`.")
        return code
    if args.command == "doctor":
        import shutil

        checks = {name: shutil.which(name) for name in ("pw-record", "pw-dump")}
        error = None
        try:
            backend = BACKENDS[config.backend].create(config)
            backend.validate()
        except Exception as exc:
            error = str(exc)
            checks["configuration"] = False
            note(f"Configuration error: {error}")
            print(
                json.dumps(
                    {"backend": config.backend, "checks": checks, "error": error},
                    indent=2,
                )
            )
            return 1
        checks["configuration"] = True
        if hasattr(backend, "check"):
            try:
                await backend.check()
                checks["model"] = True
            except Exception as exc:
                checks["model"] = False
                error = str(exc)
                note(error)
        settings = config.corrector()
        if settings:
            checks["correction"] = shutil.which(settings["command"]) is not None
            if not checks["correction"]:
                error = error or f"Correction engine {settings['command']!r} is not on PATH"
        if settings and config.output == "keymasq":
            # Only the paste path uses the clipboard; live typing does not.
            checks["wl-copy"] = shutil.which("wl-copy") is not None
        if config.indicator():
            from .indicator import executable

            checks["overlay"] = executable() is not None
        if config.backend in GPU_CHECKS:
            worker, flag, check, hint = GPU_CHECKS[config.backend]
            try:
                process = await asyncio.create_subprocess_exec(
                    worker,
                    flag,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                try:
                    _, stderr = await asyncio.wait_for(process.communicate(), 15)
                except TimeoutError:
                    stderr = f"{check} check timed out".encode()
                finally:
                    await terminate(process)
                checks[check] = process.returncode == 0
                if process.returncode and stderr.strip():
                    detail = stderr.decode(errors="replace").strip()
                    error = error or detail
                    note(detail)
                if process.returncode and hint:
                    note(hint)
            except Exception as exc:
                checks[check] = False
                error = error or str(exc)
                note(str(exc))
        # Clipboard-only delivery works without a Keymasq session.
        if config.output == "keymasq" and not (settings and config.insert == "clipboard"):
            from .output import Session

            try:
                session = await Session().connect(config.keymasq_socket())
                try:
                    response = await session.request({"command": "get_status"})
                    checks["keymasq"] = response.get(
                        "keymasqd_connected",
                        response.get("daemon_connected", response.get("connected", False)),
                    )
                finally:
                    await session.close()
            except Exception as exc:
                checks["keymasq"] = False
                error = error or str(exc)
                note(str(exc))
        report = {"backend": config.backend, "checks": checks}
        if error:
            report["error"] = error
        print(json.dumps(report, indent=2))
        return 0 if all(checks.values()) else 1
    raise ValueError("Unknown command")


def main():
    args = parser().parse_args()
    try:
        return asyncio.run(dispatch(args))
    except KeyboardInterrupt:
        return 130
    except (ValueError, TypeError) as error:
        note(f"Configuration error: {error}")
        return 2
    except Exception as error:
        # Avoid printing HTTP responses or connection objects containing credentials.
        from websockets.exceptions import WebSocketException

        note(
            "API connection failed; check credentials and connectivity"
            if isinstance(error, WebSocketException)
            else str(error)
        )
        return 1
