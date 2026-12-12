"""Configuration changes that the settings app makes, and the CLI shares.

Each change reads `config.toml`, changes what it must, and saves it through
`config.save`, which validates first and keeps the file's comments. A running
daemon notices the saved file and applies it, so nothing here needs the daemon.
The functions block on file IO; the settings app runs them in a thread.

Instructions are edited in `instructions.toml` one table at a time, through
tomlkit and under a lock, after the checks the daemon runs on the whole file; the
result is read back and compared before it replaces the file.
"""

import contextlib
import fcntl
import os
import re
import uuid
from importlib import import_module
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError

from . import models
from .backends import BACKENDS
from .config import (
    DEFAULTS,
    ENGINES,
    Config,
    _add,
    _merge,
    api_key,
    atomic_write,
    config_path,
    credential_path,
    load,
    save,
    seed_instructions,
)


def hosted():
    """Hosted backends that take an API key."""
    return [name for name, spec in BACKENDS.items() if spec.api_key_env]


def clean_key(key):
    """A pasted key without surrounding whitespace, or ValueError."""
    key = key.strip()
    if not key or any(c.isspace() for c in key):
        raise ValueError("The key is empty or contains spaces")
    return key


def has_key(config, backend):
    """Whether `backend` has a key it can use: its environment variable or a
    private credentials file."""
    try:
        api_key(config.options(backend), backend)
    except (OSError, ValueError):
        return False
    return True


def options_for(config, backend, changes):
    """`backend`'s settings with `changes`, without the values left at their default
    and without an `api_key_file` of its own, so the key at `credential_path` is used."""
    fields = BACKENDS[backend].fields
    table = {**config.backends.get(backend, {}), **changes}
    table.pop("api_key_file", None)
    return {key: value for key, value in table.items() if value != fields[key].default}


async def check_key(config, backend, key, changes=None):
    """Open a session with `key` and `changes` to the backend's settings, before
    anything is saved. Raises ValueError for a malformed key and RuntimeError when
    the provider refuses it or cannot be reached."""
    key = clean_key(key)
    options = {**config.options(backend), **(changes or {}), "api_key": key}
    adapter = import_module(BACKENDS[backend].module).Backend(options)
    await adapter.check_key()
    return key


def save_key(path, backend, key, changes=None, select=True):
    """Store a checked key privately in `credentials/BACKEND`, apply `changes` to the
    backend's settings, and select it unless `select` is false."""
    key = clean_key(key)
    config = load(path)
    previous = config.backends.get(backend, {}).get("api_key_file")
    table = options_for(config, backend, changes or {})
    if table:
        config.backends[backend] = table
    else:
        config.backends.pop(backend, None)
    if select:
        config.backend = backend
    config.validate()
    # Staged under a hidden name first, so a configuration that cannot be saved
    # leaves the key in use as it was. The folder and the file are private.
    default = credential_path(backend)
    staged = default.with_name(f".{backend}.{uuid.uuid4().hex}")
    atomic_write(staged, key + "\n", mode=0o600)
    try:
        save(config, path)
        os.replace(staged, default)
    finally:
        staged.unlink(missing_ok=True)
    # The key file `backend configure` staged, named BACKEND-UUID, is no longer used.
    if previous:
        old = Path(previous).expanduser()
        if old.parent == default.parent and re.fullmatch(
            rf"{re.escape(backend)}-[0-9a-f]{{32}}", old.name
        ):
            old.unlink(missing_ok=True)
    return config


def remove_key(path, backend, force=False):
    """Delete the key Voxmasq saved for `backend`: `credentials/BACKEND` and a key file
    `backend configure` staged there, and the `api_key_file` that names it. Refuses
    the backend in use unless `force`, since it then has no key, and a key read from
    a file of the user's own or only from the environment, which Voxmasq did not
    write. A key in the environment, which overrides the file, stays."""
    spec = BACKENDS[backend]
    if not spec.api_key_env:
        raise ValueError(f"{backend} uses no key")
    config = load(path)
    default = credential_path(backend)
    table = config.backends.get(backend, {})
    configured = table.get("api_key_file")
    files = [default]
    if configured:
        own = Path(configured).expanduser()
        if own != default and not (
            own.parent == default.parent
            and re.fullmatch(rf"{re.escape(backend)}-[0-9a-f]{{32}}", own.name)
        ):
            raise ValueError(
                f"{spec.provider}'s key is read from {own}, which Voxmasq did not write. "
                f"Delete it or remove api_key_file from [backends.{backend}] yourself"
            )
        files.append(own)
    environment = bool(spec.api_key_env and os.environ.get(spec.api_key_env))
    if not any(file.exists() for file in files):
        if environment:
            raise ValueError(
                f"{spec.provider}'s key comes from {spec.api_key_env} in the environment. "
                "Unset it there"
            )
        raise ValueError(f"No key is saved for {spec.provider}")
    # The daemon may not have the environment this runs in, so a key there does
    # not make removing the saved one safe.
    if config.backend == backend and not force:
        raise ValueError(
            f"Voxmasq transcribes with {spec.provider} now, which would stop working. "
            "Choose another backend first, or remove the key with --force"
        )
    if configured:
        table = {key: value for key, value in table.items() if key != "api_key_file"}
        if table:
            config.backends[backend] = table
        else:
            config.backends.pop(backend, None)
        save(config, path)
    for file in files:
        file.unlink(missing_ok=True)
    return config


