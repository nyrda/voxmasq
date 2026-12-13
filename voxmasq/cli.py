import argparse
import asyncio
import getpass
import json
import os
import shutil
import signal
import sys
import time
import uuid
from pathlib import Path

import tomlkit

from . import __version__, client, configure, engines, firstrun, models
from .audio import levels, microphones
from .backends import BACKENDS, model_name
from .client import control
from .config import (
    DEFAULT_INSTRUCTIONS,
    ENGINES,
    INSERT_MODES,
    SPEEDS,
    atomic_write,
    config_path,
    credential_path,
    load,
    load_files,
    restore_instructions,
    save,
)
from .configure import set_correction
from .daemon import Daemon
from .process import instance_lock
from .recording import CHECK_TEXT, record, run_correction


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
            s.add_argument(
                "--terms",
                action="append",
                default=[],
                metavar="LIST",
                help="Merge a named term list on top of the default list; repeat for more",
            )
    for name, help_text in {
        "start": "Start recording",
        "stop": "Stop recording and finish recognition and typing",
        "toggle": "Start or stop recording",
        "cancel": "Discard pending dictation",
        "status": "Show the state, the backend, correction, Keymasq, and the last reload",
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
                help="Apply an instruction to this dictation, as if said first; "
                "fill a slot of its prompt as translate:language=English",
            )
            s.add_argument(
                "--terms",
                action="append",
                default=[],
                metavar="LIST",
                help="Merge a named term list on top of the default list; repeat for more",
            )
            s.add_argument(
                "--correction",
                action=argparse.BooleanOptionalAction,
                help="Turn the correction pass on or off for this dictation",
            )
    sub.add_parser(
        "events", help="Print the daemon's events: states, drafts, results, and reloads"
    ).add_argument("--json", action="store_true", help="One JSON object per line")
    s = sub.add_parser(
        "try",
        help="Capture the next dictation and print its draft and result instead of "
        "pasting or typing it",
    )
    s.add_argument("--json", action="store_true", help="Print the events as JSON lines")
    s.add_argument("--timeout", type=float, default=300, help="Seconds to wait for a dictation")
    sub.add_parser(
        "setup", help="Configure Voxmasq in the terminal, then push-to-talk and the service"
    )
    s = sub.add_parser("gui", help="Open the settings app")
    s.add_argument("--setup", action="store_true", help="Show setup and status on Home")
    k = sub.add_parser(
        "push-to-talk", help="Show or choose the key held to dictate, through Keymasq"
    ).add_subparsers(dest="action", required=True)
    k.add_parser(
        "show", help="Show the inputs bound to the Voxmasq superkey in Keymasq"
    ).add_argument("--json", action="store_true")
    k.add_parser(
        "set", help="Press a key or button to bind it in the Voxmasq profile of Keymasq"
    ).add_argument("--timeout", type=float, default=60, help="Seconds to wait for the press")
    k.add_parser(
        "refresh",
        help="Point the superkeys Voxmasq wrote for another installation at this voxmasq",
    )
    k.add_parser(
        "remove",
        help="Remove the Voxmasq profile and the superkeys Voxmasq wrote, unless changed",
    )
    q = sub.add_parser(
        "model", help="List, download, check, and remove Qwen3-ASR models for qwen-local"
    ).add_subparsers(dest="action", required=True)
    q.add_parser("list", help="Show the models and the setups they offer").add_argument(
        "--json", action="store_true"
    )
    s = q.add_parser("download", help="Download and verify a model; run again to resume")
    s.add_argument("name", choices=models.MODELS)
    s.add_argument("--json", action="store_true", help="Print progress as JSON lines")
    s = q.add_parser("verify", help="Check an installed model against its checksums")
    s.add_argument("name", choices=models.MODELS)
    s.add_argument("--json", action="store_true", help="Print progress as JSON lines")
    s = q.add_parser("remove", help="Delete a model and any partial download of it")
    s.add_argument("name", choices=models.MODELS)
    s.add_argument("--force", action="store_true", help="Remove it even if qwen-local uses it")
    s.add_argument("--json", action="store_true")
    q.add_parser(
        "use", help="Select qwen-local with a setup, downloading its model if needed"
    ).add_argument("setup", choices=[choice.id for choice in models.CHOICES])
    b = sub.add_parser("backend", help="List, select, and configure backends").add_subparsers(
        dest="action", required=True
    )
    b.add_parser(
        "list", help="Show each backend, its model and provider, and whether it has a key"
    ).add_argument("--json", action="store_true")
    b.add_parser("set").add_argument("name", choices=BACKENDS)
    s = b.add_parser("configure")
    s.add_argument("name", choices=BACKENDS)
    s.add_argument("--set", nargs=2, action="append", default=[], metavar=("FIELD", "VALUE"))
    s = b.add_parser(
        "models", help="List the models a backend can use, such as Vercel's streaming models"
    )
    s.add_argument("name", choices=BACKENDS)
    s.add_argument("--json", action="store_true")
    s = b.add_parser("remove-key", help="Delete the key saved for a hosted backend")
    s.add_argument("name", choices=[name for name, spec in BACKENDS.items() if spec.api_key_env])
    s.add_argument("--force", action="store_true", help="Remove it even if the backend is in use")
    m = sub.add_parser("microphone", help="List and select the microphone").add_subparsers(
        dest="action", required=True
    )
    m.add_parser(
        "list", help="Show each microphone, how it is connected, and the default"
    ).add_argument("--json", action="store_true")
    m.add_parser("set").add_argument("name", nargs="?")
    s = m.add_parser("level", help="Show the microphone's input level until interrupted")
    s.add_argument("name", nargs="?", help="A PipeWire source, the configured one by default")
    s.add_argument("--seconds", type=float, help="Stop after this many seconds")
    c = sub.add_parser("correction", help="Show and change the correction pass").add_subparsers(
        dest="action", required=True
    )
    c.add_parser("show", help="Show the correction settings in use")
    c.add_parser("on", help="Correct dictations before they are delivered")
    c.add_parser("off", help="Type the transcript as it arrives, at stop for one-pass models")
    c.add_parser("check", help="Run the configured engine once on a short draft").add_argument(
        "--json", action="store_true"
    )
    s = c.add_parser("models", help="List the models an engine offers, as the engine reports them")
    s.add_argument("search", nargs="?", help="Show only models whose name or ID has these words")
    s.add_argument("--engine", choices=ENGINES, help="Another engine than the configured one")
    s.add_argument("--refresh", action="store_true", help="Ask the engine again")
    s.add_argument("--json", action="store_true")
    s = c.add_parser(
        "set", help="Change the engine, model, or other settings; `default` resets one"
    )
    s.add_argument("--engine", choices=ENGINES)
    s.add_argument("--model", help="A model of the engine; a new engine starts with its default")
    s.add_argument("--reasoning", metavar="LEVEL")
    s.add_argument("--speed", choices=[*SPEEDS, "default"])
    s.add_argument("--timeout", metavar="SECONDS")
    s.add_argument("--command", dest="program", metavar="PATH", help="The engine's executable")
    i = sub.add_parser(
        "instructions", help="List instructions and restore the ones Voxmasq ships"
    ).add_subparsers(dest="action", required=True)
    i.add_parser("list", help="Show every instruction, what to say, and what it does")
    s = i.add_parser(
        "restore", help="Put shipped instructions back: the named ones, or all missing"
    )
    s.add_argument("names", nargs="*", metavar="NAME")
    s = i.add_parser(
        "set", help="Add an instruction or change one; what you leave out stays as it is"
    )
    s.add_argument("name")
    s.add_argument(
        "--say", action="append", metavar="PHRASE", help="A phrase that applies it; repeat for more"
    )
    s.add_argument(
        "--no-say", action="store_true", help="No phrases, for one only chosen or always on"
    )
    s.add_argument("--at", choices=("start", "end"), help="Where in the dictation it is said")
    s.add_argument("--prompt", help="How the correction model changes the text; '' removes it")
    s.add_argument("--insert", choices=(*INSERT_MODES, "default"), help="How the text goes in")
    s.add_argument(
        "--paste-shortcut", metavar="KEYS", help="The paste key, such as ctrl+v, or default"
    )
    s.add_argument("--before", metavar="CONTROLS", help="Keymasq controls before the text")
    s.add_argument("--after", metavar="CONTROLS", help="Keymasq controls after the text")
    s.add_argument("--always", action=argparse.BooleanOptionalAction, help="Apply it always")
    s.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        help="With a prompt: --no-stream waits until you stop speaking",
    )
    s.add_argument(
        "--discard", action=argparse.BooleanOptionalAction, help="Drop the dictation when said"
    )
    s.add_argument(
        "--terms",
        action="append",
        metavar="LIST",
        help="Merge a named term list when this instruction applies; repeat for more",
    )
    s.add_argument(
        "--no-terms",
        action="store_true",
        help="Remove attached term lists from this instruction",
    )
    i.add_parser("remove", help="Delete an instruction and its own key").add_argument("name")
    s = i.add_parser("rename", help="Rename an instruction and its own key")
    s.add_argument("old")
    s.add_argument("new")
    s = i.add_parser(
        "key",
        help="Create a Keymasq superkey that dictates with an instruction applied while held",
    )
    s.add_argument("name")
    s.add_argument(
        "--value",
        action="append",
        default=[],
        metavar="SLOT=VALUE",
        help="Fill a slot of its prompt, as language=English",
    )
    s.add_argument(
        "--press", action="store_true", help="Press a key to bind it in the Voxmasq profile"
    )
    s.add_argument("--timeout", type=float, default=60, help="Seconds to wait for the press")
    s.add_argument("--remove", action="store_true", help="Remove the superkey and its binding")
    sub.add_parser("settings", help="Show every setting in use, with defaults marked")
    v = sub.add_parser("vocabulary", help="Manage corrections and train vocabulary").add_subparsers(
        dest="action", required=True
    )
    v.add_parser("list", help="Show term lists and replacements").add_argument(
        "--list", dest="list_name", metavar="NAME", help="Show only one named term list"
    )
    a = v.add_parser("add")
    a.add_argument("source")
    a.add_argument("target")
    a.add_argument("--force", action="store_true")
    v.add_parser("remove").add_argument("source")
    v.add_parser("test").add_argument("text")
    v.add_parser("teach").add_argument("phrase")
    t = v.add_parser("term", help="Add or remove terms in a term list").add_subparsers(
        dest="term_action", required=True
    )
    ta = t.add_parser("add", help="Add one or more spelling hints to a term list")
    ta.add_argument("--list", dest="list_name", metavar="NAME", help="Target term list")
    ta.add_argument("terms", nargs="+", metavar="TERM")
    tr = t.add_parser("remove", help="Remove one or more spelling hints from a term list")
    tr.add_argument("--list", dest="list_name", metavar="NAME", help="Target term list")
    tr.add_argument("terms", nargs="+", metavar="TERM")
    tl = v.add_parser(
        "terms", help="Create, rename, delete, or choose the default term list"
    ).add_subparsers(dest="lists_action", required=True)
    tl.add_parser("create", help="Create an empty named term list").add_argument("name")
    tlr = tl.add_parser("rename", help="Rename a term list")
    tlr.add_argument("old")
    tlr.add_argument("new")
    tl.add_parser("delete", help="Delete a named term list").add_argument("name")
    tl.add_parser("default", help="Choose the default term list").add_argument("name")
    ts = v.add_parser(
        "suggest", help="Ask the correction engine to suggest spelling hints for a topic"
    )
    ts.add_argument("topic", help="Domain, app, or workflow to generate terms for")
    ts.add_argument(
        "--list", dest="list_name", metavar="NAME", help="Term list to populate (created if new)"
    )
    ts.add_argument("--count", type=int, default=40, help="Approximate number of terms (1–100)")
    ts.add_argument(
        "--yes", "-y", action="store_true", help="Save all suggested terms without prompting"
    )
    o = sub.add_parser(
        "output", help="Show and change delivery, the overlay, and notifications"
    ).add_subparsers(dest="action", required=True)
    o.add_parser("show", help="Show the output settings in use")
    s = o.add_parser("set", help="Change output settings; `default` resets one")
    s.add_argument("--insert", choices=(*INSERT_MODES, "default"), help="Paste, type, or copy only")
    s.add_argument("--paste-shortcut", metavar="KEYS", help="Such as ctrl+v, or default")
    s.add_argument(
        "--trailing-space", action=argparse.BooleanOptionalAction, help="Add a space after the text"
    )
    s.add_argument(
        "--overlay", action=argparse.BooleanOptionalAction, help="Show the draft while recording"
    )
    s.add_argument("--overlay-position", choices=("top", "bottom", "default"))
    s.add_argument(
        "--notifications", action=argparse.BooleanOptionalAction, help="Desktop notifications"
    )
    sub.add_parser("doctor", help="Check tools, backend configuration, and Keymasq")
    s = sub.add_parser(
        "service", help="Install or remove the systemd user service for this voxmasq"
    ).add_subparsers(dest="action", required=True)
    s.add_parser(
        "install", help="Write the user unit for this voxmasq, then enable and start it"
    ).add_argument("--force", action="store_true", help="Replace a unit Voxmasq did not write")
    s.add_parser(
        "start",
        help="Start the service, enabling the unit systemd has or installing this one",
    ).add_argument("--restart", action="store_true", help="Restart it if it runs")
    s.add_parser("uninstall", help="Stop, disable, and remove the unit Voxmasq wrote")
    s.add_parser("status", help="Show the user unit, the command it runs, and its state")
    s = sub.add_parser("correct", help="Run the correction pass on a draft and print the result")
    s.add_argument("text")
    s.add_argument(
        "--with",
        dest="chosen",
        action="append",
        default=[],
        metavar="NAME[:SLOT=VALUE]",
        help="Apply an instruction as if said first, as with `start --with`",
    )
    s.add_argument(
        "--terms",
        action="append",
        default=[],
        metavar="LIST",
        help="Merge a named term list on top of the default list; repeat for more",
    )
    s.add_argument("--json", action="store_true", help="Print the whole result as JSON")
    s = sub.add_parser("overlay", help="Preview the recording overlay with synthetic speech")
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
        return 0
    backend = response["backend"]
    print(
        f"{response['state']} | {backend['name']} {backend['status']} | output={response['output']}"
    )
    last = response.get("last_result") or {}
    if response.get("error"):
        failed = last.get("status") == "failed" and last.get("error") == response["error"]
        note(("last dictation failed: " if failed else "") + response["error"])
    elif last.get("delivery_warning"):
        note(f"last dictation: {last['delivery_warning']}")
    if "correction" in response:
        print("\n".join(health_lines(response)))
    return 0


