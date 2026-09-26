import os
import stat
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import tomli_w

from .backends import BACKENDS


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "voxmasq"


def config_path():
    return config_dir() / "config.toml"


def runtime_dir():
    value = os.environ.get("XDG_RUNTIME_DIR")
    if not value:
        raise RuntimeError("XDG_RUNTIME_DIR is missing; run in your desktop user session")
    return Path(value) / "voxmasq"


def credential_path(backend="voxtral-api"):
    return config_dir() / "credentials" / backend


def atomic_write(path, text, mode=0o600):
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as target:
            target.write(text)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def api_key(options, backend="voxtral-api"):
    key = os.environ.get(BACKENDS[backend].api_key_env, "").strip()
    if not key:
        path = Path(options["api_key_file"]).expanduser()
        try:
            with path.open() as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                    raise ValueError(f"Credentials must be a private file: chmod 600 {path}")
                key = source.read().strip()
        except FileNotFoundError:
            raise ValueError(
                f"Run `voxmasq backend configure {backend}` to set your API key"
            ) from None
    if not key or any(c.isspace() for c in key):
        raise ValueError("API key is empty or contains whitespace")
    return key


ENGINES = {
    # Default model and reasoning level for each correction engine.
    "pi": ("openai-codex/gpt-6-sol", "off", ("off", "minimal", "low", "medium", "high")),
    "claude": ("claude-opus-5-5", "low", ("low", "medium", "high", "max")),
}
OVERLAY_STYLES = ("pill", "wave", "orb", "caption")
KEYMASQ_FIELDS = {
    "ordered": bool,
    "down_ms": int,
    "pause_ms": int,
    "session_socket": str,
    "trailing_space": bool,
    "insert": str,
    "paste_shortcut": str,
}
CORRECTION_FIELDS = {
    "enabled": bool,
    "engine": str,
    "command": str,
    "model": str,
    "reasoning": str,
    "fast": bool,
    "terms": list,
    "timeout_seconds": int,
    "batch_seconds": int,
}
OVERLAY_FIELDS = {"enabled": bool, "style": str, "position": str, "margin": int}


def check_table(name, table, fields):
    if not isinstance(table, dict):
        raise ValueError(f"{name} must be a configuration table")
    for key, value in table.items():
        if key not in fields or type(value) is not fields[key]:
            raise ValueError(f"Invalid {name} setting: {key}")
        if type(value) is int and value < 0:
            raise ValueError(f"{name}.{key} cannot be negative")