def change_backend(path, backend, **changes):
    """Change `backend`'s settings, such as Vercel's `model`, leaving out a changed
    one at its default, as `voxmasq backend configure --set` does without a key.
    The settings it does not change stay as they are written."""
    fields = BACKENDS[backend].fields
    config = load(path)
    table = {**config.backends.get(backend, {}), **changes}
    table = {
        key: value
        for key, value in table.items()
        if key not in changes or value != fields[key].default
    }
    if table:
        config.backends[backend] = table
    else:
        config.backends.pop(backend, None)
    save(config, path)
    return config


def select_backend(path, backend):
    """Select `backend`, as `voxmasq backend set` does."""
    config = load(path)
    config.backend = backend
    save(config, path)
    return config


def select_choice(path, choice):
    """Select qwen-local with one of `models.CHOICES`, as `voxmasq model use` does once
    the model is installed."""
    config = load(path)
    config.backend = "qwen-local"
    config.backends["qwen-local"] = {**config.backends.get("qwen-local", {}), **choice.settings}
    save(config, path)
    return config


def choice_by_id(name):
    for choice in models.CHOICES:
        if choice.id == name:
            return choice
    raise ValueError(f"Setup must be one of {', '.join(c.id for c in models.CHOICES)}")


def set_microphone(path, name):
    """Select a PipeWire source by node name, or `auto` for the default."""
    config = load(path)
    config.microphone = name
    save(config, path)
    return config


# Correction


def set_correction(config, **changes):
    """Change correction settings; None leaves one as it is and `default` resets it."""
    table = dict(config.correction)
    engine = changes.pop("engine", None)
    if engine and engine != config.value("correction", "engine"):
        # Models, reasoning levels, and executables belong to their engine.
        for key in ("model", "reasoning", "command"):
            table.pop(key, None)
        table["engine"] = engine
    for key, value in changes.items():
        if value == "default":
            table.pop(key, None)
        elif value is not None:
            table[key] = value
    config.correction = table
    config.validate()
    return config


def change_correction(path, **changes):
    """`set_correction` on config.toml, as `voxmasq correction set` does."""
    config = load(path)
    set_correction(config, **changes)
    save(config, path)
    return config


def correction_model(config):
    """The model correction uses: the configured one, or the engine's default."""
    engine = config.value("correction", "engine")
    return config.correction.get("model") or ENGINES[engine][0]


def speed_applies(engine, model):
    """Whether `speed` reaches the provider: Codex, and pi with OpenAI's providers.
    Claude Code and other providers ignore it."""
    if engine == "codex":
        return True
    return engine == "pi" and model.partition("/")[0] in {"openai", "openai-codex"}


# Output: delivery, the overlay, and notifications

# Each option as (table, key).
OUTPUT = {
    "insert": ("keymasq", "insert"),
    "paste_shortcut": ("keymasq", "paste_shortcut"),
    "trailing_space": ("keymasq", "trailing_space"),
    "overlay": ("overlay", "enabled"),
    "overlay_position": ("overlay", "position"),
    "notifications": ("notifications", "enabled"),
}


def set_output(config, **changes):
    """Change output settings; None leaves one as it is and `default` resets it. A
    value equal to its default is written only where the file already has the key."""
    for option, value in changes.items():
        if value is None:
            continue
        table, key = OUTPUT[option]
        values = dict(getattr(config, table))
        if value == "default":
            values.pop(key, None)
        elif key in values or value != DEFAULTS[table][key]:
            values[key] = value
        setattr(config, table, values)
    config.validate()
    return config


def change_output(path, **changes):
    """`set_output` on config.toml, as `voxmasq output set` does."""
    config = load(path)
    set_output(config, **changes)
    save(config, path)
    return config