def health_lines(report):
    """The rest of `status`: correction, Keymasq, the superkey, and the last reload."""
    lines = []
    correction = report["correction"]
    if correction.get("one_pass"):
        lines.append(f"correction: {correction['model']} (one pass)")
    elif correction["enabled"]:
        found = "found" if correction["found"] else "not found"
        lines.append(
            f"correction: {correction['engine']}, {correction['model']}, "
            f"{correction['command']} {found}"
        )
    else:
        lines.append("correction: off")
    keymasq = report["keymasq"]
    if keymasq["connected"]:
        state = "connected"
    else:
        state = keymasq["error"] or "not connected"
    lines.append(f"keymasq: {state}" + ("" if keymasq["needed"] else " (not needed)"))
    lines.append(f"superkey: {'installed' if report['superkey']['installed'] else 'not installed'}")
    # An older daemon does not report its display.
    if display := report.get("display"):
        state = display["display"] if display["connected"] else display["error"]
        lines.append(f"display: {state}" + ("" if display["needed"] else " (not needed)"))
    reload = report["reload"]
    if not reload["ok"]:
        lines.append(f"configuration: {reload['file']} not loaded: {reload['error']}")
    if report.get("capture"):
        lines.append("capture: armed; dictations go to the capturing client")
    return lines