@dataclass
class Config:
    backend: str = field(
        default_factory=lambda: os.environ.get("VOXMASQ_DEFAULT_BACKEND", "voxtral-local")
    )
    microphone: str = "auto"
    output: str = "keymasq"
    backends: dict = field(default_factory=dict)
    keymasq: dict = field(default_factory=dict)
    notifications: dict = field(default_factory=dict)
    correction: dict = field(default_factory=dict)
    overlay: dict = field(default_factory=dict)

    def options(self, name=None):
        name = name or self.backend
        result = {key: value.default for key, value in BACKENDS[name].fields.items()}
        result.update(self.backends.get(name, {}))
        for key, definition in BACKENDS[name].fields.items():
            if definition.secret and not result[key]:
                result[key] = str(credential_path(name))
        return result

    @property
    def ordered(self):
        return self.keymasq.get("ordered", True)

    @property
    def down_ms(self):
        return self.keymasq.get("down_ms", 2)

    @property
    def pause_ms(self):
        return self.keymasq.get("pause_ms", 2)

    @property
    def insert(self):
        return self.keymasq.get("insert", "paste")

    @property
    def paste_shortcut(self):
        return self.keymasq.get("paste_shortcut", "shift+insert")

    def corrector(self):
        """Effective correction settings, or None when disabled."""
        if not self.correction.get("enabled", True):
            return None
        engine = self.correction.get("engine", "pi")
        model, reasoning, _ = ENGINES[engine]
        return {
            "engine": engine,
            "command": self.correction.get("command") or engine,
            "model": self.correction.get("model") or model,
            "reasoning": self.correction.get("reasoning") or reasoning,
            "fast": self.correction.get("fast", True),
            "terms": list(self.correction.get("terms", [])),
            "timeout_seconds": self.correction.get("timeout_seconds", 20),
            "batch_seconds": self.correction.get("batch_seconds", 30),
        }

    def indicator(self):
        """Effective overlay settings, or None when disabled."""
        if not self.overlay.get("enabled", True):
            return None
        return {
            "style": self.overlay.get("style", "pill"),
            "position": self.overlay.get("position", "bottom"),
            "margin": self.overlay.get("margin", 48),
        }

    def keymasq_socket(self):
        return Path(
            self.keymasq.get("session_socket") or runtime_dir().parent / "keymasq/session.sock"
        )

    def validate(self):
        if self.backend not in BACKENDS:
            raise ValueError(f"Unknown backend: {self.backend}")
        if not isinstance(self.microphone, str) or not self.microphone:
            raise ValueError("microphone must be a PipeWire source name or auto")
        if self.output not in {"keymasq", "stdout"}:
            raise ValueError("output must be keymasq or stdout")
        if not isinstance(self.backends, dict):
            raise ValueError("backends must be a configuration table")
        if not isinstance(self.notifications, dict):
            raise ValueError("notifications must be a configuration table")
        for key, value in self.notifications.items():
            if key != "enabled" or type(value) is not bool:
                raise ValueError(f"Invalid notification setting: {key}")
        for name, options in self.backends.items():
            if name not in BACKENDS or not isinstance(options, dict):
                raise ValueError(f"Unknown backend configuration: {name}")
            fields = BACKENDS[name].fields
            for key, value in options.items():
                if key not in fields:
                    raise ValueError(f"Unknown setting: backends.{name}.{key}")
                f = fields[key]
                if type(value) is not type(f.default) or (f.choices and value not in f.choices):
                    raise ValueError(f"Invalid value: backends.{name}.{key}")
                if type(value) is int and value < f.minimum:
                    raise ValueError(f"{key} must be at least {f.minimum}")
        check_table("keymasq", self.keymasq, KEYMASQ_FIELDS)
        if self.insert not in {"paste", "type"}:
            raise ValueError("keymasq.insert must be paste or type")
        if not self.paste_shortcut or any(c in self.paste_shortcut for c in "<> "):
            raise ValueError("keymasq.paste_shortcut must look like shift+insert")
        check_table("correction", self.correction, CORRECTION_FIELDS)
        engine = self.correction.get("engine", "pi")
        if engine not in ENGINES:
            raise ValueError("correction.engine must be pi or claude")
        reasoning = self.correction.get("reasoning")
        if reasoning and reasoning not in ENGINES[engine][2]:
            raise ValueError(
                f"correction.reasoning for {engine} must be one of {', '.join(ENGINES[engine][2])}"
            )
        terms = self.correction.get("terms", [])
        if len(terms) > 256 or not all(
            isinstance(t, str) and 0 < len(t.strip()) <= 100 for t in terms
        ):
            raise ValueError("correction.terms must be at most 256 non-empty strings")
        if not 1 <= self.correction.get("timeout_seconds", 20) <= 300:
            raise ValueError("correction.timeout_seconds must be between 1 and 300")
        check_table("overlay", self.overlay, OVERLAY_FIELDS)
        if self.overlay.get("style", "pill") not in OVERLAY_STYLES:
            raise ValueError(f"overlay.style must be one of {', '.join(OVERLAY_STYLES)}")
        if self.overlay.get("position", "bottom") not in {"top", "bottom"}:
            raise ValueError("overlay.position must be top or bottom")
        return self

    def as_dict(self):
        return {
            "backend": self.backend,
            "microphone": self.microphone,
            "output": self.output,
            "backends": self.backends,
            "keymasq": self.keymasq,
            "notifications": self.notifications,
            "correction": self.correction,
            "overlay": self.overlay,
        }


def load(path=None):
    path = path or config_path()
    if not path.exists():
        return Config().validate()
    try:
        with path.open("rb") as source:
            return Config(**tomllib.load(source)).validate()
    except TypeError as error:
        raise ValueError(f"Unknown top-level configuration field in {path}") from error


def save(config, path=None):
    config.validate()
    atomic_write(path or config_path(), tomli_w.dumps(config.as_dict()))
