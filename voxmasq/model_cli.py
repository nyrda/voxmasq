"""`voxmasq model`: list, download, check, and remove Qwen3-ASR models.

With --json, every command prints JSON to stdout: `list` one object, the
others one object per line, ending with the result or an error."""

import asyncio
import dataclasses
import json
import sys
import time

from . import models


def emit(event):
    print(json.dumps(event), flush=True)


class Meter:
    """Human progress on stderr: one updating line on a terminal, else a line
    at each file and every tenth of the way."""

    def __init__(self, name, stream=None):
        self.label = models.MODELS[name].label
        self.stream = stream or sys.stderr
        self.tty = self.stream.isatty()
        self.started = self.from_bytes = None
        self.shown = None
        self.width = 0

    def __call__(self, event):
        if event.phase == "downloading" and self.started is None:
            self.started, self.from_bytes = time.monotonic(), event.done
        share = event.done / event.total if event.total else 1
        text = (
            f"{self.label}: {event.phase} {event.file}, "
            f"{models.size_text(event.done)} of {models.size_text(event.total)} ({share:.0%})"
        )
        elapsed = time.monotonic() - self.started if self.started else 0
        if event.phase == "downloading" and elapsed > 1:
            text += f", {models.size_text((event.done - self.from_bytes) / elapsed)}/s"
        if self.tty:
            self.stream.write("\r" + text.ljust(self.width))
            self.stream.flush()
            self.width = len(text)
        else:
            step = (event.phase, event.file, int(share * 10))
            if step != self.shown:
                self.shown = step
                print(text, file=self.stream, flush=True)

    def end(self):
        if self.tty and self.width:
            self.stream.write("\n")
            self.stream.flush()
            self.width = 0


async def run(function, name, as_json):
    """Run `function`, models.download_async or verify_async, with progress
    output. Ctrl+C stops it, keeping a partial download for the next run."""
    meter = None if as_json else Meter(name)

    def progress(event):
        if as_json:
            emit({"event": "progress", **dataclasses.asdict(event)})
        else:
            meter(event)

    try:
        return await function(name, progress=progress)
    except asyncio.CancelledError:
        if meter:
            meter.end()
        if function is models.download_async:
            message = f"Download stopped; run `voxmasq model download {name}` again to resume"
        else:
            message = "Check stopped"
        if as_json:
            emit({"event": "error", "model": name, "code": "cancelled", "message": message})
        else:
            print(message, file=sys.stderr, flush=True)
        raise
    finally:
        if meter:
            meter.end()


async def fetch(name, as_json=False):
    """Download model `name` unless it is installed, with progress output."""
    if name in models.installed():
        return models.path(name)
    return await run(models.download_async, name, as_json)


def show(config):
    rows = [models.status(name, config) for name in models.MODELS]
    print(f"Qwen3-ASR models in {models.root()}")
    for row in rows:
        if row["installed"]:
            state = "installed" + (", in use" if row["in_use"] else "")
        elif row["downloaded"]:
            state = f"not installed, {row['downloaded'] / row['size']:.0%} downloaded"
        else:
            state = "not installed"
        print(f"  {row['name']}  {row['label']}  {models.size_text(row['size']):>7}  {state}")
    print("\nSetups for qwen-local:")
    for choice in models.choices(config):
        mark = ", selected" if choice["selected"] else ""
        print(
            f"  {choice['id']:<9}  {choice['label']:<22}  model {choice['model']}, "
            f"device {choice['device']}, {models.size_text(choice['size'])}{mark}"
        )
    print("\nSwitch with `voxmasq model use SETUP`, which downloads its model if needed.")


async def dispatch(args, config):
    """Run a model command. `config` is None when it cannot be read."""
    as_json = getattr(args, "json", False)
    try:
        if args.action == "list":
            if as_json:
                emit(
                    {
                        "root": str(models.root()),
                        "models": [models.status(name, config) for name in models.MODELS],
                        "choices": models.choices(config),
                    }
                )
            else:
                show(config)
            return 0
        name = args.name
        label = models.MODELS[name].label
        if args.action == "download":
            already = name in models.installed()
            path = await fetch(name, as_json)
            if as_json:
                emit({"event": "installed", "model": name, "path": str(path)})
            else:
                print(f"{label} {'was already' if already else 'is'} installed in {path}")
            return 0
        if args.action == "verify":
            bad = await run(models.verify_async, name, as_json)
            if as_json:
                emit({"event": "verified", "model": name, "ok": not bad, "bad": bad})
            elif bad:
                print(
                    f"{label} is damaged: {', '.join(bad)}. Run `voxmasq model remove {name} --force` "
                    f"and `voxmasq model download {name}` to fetch it again",
                    file=sys.stderr,
                )
            else:
                print(f"{label} matches its checksums")
            return 1 if bad else 0
        if config is None and not args.force:
            raise models.InUse(
                "The configuration cannot be read to check whether qwen-local uses "
                f"{label}; fix it, or pass --force"
            )
        # Not in a thread: Ctrl+C then cannot leave a removal running unreported.
        removed = models.remove(name, config=config, force=args.force)
        if as_json:
            emit({"event": "removed", "model": name, "removed": removed})
        else:
            print(f"Removed {label}" if removed else f"{label} is not installed")
        return 0
    except (models.ModelError, OSError) as error:
        if not as_json:
            raise
        emit(
            {
                "event": "error",
                "model": getattr(args, "name", None),
                "code": getattr(error, "code", "error"),
                "message": str(error),
            }
        )
        return 1