# Key names as GTK gives them, in the names Keymasq's shortcuts take.
KEY_NAMES = {
    "return": "enter",
    "kp_enter": "enter",
    "escape": "esc",
    "prior": "pageup",
    "page_up": "pageup",
    "next": "pagedown",
    "page_down": "pagedown",
    "iso_left_tab": "tab",
    "kp_insert": "insert",
    "kp_delete": "delete",
}
MODIFIERS = ("ctrl", "shift", "alt", "super")


def shortcut_text(modifiers, key):
    """A pressed shortcut as Keymasq writes it, such as shift+insert, or None while
    only modifiers are held or none is."""
    key = key.lower()
    key = KEY_NAMES.get(key, key)
    if not modifiers or re.fullmatch(r"(shift|control|alt|super|meta|hyper|iso_level\d)_?\w*", key):
        return None
    return "+".join([m for m in MODIFIERS if m in modifiers] + [key])


# Instructions, edited in instructions.toml through tomlkit


def instructions_path(config_path):
    return Path(config_path).parent / "instructions.toml"


@contextlib.contextmanager
def _locked(path):
    """One change of `path` at a time, also across processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f"{path}.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _parse(path):
    try:
        return tomlkit.parse(path.read_text())
    except FileNotFoundError:
        return tomlkit.document()
    except TOMLKitError as error:
        raise ValueError(
            f"{path.name} is not valid TOML, so nothing was changed: {error}"
        ) from error


def with_instruction(instructions, name, entry, old=None):
    """The instructions with `entry` saved as `name` in place of `old`, or of `name`,
    where it stood, after the checks the daemon runs. Raises ValueError."""
    current = old or name
    if name != current and name in instructions:
        raise ValueError(f"An instruction named {name} exists already")
    result = {}
    for key, value in instructions.items():
        result[name if key == current else key] = entry if key == current else value
    result.setdefault(name, entry)
    Config(instructions=result).validate_instructions()
    return result


# A top-level table's header line, as [name] or ["name"], with an optional comment.
HEADER = r"""^[ \t]*\[[ \t]*(?:{name}|"{name}"|'{name}')[ \t]*\][ \t]*(?:#.*)?$"""
ANY_HEADER = re.compile(r"^[ \t]*\[", re.MULTILINE)


def _header(text, name):
    found = list(re.finditer(HEADER.format(name=re.escape(name)), text, re.MULTILINE))
    return found[0] if len(found) == 1 else None


def _checked(text, expected, path):
    """`text` if it reads back as `expected`, in that order; otherwise ValueError."""
    try:
        values = tomlkit.parse(text).unwrap()
    except TOMLKitError:
        values = None
    if values != expected or list(values) != list(expected):
        raise ValueError(f"{path.name} is laid out in a way Voxmasq cannot edit; edit it by hand")
    return text


def _renamed(text, old, new):
    match = _header(text, old)
    if match is None:
        return None
    line = match.group()
    start = line.index("[")
    end = line.index("]", start) + 1
    return text[: match.start() + start] + f"[{new}]" + text[match.start() + end :]


# The table was not read before the change, so any content is overwritten.
UNREAD = object()


def save_instruction(path, name, entry, *, old=None, base=UNREAD):
    """Save one instruction to instructions.toml: in place of `old` when renaming, or
    of `name`, or added at the end. The rest of the file keeps its comments and layout,
    and fields the entry leaves out are removed from its table. `base` is the table as
    the caller read it, None when it was absent; when the file holds another, it
    changed meanwhile, and nothing is written. Nothing is written either when the
    instructions would not be valid."""
    path = Path(path)
    with _locked(path):
        seed_instructions(path)
        document = _parse(path)
        present = document.unwrap()
        current = old or name
        if base is None and current in present:
            raise ValueError(f"An instruction named {current} exists already")
        if base is not UNREAD and present.get(current) != base:
            raise ValueError(
                f"[{current}] changed in {path.name} since it was read; look at it again"
            )
        if old and old not in present:
            raise ValueError(f"No instruction named {old}")
        expected = with_instruction(present, name, entry, old)
        if current in document:
            _merge(document[current], entry)
        else:
            _add(document, name, entry)
        text = tomlkit.dumps(document)
        if name != current:
            text = _renamed(text, current, name)
            if text is None:
                raise ValueError(f"Rename [{current}] in {path.name} by hand")
        atomic_write(path, _checked(text, expected, path))
    return expected


def _without(text, name):
    """The text without the table `name` and the comment right above its header. The
    blank lines and comments that end it lead into the next table, so they stay."""
    match = _header(text, name)
    if match is None:
        return None
    # Lines before the header, without the empty rest of the line it starts.
    head = text[: match.start()].split("\n")[:-1]
    while head and head[-1].lstrip().startswith("#"):
        head.pop()
    after = ANY_HEADER.search(text, match.end())
    stop = after.start() if after else len(text)
    # The header's line ends the first element; the last is the next header's start.
    body = text[match.end() : stop].split("\n")
    keep = len(body) - 1
    while keep > 1 and (not body[keep - 1].strip() or body[keep - 1].lstrip().startswith("#")):
        keep -= 1
    tail = "\n".join(body[keep:])
    if not head or not head[-1].strip():
        # One blank line between the paragraphs is enough.
        tail = tail.lstrip("\n")
    before = "\n".join(head) + "\n" if head else ""
    if after is None:
        # The file ends after the values before it, without blank lines.
        rest = (before + tail).rstrip("\n")
        return rest + "\n" if rest else ""
    return before + tail + text[stop:]


def delete_instruction(path, name, *, base=UNREAD):
    """Remove one instruction from instructions.toml, with the comment above it. It
    stays removed, as when the table is deleted by hand."""
    path = Path(path)
    with _locked(path):
        document = _parse(path)
        present = document.unwrap()
        if name not in present:
            raise ValueError(f"No instruction named {name}")
        if base is not UNREAD and present[name] != base:
            raise ValueError(f"[{name}] changed in {path.name} since it was read; look at it again")
        expected = {key: value for key, value in present.items() if key != name}
        # As the daemon checks the file, which keeps the instructions in use otherwise.
        Config(instructions=expected).validate_instructions()
        text = tomlkit.dumps(document)
        removed = _without(text, name)
        if removed is None:
            del document[name]
            removed = tomlkit.dumps(document)
        atomic_write(path, _checked(removed, expected, path))
    return expected


def changed_instruction(entry, **changes):
    """`entry` with the changes `instructions set` takes. None leaves a field as it
    is; an empty text, `default`, or the default value removes it, so the table holds
    only what was chosen."""
    entry = dict(entry)
    say = changes.pop("say", None)
    if changes.pop("no_say", False):
        entry.pop("say", None)
    elif say is not None:
        entry["say"] = list(say)
    terms = changes.pop("terms", None)
    if changes.pop("no_terms", False):
        entry.pop("terms", None)
    elif terms is not None:
        unique = list(dict.fromkeys(terms))
        if unique:
            entry["terms"] = unique
        else:
            entry.pop("terms", None)
    defaults = {"at": "start", "always": False, "stream": True, "discard": False}
    for key, value in changes.items():
        if value is None:
            continue
        if value in ("", "default") or (value == defaults.get(key) and key not in entry):
            entry.pop(key, None)
        else:
            entry[key] = value
        # Unset flags say nothing; at stays as written only while it is chosen.
        if key in ("always", "discard") and value is False:
            entry.pop(key, None)
        if key == "stream" and value is True:
            entry.pop(key, None)
    return entry


def instruction_choices(config, name, slots):
    """The `--with` values that choose instruction `name` with its slot values, after
    the checks `voxmasq start --with` runs, and whether the dictation needs the
    correction pass turned on: a prompt does, and so does pasting or only copying,
    which live typing cannot. Raises ValueError."""
    from .keymasq import choice_arguments

    chosen = choice_arguments(name, slots)[1::2]
    config.choose(chosen, correction=True)
    try:
        config.choose(chosen, correction=False)
    except ValueError:
        return chosen, True
    return chosen, False


def check_owns_keys(path):
    """Refuse to write an own key from a configuration other than the default one,
    which own keys dictate with. Raises ValueError."""
    if not owns_keys(path):
        raise ValueError(
            "Own keys dictate with the default configuration; set them up without --config"
        )


def owns_keys(path):
    """Whether instructions.toml at `path` is the one own keys dictate with: they run
    `voxmasq start` without `--config`, so they belong to the default configuration."""
    with contextlib.suppress(OSError, RuntimeError):
        return Path(path).parent.resolve() == config_path().parent.resolve()
    return False


def rename_instruction(path, old, new, entry, base=UNREAD):
    """Save instruction `old` as `new` with `entry`, and its own key with it. Returns
    a note when the key could not follow."""
    from . import keymasq

    save_instruction(path, new, entry, old=old, base=base)
    if not owns_keys(path):
        return None
    try:
        keymasq.rename_instruction_key(old, new)
    except (keymasq.Error, OSError) as error:
        return str(error)
    return None


def remove_instruction(path, name, base=UNREAD):
    """Delete instruction `name` and the own key Voxmasq made for it. Refuses, before
    anything changes, when a profile of the user's runs that key, since the button
    would then dictate with an instruction that is gone."""
    from . import keymasq

    keys = owns_keys(path)
    if keys:
        keymasq.check_removable(name)
    delete_instruction(path, name, base=base)
    if keys:
        keymasq.remove_instruction_key(name)