def describe_event(event):
    """One line for an event of `voxmasq events`."""
    kind = event.get("event")
    if kind == "subscribed":
        return (
            f"subscribed: {event['state']}, {event['backend']['name']} {event['backend']['status']}"
        )
    if kind == "state":
        return f"state: {event['state']}" + (f" ({event['error']})" if event.get("error") else "")
    if kind == "draft":
        return f"draft: {event['text']}"
    if kind == "result":
        text = f"result: {event['status']}"
        if event.get("error"):
            text += f" ({event['error']})"
        if event.get("captured"):
            text += ", captured"
        if event.get("text") is not None:
            text += f": {event['text']}"
        return text
    if kind == "backend":
        return f"backend: {event['name']} {event['status']}" + (
            f" ({event['error']})" if event.get("error") else ""
        )
    if kind == "reload":
        if event["ok"]:
            return "reload: ok" + (
                f", {' and '.join(event['changed'])}" if event.get("changed") else ""
            )
        return f"reload: {event['file']} not loaded: {event['error']}"
    if kind == "capture":
        return f"capture: {'armed' if event['armed'] else 'released'}"
    if kind == "closed":
        return f"closed: {event['reason']}" + (
            f" ({event['message']})" if event.get("message") else ""
        )
    return json.dumps(event)


async def events(as_json):
    async with await client.subscribe() as subscription:
        print(json.dumps(subscription.hello) if as_json else describe_event(subscription.hello))
        async for event in subscription:
            print(json.dumps(event) if as_json else describe_event(event), flush=True)
    return 0


def describe_instructions(found):
    parts = []
    for entry in found:
        text = entry["name"]
        if entry["source"] == "spoken":
            text += f" (said {json.dumps(entry['phrase'], ensure_ascii=False)})"
        else:
            text += f" ({entry['source']})"
        text += "".join(f", {key}={value}" for key, value in entry["slots"].items())
        parts.append(text)
    return "; ".join(parts)


def describe_delivery(delivery):
    if delivery is None:
        return "nothing delivered"
    words = {
        "paste": "paste",
        "type": "type",
        "clipboard": "copy to the clipboard",
        "stdout": "print",
        "controls": "send only controls",
        "none": "send nothing",
    }
    text = words.get(delivery["mode"], delivery["mode"])
    if delivery.get("live"):
        text += " live"
    controls = [f"{key} {delivery[key]!r}" for key in ("before", "after") if delivery.get(key)]
    if controls:
        text += " with " + " and ".join(controls)
    return text


async def try_dictation(as_json, timeout):
    """Capture the next dictation, however it starts, and print it."""
    async with await client.subscribe(capture=True) as subscription:
        note(
            "Capturing the next dictation: hold your push-to-talk key, or run "
            "`voxmasq start` and `voxmasq stop`. Nothing is pasted, typed, or printed by "
            "the service."
        )
        live = sys.stderr.isatty() and not as_json
        try:
            async with asyncio.timeout(timeout):
                return await show_capture(subscription, as_json, live)
        except TimeoutError:
            raise RuntimeError(f"No dictation within {timeout:g} seconds") from None


async def show_capture(subscription, as_json, live):
    """Print the captured dictation's draft while it runs, then its result."""
    async for event in subscription:
        if as_json:
            print(json.dumps(event), flush=True)
        kind = event.get("event")
        if kind == "draft" and event.get("captured") and live:
            tail = " ".join(event["text"].split())[-(shutil.get_terminal_size().columns - 8) :]
            print(f"\r\033[KDraft: {tail}", end="", file=sys.stderr, flush=True)
        elif kind == "closed":
            raise RuntimeError(event.get("message") or "The daemon closed the stream")
        elif kind == "result" and event.get("captured") and "text" in event:
            # Only this client's capture carries the text; others get a summary.
            if live:
                print(file=sys.stderr)
            if as_json:
                return 0 if event["status"] == "completed" else 1
            if event["status"] != "completed":
                note(
                    f"Dictation {event['status']}"
                    + (f": {event['error']}" if event.get("error") else "")
                )
                return 1
            if event.get("draft") is not None:
                note(f"Draft: {event['draft']}")
            if event["instructions"]:
                note(f"Instructions: {describe_instructions(event['instructions'])}")
            note(f"Would {describe_delivery(event['delivery'])}")
            if (event.get("metrics") or {}).get("correction_error"):
                note(f"Correction failed: {event['metrics']['correction_error']}")
            print(event["text"] or "", flush=True)
            return 0
    raise RuntimeError("The daemon closed the stream")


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
    # Only what differs from the defaults is kept, so the file holds what was chosen.
    defaults = {
        key: str(credential_path(name)) if f.secret else f.default for key, f in spec.fields.items()
    }
    config.backends[name] = {k: v for k, v in options.items() if v != defaults[k]}
    if not config.backends[name]:
        del config.backends[name]
    return credentials


