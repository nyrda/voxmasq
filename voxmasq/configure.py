"""Configuration changes that the settings app makes, and the CLI shares.

Each change reads `config.toml`, changes what it must, and saves it through
`config.save`, which validates first and keeps the file's comments. A running
daemon notices the saved file and applies it, so nothing here needs the daemon.
The functions block on file IO; the settings app runs them in a thread.
"""

import os
import re
import uuid
from importlib import import_module
from pathlib import Path

from . import models
from .backends import BACKENDS
from .config import api_key, atomic_write, credential_path, load, save


def hosted():
    """The hosted backends, which need a key."""
    return [name for name, spec in BACKENDS.items() if spec.provider]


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