async def check_online(config, name, credentials=None):
    """Provider checks before saving: a new key opens a session without audio, which
    fails when the provider refuses it, and free lookups such as a model catalog,
    where a rejected setting fails and an unreachable service only warns.
    """
    if key := (credentials or {}).get(name):
        from .configure import check_key

        print(f"Checking the key with {BACKENDS[name].provider}...")
        await check_key(config, name, key)
    check = getattr(BACKENDS[name].create(config), "check", None)
    if check:
        try:
            await check()
        except RuntimeError as error:
            note(f"{error}; saving without checking the model")


async def choose_setup(config):
    """Ask which qwen-local setup to use, suggesting one for this computer."""
    from .firstrun import suggested_choice

    current = models.choice_for(config.options("qwen-local"))
    if current is None:
        current = await suggested_choice() or models.CHOICES[-1]
    have = models.installed()
    print("qwen-local runs Qwen3-ASR on this computer:")
    for choice in models.CHOICES:
        size = "installed" if choice.model in have else models.size_text(choice.size)
        print(f"  {choice.id}: {choice.label}, {size}. {choice.description}")
    picked = prompt("Setup", current.id)
    for choice in models.CHOICES:
        if choice.id == picked:
            return choice
    raise ValueError(f"Setup must be one of {', '.join(c.id for c in models.CHOICES)}")


async def use_setup(config, choice):
    """Select qwen-local with `choice`, downloading its model if needed."""
    from .model_cli import fetch

    await fetch(choice.model)
    config.backend = "qwen-local"
    config.backends["qwen-local"] = {**config.backends.get("qwen-local", {}), **choice.settings}
    config.validate()


def list_backends(config, as_json=False):
    """Each backend with the model it transcribes with, where it runs, and for hosted
    ones whether a key is saved, marking the one in use."""
    rows = []
    for name, spec in BACKENDS.items():
        options = config.options(name)
        row = {
            "name": name,
            "model": model_name(name, options),
            "provider": spec.provider or None,
            "key": configure.has_key(config, name) if spec.api_key_env else None,
            "in_use": name == config.backend,
            "description": spec.description,
        }
        if "model" in spec.fields and name != "qwen-local":
            row["model_id"] = options["model"]
        rows.append(row)
    if as_json:
        print(json.dumps(rows, indent=2))
        return
    for row in rows:
        model = row["model"]
        if row.get("model_id") and row["model_id"] != model:
            model += f" ({row['model_id']})"
        where = f"hosted by {row['provider']}" if row["provider"] else "on this computer"
        if row["key"] is not None:
            where += ", key saved" if row["key"] else ", no key yet"
        mark = " (in use)" if row["in_use"] else ""
        print(f"{row['name']}: {model}, {where}{mark}")


async def list_backend_models(config, name, as_json=False):
    """List selectable models and setups, with per-model speeds for Codex."""
    if name == "vercel-api":
        from .backends import vercel

        try:
            found = await asyncio.to_thread(vercel.streaming_models)
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            raise RuntimeError("Could not read the Vercel AI Gateway model catalog") from None
        current = config.options(name)["model"]
        rows = [{**entry, "in_use": model == current} for model, entry in found.items()]
    elif name == "openai-codex":
        from .backends import openai_codex

        options = config.options(name)
        current = options["model"]
        found = await openai_codex.audio_models(options["command"], current)
        rows = [{**entry, "in_use": model == current} for model, entry in found.items()]
        if not rows and not as_json:
            print("Codex did not list any models with audio input")
    elif name == "openai-responses":
        from .backends import openai_responses

        current = config.options(name)["model"]
        found = openai_responses.audio_models(current)
        rows = [{**entry, "in_use": model == current} for model, entry in found.items()]
    elif name == "qwen-local":
        current = models.choice_for(config.options(name))
        rows = [
            {"id": choice.id, "name": choice.label, "in_use": choice == current}
            for choice in models.CHOICES
        ]
    else:
        rows = [{"id": None, "name": BACKENDS[name].model_name, "in_use": True}]
    if as_json:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        mark = " (in use)" if row["in_use"] and len(rows) > 1 else ""
        if "speeds" in row:
            mark += f" ({', '.join(row['speeds'])})"
        print(f"{row['id']}: {row['name']}{mark}" if row["id"] else row["name"])
    return 0


async def show_level(microphone, seconds=None):
    """Draw the microphone's level as a bar on one line, as the settings app shows it."""
    width = 40
    started = time.monotonic()
    tty = sys.stdout.isatty()
    shown = 0.0
    async for value in levels(microphone):
        shown = max(value, shown * 0.8)
        filled = round(shown * width)
        line = f"{microphone}: [{'#' * filled}{' ' * (width - filled)}] {shown:4.0%}"
        print(f"\r{line}" if tty else line, end="" if tty else "\n", flush=True)
        if seconds is not None and time.monotonic() - started >= seconds:
            break
    if tty:
        print()
    return 0


async def choose_microphone(as_json=False, current=None):
    """Print the sources, marking `current`, the configured one, which is shown also
    when PipeWire does not list it now."""
    sources = await microphones()
    shown = [{**source, "listed": True} for source in sources]
    if current and current != "auto" and all(s["name"] != current for s in sources):
        missing = {"name": current, "description": current, "detail": "Not connected now"}
        shown.append({**missing, "default": False, "listed": False})
    default = next((s["description"] for s in sources if s["default"]), None)
    if as_json:
        detail = f"Now {default}" if default else ""
        auto = {"name": "auto", "description": "System default", "detail": detail}
        shown = [{**auto, "default": False, "listed": True}, *shown]
        print(json.dumps([{**source, "in_use": source["name"] == current} for source in shown]))
        return sources
    mark = " (in use)" if current == "auto" else ""
    print("auto: System default" + (f", now {default}" if default else "") + mark)
    for source in shown:
        mark = " (default)" if source["default"] else ""
        mark += " (in use)" if source["name"] == current else ""
        print(f"{source['name']}: {source['description']}{mark}")
        if source["detail"]:
            print(f"  {source['detail']}")
    return sources


async def pick_microphone(config, name=None):
    if name is None:
        sources = await choose_microphone(current=config.microphone)
        name = prompt("Microphone node name", config.microphone)
    else:
        sources = await microphones()
    if name != "auto" and all(name != source["name"] for source in sources):
        raise ValueError(f"Unknown PipeWire source {name!r}; run `voxmasq microphone list`")
    config.microphone = name


async def apply_config(
    config, path, *, backend_name=None, credentials=None, backend=True, restart=False
):
    """Hand the configuration to the running daemon, or save it. `backend` is false for
    changes that leave the backend alone, which need no check of its credentials, and
    `restart` has the daemon load the backend again even if its settings are the same."""
    # New files keep rejected changes from replacing a key used by the daemon.
    staged = []
    try:
        for name, secret in (credentials or {}).items():
            key_path = credential_path(name).with_name(f"{name}-{uuid.uuid4().hex}")
            atomic_write(key_path, secret + "\n")
            staged.append(key_path)
            config.backends.setdefault(name, {})["api_key_file"] = str(key_path)
        return await _apply_config(
            config,
            path,
            backend_name=backend_name,
            staged=staged,
            backend=backend,
            restart=restart,
        )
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


async def _apply_config(config, path, *, backend_name=None, staged, backend=True, restart=False):
    config.validate()
    request = {
        "command": "configure",
        "config": config.as_dict(),
        "config_path": str(path.resolve()),
        "restart": restart,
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
    if backend:
        BACKENDS[backend_name or config.backend].create(config).validate()
    save(config, path)
    print(f"Saved {path}")
    return 0


def show_settings(config, path, only=None):
    """Print the settings in use as TOML, marking the ones left at their default."""
    if only is None:
        print(f"# Settings in use, from {path}")
    current = None
    for table, key, value, default in config.effective():
        if only and table != only:
            continue
        if table != current:
            current = table
            print(f"\n[{table}]" if only is None else f"[{table}]")
        mark = " # default" if value == default else ""
        print(f"{key} = {tomlkit.item(value).as_string()}{mark}")


def show_correction(config, path):
    show_settings(config, path, only="correction")
    settings = config.corrector()
    if settings and BACKENDS[config.backend].one_pass:
        note("The dictation model handles correction. The engine above is for text-only commands.")
    elif settings and not shutil.which(settings["command"]):
        note(f"{settings['command']} is not on PATH; install it and log in, see docs/correction.md")


def describe(entry):
    """How an instruction is said and what it does, each in a few words."""
    said = ", ".join(json.dumps(phrase, ensure_ascii=False) for phrase in entry["say"])
    if said and entry["at"] == "end":
        said += " at the end"
    if entry["always"]:
        said = "always" + (f", or {said}" if said else "")
    does = ["discards the dictation"] if entry.get("discard") else []
    if entry.get("before"):
        does.append(f"before: {json.dumps(entry['before'], ensure_ascii=False)}")
    if entry.get("after"):
        does.append(f"after: {json.dumps(entry['after'], ensure_ascii=False)}")
    if "paste_shortcut" in entry and entry.get("insert", "paste") == "paste":
        does.append(f"pastes with {entry['paste_shortcut']}")
    elif "insert" in entry:
        does.append(
            {"paste": "pastes", "type": "types", "clipboard": "only copies"}[entry["insert"]]
        )
    if "paste_settle_ms" in entry:
        does.append(f"waits {entry['paste_settle_ms']} ms after pasting")
    if "down_ms" in entry or "pause_ms" in entry:
        timing = [f"holds keys {entry['down_ms']} ms"] if "down_ms" in entry else []
        timing += [f"{entry['pause_ms']} ms apart"] if "pause_ms" in entry else []
        does.append(", ".join(timing))
    if entry.get("terms"):
        does.append("terms: " + ", ".join(entry["terms"]))
    if "prompt" in entry:
        rule = " ".join(entry["prompt"].split())
        does.append("prompt: " + (rule if len(rule) <= 72 else rule[:71] + "…"))
    return said or "not spoken", ", ".join(does)


def list_instructions(config, path):
    file = path.parent / "instructions.toml"
    rows = [("NAME", "SAY", "DOES")]
    rows += [(name, *describe(entry)) for name, entry in config.catalog().items()]
    # The first columns fit their content, up to a limit; the last takes the rest.
    widths = [
        min(max(len(row[column]) for row in rows), limit) for column, limit in ((0, 32), (1, 44))
    ]
    for row in rows:
        cells = [
            text if len(text) <= size else text[: size - 1] + "…"
            for text, size in zip(row, widths, strict=False)
        ]
        print("  ".join(cell.ljust(size) for cell, size in zip(cells, widths, strict=True)), row[2])
    print()
    if file.is_file():
        print(f"Each is a [NAME] table in {file}")
    else:
        print(f"These ship with Voxmasq. {file} could not be created to hold your own.")
    print("Apply one without saying it: voxmasq start --with NAME")
    missing = [name for name in load_files(DEFAULT_INSTRUCTIONS) if name not in config.instructions]
    if missing:
        print(
            f"Shipped but not in your file: {', '.join(missing)}. "
            "Add them with `voxmasq instructions restore`."
        )


async def demo(config, args):
    config.output = "stdout"
    if args.seconds is not None and not 0 < args.seconds <= BACKENDS[config.backend].max_seconds:
        raise ValueError("--seconds must be greater than zero and at most 60")
    if args.fast and not args.sample:
        raise ValueError("--fast requires --sample")
    interactive = args.seconds is None and args.sample is None
    if interactive and not sys.stdin.isatty():
        raise ValueError("Use a terminal, --seconds, or --sample")
    from .vocabulary import load as load_vocabulary
    from .vocabulary import path_for

    if args.terms:
        (await asyncio.to_thread(load_vocabulary, path_for(args.config))).resolve(args.terms)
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
                vocab = await asyncio.to_thread(load_vocabulary, path_for(args.config))
                mappings = vocab.replacements
                terms = vocab.resolve(args.terms)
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
                await indicator.close(fade=True)
    return 0


async def correct(config, path, text, names=(), as_json=False, term_lists=()):
    result = await run_correction(config, path, text, names, term_lists)
    if as_json:
        print(json.dumps({key: value for key, value in result.items() if key != "protocol"}))
        return 1 if result["error"] else 0
    print(result["text"])
    report = {
        "engine": result["engine"],
        "model": result["model"],
        "warm_seconds": result["warm_seconds"],
        **result["metrics"],
        "instructions": result["instructions"],
        "delivery": result["delivery"],
    }
    note(json.dumps(report))
    return 1 if result["error"] else 0


async def check_correction(config, path, as_json=False):
    started = time.monotonic()
    try:
        result = await run_correction(config, path, CHECK_TEXT)
    except (ValueError, RuntimeError, OSError, client.Error):
        # A refused request has no report. Checks support disabled correction too.
        await asyncio.to_thread(
            firstrun.remember_check,
            path,
            config.value("correction", "engine"),
            configure.correction_model(config),
            False,
        )
        raise
    seconds = round(time.monotonic() - started, 3)
    await asyncio.to_thread(
        firstrun.remember_check, path, result["engine"], result["model"], not result["error"]
    )
    hint = engines.advice(result["engine"], result["error"]) if result["error"] else None
    if as_json:
        print(json.dumps({"ok": not result["error"], "seconds": seconds, "advice": hint, **result}))
    elif result["error"]:
        note(f"{result['engine']} {result['model']}: {result['error']}")
        if hint:
            note(hint)
    else:
        print(f"{result['engine']} {result['model']}: corrected in {seconds:.1f} s")
        print(f"  {CHECK_TEXT}\n  {result['text']}")
    return 1 if result["error"] else 0


async def list_models(config, engine=None, search=None, refresh=False, as_json=False):
    """Print the models an engine offers, the configured engine's by default."""
    configured = config.value("correction", "engine")
    engine = engine or configured
    ours = engine == configured
    command = (config.correction.get("command") or engine) if ours else engine
    current = config.correction.get("model") if ours else None
    listing = await engines.offered(engine, command, current, refresh)
    if search:
        # The configured model stays, also when the search does not match it.
        listing["models"] = [
            m
            for m in listing["models"]
            if m["id"] == current
            or engines.matches(search, m["id"], m["name"], m["provider"], m["detail"])
        ]
    if as_json:
        print(json.dumps(listing))
        return 1 if listing["error"] else 0
    in_use = configure.correction_model(config) if ours else None
    mark = " (in use)" if in_use == listing["default"] else ""
    print(f"default: {listing['default']}{mark}")
    group = None
    for model in listing["models"]:
        heading = model["provider"] or "Configured"
        if heading != group:
            group = heading
            print(f"\n{heading}")
        mark = " (in use)" if model["id"] == in_use else ""
        detail = model["detail"] if model["detail"] != model["id"] else ""
        print(f"  {model['id']}: {model['name']}{mark}" + (f"\n    {detail}" if detail else ""))
    if listing["note"]:
        note(listing["note"])
    if listing["error"]:
        note(listing["error"])
        note("Any model the engine accepts still works: voxmasq correction set --model ID")
    return 1 if listing["error"] else 0


def open_gui(args):
    """Replace this process with the settings app, which runs single-instance."""
    from .locations import executable, gui_command, gui_installed

    if not gui_installed():
        raise RuntimeError(
            "The settings app needs PyGObject, GTK 4, and libadwaita, which are not installed"
        )
    # The app runs with another interpreter under Nix; it installs the service and
    # the superkey for this voxmasq.
    if "VOXMASQ_EXECUTABLE" not in os.environ and (program := executable()):
        os.environ["VOXMASQ_EXECUTABLE"] = str(program)
    argv = [*gui_command(), "--config", str(args.config)]
    if args.setup:
        argv.append("--setup")
    os.execvp(argv[0], argv)


def refresh_push_to_talk():
    from . import keymasq

    words = {"updated": "Updated", "current": "Kept", "kept": "Kept your own"}
    for path, state in keymasq.refresh_superkeys():
        print(f"{words[state]} Keymasq superkey {path}")
    return 0


def remove_push_to_talk():
    from . import keymasq

    removed, kept = keymasq.remove_all()
    for path in removed:
        print(f"Removed {path}")
    for path in kept:
        print(f"Kept {path}, which was changed in Keymasq or is used by another profile")
    return 0


def show_push_to_talk(as_json):
    from . import keymasq

    found = keymasq.bindings()
    if as_json:
        print(
            json.dumps(
                {
                    "superkey": str(keymasq.superkey_path()),
                    "superkey_name": keymasq.superkey_name(),
                    "superkey_state": keymasq.superkey_state(),
                    "profile": str(keymasq.find_profile()),
                    "bindings": [
                        {
                            "profile": b.profile,
                            "path": b.path,
                            "hardware_id": b.input.hardware_id,
                            "button": b.input.button,
                            "label": b.input.title,
                            "enabled": b.enabled,
                            "every_app": b.permanent,
                            "managed": b.ours,
                        }
                        for b in found
                    ],
                }
            )
        )
        return 0
    if not found:
        print("No key is bound to the Voxmasq superkey; run `voxmasq push-to-talk set`")
        return 1
    for binding in found:
        where = "every app" if binding.permanent else "some apps"
        state = "" if binding.enabled else ", turned off"
        print(f"Hold {binding.input.title}: profile {binding.profile} ({where}{state})")
    return 0


async def press_input(config, timeout):
    """Wait for one input pressed on a device set up in Keymasq."""
    from . import keymasq

    note(
        "Press the key, mouse button, or controller button to hold while you speak. "
        "Only devices set up in Keymasq can be used. Ctrl+C cancels."
    )
    socket = config.keymasq_socket()
    try:
        async with asyncio.timeout(timeout):
            while True:
                try:
                    return await keymasq.capture(socket)
                except keymasq.NotConfigured as error:
                    note(f"{error}. Add it in Keymasq first, or press another.")
    except TimeoutError:
        raise RuntimeError(f"No key was pressed within {timeout:g} seconds") from None


async def set_push_to_talk(config, timeout):
    """Wait for a key press through Keymasq and bind it in the Voxmasq profile."""
    from . import keymasq

    target = await press_input(config, timeout)
    path = await asyncio.to_thread(keymasq.set_push_to_talk, target)
    print(f"Hold {target.title} to dictate; bound in {path}")
    return 0


async def setup_push_to_talk(config):
    """Install the superkey, then bind a key unless one is bound or Keymasq is missing."""
    from . import health, keymasq
    from .locations import executable

    path, created = await asyncio.to_thread(keymasq.install_superkey)
    print(f"{'Installed' if created else 'Kept existing superkey at'} {path}")
    if created and executable() is None:
        note(
            "The superkey runs voxmasq from PATH, where it is not installed yet; "
            "`nix run` installs nothing. Install Voxmasq before using the hotkey."
        )
    bound = await asyncio.to_thread(keymasq.bindings)
    report = await health.keymasq(config)
    if not report["reachable"]:
        note(
            "Keymasq is not running, and Voxmasq needs it to paste, type, and run the "
            "push-to-talk key. Get it from https://github.com/nyrda/keymasq"
            + ("." if bound else ", then run `voxmasq push-to-talk set`.")
        )
    elif not report["connected"]:
        note(f"{report['error']}; start keymasqd, the service Keymasq installs.")
    if bound:
        print(f"Push-to-talk: hold {bound[0].input.title} (profile {bound[0].profile})")
        return
    if not report["reachable"]:
        return
    try:
        await set_push_to_talk(config, 60)
    except (keymasq.Error, RuntimeError) as error:
        note(f"{error}. Run `voxmasq push-to-talk set` to try again.")


def edit_instruction(args):
    """`instructions set`, `remove`, and `rename`, which work on instructions.toml
    alone, also while it holds an error elsewhere."""
    from . import configure
    from .config import read_instructions, seed_instructions

    path = configure.instructions_path(args.config)
    if args.action == "remove":
        configure.remove_instruction(path, args.name)
        print(f"Removed [{args.name}] from {path}")
        warning = None
    elif args.action == "rename":
        seed_instructions(path)
        present = read_instructions(path)
        if args.old not in present:
            raise ValueError(f"No instruction named {args.old}")
        warning = configure.rename_instruction(path, args.old, args.new, present[args.old])
        print(f"Renamed [{args.old}] to [{args.new}] in {path}")
    else:
        seed_instructions(path)
        present = read_instructions(path)
        entry = configure.changed_instruction(
            present.get(args.name, {}),
            say=args.say,
            no_say=args.no_say,
            at=args.at,
            prompt=args.prompt,
            insert=args.insert,
            paste_shortcut=args.paste_shortcut,
            before=args.before,
            after=args.after,
            always=args.always,
            stream=args.stream,
            discard=args.discard,
            terms=args.terms,
            no_terms=args.no_terms,
        )
        configure.save_instruction(path, args.name, entry, base=present.get(args.name))
        print(f"Saved [{args.name}] in {path}")
        warning = None
    if warning:
        note(f"Its own key stays as it is: {warning}")
    return 0


async def instruction_key(config, args):
    """Create, bind, or remove the superkey that dictates with an instruction."""
    from . import configure, keymasq

    name = args.name
    if args.remove:
        if await asyncio.to_thread(keymasq.remove_instruction_key, name):
            print(f"Removed the {keymasq.instruction_superkey_name(name)} superkey")
        else:
            print(f"Voxmasq made no superkey for {name}")
        return 0
    configure.check_owns_keys(args.config)
    if name not in config.instructions:
        raise ValueError(f"No instruction named {name}; `voxmasq instructions list` shows them")
    slots = {}
    for value in args.value:
        slot, sep, text = value.partition("=")
        if not sep:
            raise ValueError(f"Write a value as SLOT=VALUE: {value}")
        slots[slot] = text
    _, correction = configure.instruction_choices(config, name, slots)
    target = await press_input(config, args.timeout) if args.press else None
    path = await asyncio.to_thread(keymasq.set_instruction_key, name, slots, target, correction)
    superkey = keymasq.instruction_superkey_name(name)
    if target is not None:
        print(f"Hold {target.title} to dictate with {name}; the {superkey} superkey is {path}")
    else:
        print(
            f"Wrote the {superkey} superkey to {path}; bind it to a key in Keymasq or with --press"
        )
    return 0


def show_instruction_keys():
    from . import keymasq

    keys = keymasq.instruction_keys()
    if not keys:
        return
    print("\nOwn keys in Keymasq:")
    for name, found in keys.items():
        for key in found:
            held = ", ".join(b.input.title for b in key.bindings if b.enabled) or "no key bound"
            values = "".join(f" {slot}={value}" for slot, value in key.slots.items())
            print(f"  {name}{values}: {held} (superkey {key.superkey})")


def show_output(config, path):
    print(f"# Output settings in use, from {path}")
    for table in ("keymasq", "overlay", "notifications"):
        print()
        show_settings(config, path, only=table)


async def setup_service():
    """Start the service when it does not run, as on Home."""
    from . import service

    try:
        await control({"command": "status"})
        return
    except client.ProtocolMismatch:
        daemon = "mismatch"
    except client.Error:
        daemon = "not_running"
    report, reached = await service.status()
    decision = firstrun.service(daemon, report, reached)
    if decision.state == "starting":
        return
    if decision.action == "install":
        await service.install()
    elif decision.action:
        await service.start(restart=decision.action == "restart")
    else:
        note("Start Voxmasq with `voxmasq service start`, or `voxmasq daemon` in a terminal.")


async def dispatch(args):
    # Controls work even if the startup config has become invalid.
    if args.command == "events":
        return await events(args.json)
    if args.command == "try":
        return await try_dictation(args.json, args.timeout)
    if args.command in {"start", "stop", "toggle", "cancel", "status", "shutdown"}:
        request = {
            # Status reports the daemon's health, which the settings app shows too.
            "command": "health" if args.command == "status" else args.command,
            "wait": getattr(args, "wait", False),
            "timeout": getattr(args, "timeout", 30),
        }
        if getattr(args, "chosen", None):
            request["with"] = args.chosen
        if getattr(args, "terms", None):
            request["terms"] = args.terms
        if getattr(args, "correction", None) is not None:
            request["correction"] = args.correction
        return result(await control(request), args.json)
    if args.command == "service":
        from . import service

        if args.action == "install":
            await service.install(args.force)
        elif args.action == "start":
            await service.start(restart=args.restart)
        elif args.action == "uninstall":
            await service.uninstall()
        else:
            report, reached = await service.status()
            print(json.dumps(report, indent=2))
            return 0 if reached else 1
        return 0
    if args.command == "gui":
        return open_gui(args)
    if args.command == "push-to-talk" and args.action == "show":
        return show_push_to_talk(args.json)
    if args.command == "push-to-talk" and args.action == "refresh":
        return refresh_push_to_talk()
    if args.command == "push-to-talk" and args.action == "remove":
        return remove_push_to_talk()
    if args.command == "vocabulary":
        from .vocabulary_cli import dispatch as vocabulary_dispatch

        return await vocabulary_dispatch(args)
    if args.command == "model" and args.action != "use":
        from .model_cli import dispatch as model_dispatch

        # Downloads work even if the configuration has become invalid.
        try:
            config = load(args.config)
        except (OSError, ValueError, TypeError):
            config = None
        return await model_dispatch(args, config)
    if args.command == "instructions" and args.action in {"set", "remove", "rename"}:
        return edit_instruction(args)
    if args.command == "instructions" and args.action == "restore":
        # Before the configuration is read, which a broken instruction file fails.
        names = restore_instructions(args.config.parent / "instructions.toml", args.names)
        print(
            f"Restored {', '.join(names)}"
            if names
            else "Nothing to restore: every shipped instruction is in your file"
        )
        return 0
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
        from .locations import overlay

        path = overlay()
        if not path:
            raise RuntimeError("voxmasq-overlay is not installed")
        # The preview uses the configured placement even while the overlay is off.
        argv = [path, "--demo", "--position", config.value("overlay", "position")]
        argv += ["--margin", str(config.value("overlay", "margin"))]
        if args.state:
            argv += ["--demo-state", args.state]
        from .process import host_environment

        os.execvpe(path, argv, host_environment())
    if args.command == "correct":
        return await correct(config, args.config, args.text, args.chosen, args.json, args.terms)
    if args.command == "push-to-talk":
        return await set_push_to_talk(config, args.timeout)
    if args.command == "settings":
        show_settings(config, args.config)
        return 0
    if args.command == "instructions" and args.action == "key":
        return await instruction_key(config, args)
    if args.command == "instructions":
        list_instructions(config, args.config)
        show_instruction_keys()
        return 0
    if args.command == "output":
        if args.action == "set":
            from .configure import set_output

            set_output(
                config,
                insert=args.insert,
                paste_shortcut=args.paste_shortcut,
                trailing_space=args.trailing_space,
                overlay=args.overlay,
                overlay_position=args.overlay_position,
                notifications=args.notifications,
            )
            code = await apply_config(config, args.config, backend=False)
            if code:
                return code
        show_output(config, args.config)
        return 0
    if args.command == "correction":
        if args.action == "show":
            show_correction(config, args.config)
            return 0
        if args.action == "check":
            return await check_correction(config, args.config, args.json)
        if args.action == "models":
            return await list_models(config, args.engine, args.search, args.refresh, args.json)
        if args.action == "set":
            timeout = args.timeout
            if timeout not in (None, "default"):
                if not timeout.isdecimal():
                    raise ValueError("--timeout takes whole seconds or default")
                timeout = int(timeout)
            set_correction(
                config,
                engine=args.engine,
                model=args.model,
                reasoning=args.reasoning,
                speed=args.speed,
                timeout_seconds=timeout,
                command=args.program,
            )
        else:
            set_correction(config, enabled=args.action == "on")
        code = await apply_config(config, args.config, backend=False)
        if code == 0:
            show_correction(config, args.config)
        return code
    if args.command in {"daemon", "demo"}:
        overrides = {
            key: getattr(args, key)
            for key in ("backend", "microphone", "output")
            if getattr(args, key, None) is not None
        }
        for key, value in overrides.items():
            setattr(config, key, value)
        config.validate()
        if args.command == "daemon":
            await Daemon(config, args.config, overrides).run()
            return 0
        if getattr(args, "no_correction", False):
            config.correction = {**config.correction, "enabled": False}
        return await demo(config, args)
    if args.command == "backend":
        if args.action == "list":
            list_backends(config, args.json)
            return 0
        if args.action == "models":
            return await list_backend_models(config, args.name, args.json)
        if args.action == "remove-key":
            await asyncio.to_thread(configure.remove_key, args.config, args.name, args.force)
            spec = BACKENDS[args.name]
            print(f"{spec.provider} key removed")
            if spec.api_key_env and os.environ.get(spec.api_key_env):
                print(f"{spec.api_key_env} in the environment still gives {spec.provider} a key")
            return 0
        if args.action == "set":
            config.backend = args.name
        else:
            credentials = configure_fields(config, args.name, args.set)
            if not credentials and not args.set and BACKENDS[args.name].key_url:
                print(f"Get a key at {BACKENDS[args.name].key_url}")
            await check_online(config, args.name, credentials)
            return await apply_config(
                config, args.config, backend_name=args.name, credentials=credentials
            )
        # Selecting a backend loads it again, also when it is already selected.
        return await apply_config(config, args.config, restart=True)
    if args.command == "model":
        choice = next(choice for choice in models.CHOICES if choice.id == args.setup)
        await use_setup(config, choice)
        return await apply_config(config, args.config, restart=True)
    if args.command == "microphone":
        if args.action == "list":
            await choose_microphone(args.json, config.microphone)
            return 0
        if args.action == "level":
            return await show_level(args.name or config.microphone, args.seconds)
        await pick_microphone(config, args.name)
        return await apply_config(config, args.config)
    if args.command == "setup":
        for name, spec in BACKENDS.items():
            print(f"{name}: {spec.description}")
        config.backend = prompt("Backend", config.backend)
        config.validate()
        if config.backend == "qwen-local":
            await use_setup(config, await choose_setup(config))
            credentials = {}
        else:
            if BACKENDS[config.backend].key_url:
                print(f"Get a key at {BACKENDS[config.backend].key_url}")
            credentials = configure_fields(config, config.backend)
            await check_online(config, config.backend, credentials)
        await pick_microphone(config)
        if BACKENDS[config.backend].one_pass:
            print("The model returns text at stop. Correction also applies spoken instructions.")
            mode = prompt("Correction (on/off)", "on" if config.corrector() else "off")
            if mode not in ("on", "off"):
                raise ValueError("Correction must be on or off")
            set_correction(config, enabled=mode == "on")
        else:
            installed = [name for name in ENGINES if shutil.which(name)]
            print(
                "The correction pass fixes misheard words through pi, claude, or codex, "
                f"logged in; off types live instead. Installed: {', '.join(installed) or 'none'}"
            )
            current = config.value("correction", "engine") if config.corrector() else "off"
            engine = prompt("Correction engine", current)
            if engine not in {*ENGINES, "off"}:
                raise ValueError("Correction engine must be pi, claude, codex, or off")
            if engine == "off":
                set_correction(config, enabled=False)
            else:
                set_correction(config, engine=engine, enabled=True)
        code = await apply_config(config, args.config, credentials=credentials, restart=True)
        if code == 0:
            await setup_push_to_talk(config)
            await setup_service()
        return code
    if args.command == "doctor":
        from .locations import tool

        checks = {name: shutil.which(tool(name)) for name in ("pw-record", "pw-dump")}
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
        # qwen-local's check reports the device and model it would load.
        details = {}
        if hasattr(backend, "check"):
            try:
                details = await backend.check() or {}
                checks["model"] = True
            except Exception as exc:
                checks["model"] = False
                error = str(exc)
                note(error)
        from . import health

        settings = config.corrector()
        if settings:
            engine = health.correction(config)
            checks["correction"] = engine["found"]
            error = error or engine["error"]
        if settings and config.output == "keymasq":
            # Only the paste path uses the clipboard; live typing does not.
            checks["wl-copy"] = shutil.which(tool("wl-copy")) is not None
        if config.indicator():
            from .locations import overlay

            path = overlay()
            checks["overlay"] = bool(path and shutil.which(path))
        # Clipboard-only delivery works without a Keymasq session.
        if health.keymasq_needed(config):
            keymasq = await health.keymasq(config)
            checks["keymasq"] = keymasq["connected"]
            if keymasq["error"]:
                error = error or keymasq["error"]
                note(keymasq["error"])
        report = {"backend": config.backend, **details, "checks": checks}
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
