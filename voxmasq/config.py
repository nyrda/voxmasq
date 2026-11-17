import contextlib
import dataclasses
import os
import re
import shutil
import stat
import tempfile
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import tomli_w

from .backends import BACKENDS
from .instructions import BUILTIN as BUILTIN_INSTRUCTIONS
from .instructions import SLOT, pattern, words
from .instructions import combine as combine_instructions
from .instructions import merge as merge_instructions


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
    "pi": ("openai-codex/gpt-6.1-sol", "low", ("off", "minimal", "low", "medium", "high")),
    "claude": ("claude-sonnet-5-5", "low", ("low", "medium", "high", "max")),
    "codex": ("gpt-6.1-sol", "low", ("low", "medium", "high", "xhigh", "max")),
}
# OpenAI service tiers, for pi's OpenAI providers and Codex.
SPEEDS = ("standard", "fast", "ultrafast")
OVERLAY_STYLES = ("pill", "wave", "orb", "caption")
INSERT_MODES = ("paste", "type", "clipboard")
KEYMASQ_FIELDS = {
    "ordered": bool,
    "down_ms": int,
    "pause_ms": int,
    "session_socket": str,
    "trailing_space": bool,
    "insert": str,
    "paste_shortcut": str,
    "paste_settle_ms": int,
}
CORRECTION_FIELDS = {
    "enabled": bool,
    "engine": str,
    "command": str,
    "model": str,
    "reasoning": str,
    "speed": str,
    "timeout_seconds": int,
    # No longer used: finished sentences are corrected while speaking. Older files still load.
    "batch_seconds": int,
}
OVERLAY_FIELDS = {"enabled": bool, "style": str, "position": str, "margin": int}
INSTRUCTION_FIELDS = {
    "say": list,
    "at": str,
    "before": str,
    "after": str,
    "insert": str,
    "paste_shortcut": str,
    "paste_settle_ms": int,
}
MODIFIER_FIELDS = {"say": list, "prompt": str, "always": bool, "stream": bool}
# Copied into an absent modifiers folder, where the user edits them.
DEFAULT_MODIFIERS = Path(__file__).with_name("modifiers")
# Keymasq controls that read the same whatever follows: every < is closed or escaped.
CONTROLS = re.compile(r"(?:\\<|<[^>]*>|[^<])*")


def shortcut(value):
    """A Keymasq shortcut without its angle brackets, such as shift+insert.

    Keymasq needs modifiers and a key; it checks their names when it plays the shortcut."""
    parts = value.split("+")
    return len(parts) >= 2 and all(parts) and not any(c in value for c in "<> ")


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
        default_factory=lambda: os.environ.get("VOXMASQ_DEFAULT_BACKEND", "qwen-local")
    )
    microphone: str = "auto"
    output: str = "keymasq"
    backends: dict = field(default_factory=dict)
    keymasq: dict = field(default_factory=dict)
    notifications: dict = field(default_factory=dict)
    correction: dict = field(default_factory=dict)
    overlay: dict = field(default_factory=dict)
    instructions: dict = field(default_factory=dict)
    modifiers: dict = field(default_factory=dict)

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

    @property
    def paste_settle_ms(self):
        return self.keymasq.get("paste_settle_ms", 150)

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
            "speed": self.correction.get("speed", "fast"),
            "timeout_seconds": self.correction.get("timeout_seconds", 20),
            "instructions": merge_instructions(self.instructions),
            # Modifiers are said at the start, or always apply without phrases.
            "modifiers": {
                name: {"say": [], "always": False, "stream": True, **entry, "at": "start"}
                for name, entry in self.modifiers.items()
                if entry.get("say") or entry.get("always")
            },
        }

    def choose(self, names=(), correction=None):
        """This configuration for one recording, with the instructions and modifiers chosen
        at start; return it and the chosen instructions. Chosen modifiers apply as if always
        on, and `correction` turns the correction pass on or off. A modifier whose rule
        has slots needs a value for each, given as `NAME:SLOT=VALUE`."""
        values = {}
        for choice in names:
            name, _, slot = choice.partition(":")
            values.setdefault(name, {})
            if slot:
                key, sep, value = slot.partition("=")
                if not sep or not re.fullmatch(r"\w+", key):
                    raise ValueError(f"Write a value as NAME:SLOT=VALUE: {choice}")
                if (
                    not value.strip()
                    or len(value) > 100
                    or any(unicodedata.category(c).startswith("C") for c in value)
                ):
                    raise ValueError(f"{choice}: the value must be one short line")
                values[name][key] = value.strip()
        names = list(values)
        table = combine_instructions(self.instructions)
        unknown = [name for name in names if name not in table and name not in self.modifiers]
        if unknown:
            raise ValueError(f"Unknown instruction or modifier: {', '.join(unknown)}")
        modifiers = dict(self.modifiers)
        for name, given in values.items():
            if name not in self.modifiers:
                if given:
                    raise ValueError(f"{name} is an instruction and takes no values")
                continue
            rule = self.modifiers[name]["prompt"]
            slots = list(dict.fromkeys(s[1:-1] for s in SLOT.findall(rule)))
            if extra := set(given) - set(slots):
                raise ValueError(f"{name} has no slot {', '.join(sorted(extra))}")
            if missing := [s for s in slots if s not in given]:
                example = " ".join(f"--with {name}:{s}=VALUE" for s in missing)
                raise ValueError(f"{name} needs a value for each slot: {example}")
            # The rule then says exactly what to do; nothing is left for the model to guess.
            rule = SLOT.sub(lambda m, given=given: given[m.group()[1:-1]], rule)
            # Chosen like said: named with every chunk, and a reply must apply it.
            modifiers[name] = {
                **self.modifiers[name],
                "prompt": rule,
                "always": True,
                "chosen": True,
            }
        config = dataclasses.replace(self, modifiers=modifiers)
        if correction is not None:
            config.correction = {**self.correction, "enabled": correction}
        if config.corrector() is None:
            # Typed live, chosen instructions only add controls; the rest needs the model.
            if needs := [n for n in names if n in self.modifiers]:
                raise ValueError(f"Modifiers need correction on: {', '.join(needs)}")
            if needs := [n for n in names if table[n].get("insert", "type") != "type"]:
                raise ValueError(
                    f"Live typing cannot paste or only copy: {', '.join(needs)}; turn correction on"
                )
        return config, {name: table[name] for name in names if name in table}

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
        if self.insert not in INSERT_MODES:
            raise ValueError("keymasq.insert must be paste, type, or clipboard")
        if not shortcut(self.paste_shortcut):
            raise ValueError("keymasq.paste_shortcut must look like shift+insert")
        check_table("correction", self.correction, CORRECTION_FIELDS)
        engine = self.correction.get("engine", "pi")
        if engine not in ENGINES:
            raise ValueError("correction.engine must be pi, claude, or codex")
        reasoning = self.correction.get("reasoning")
        if reasoning and reasoning not in ENGINES[engine][2]:
            raise ValueError(
                f"correction.reasoning for {engine} must be one of {', '.join(ENGINES[engine][2])}"
            )
        speed = self.correction.get("speed", "fast")
        if speed not in SPEEDS:
            raise ValueError(f"correction.speed must be one of {', '.join(SPEEDS)}")
        if not 1 <= self.correction.get("timeout_seconds", 20) <= 300:
            raise ValueError("correction.timeout_seconds must be between 1 and 300")
        check_table("overlay", self.overlay, OVERLAY_FIELDS)
        if self.overlay.get("style", "pill") not in OVERLAY_STYLES:
            raise ValueError(f"overlay.style must be one of {', '.join(OVERLAY_STYLES)}")
        if self.overlay.get("position", "bottom") not in {"top", "bottom"}:
            raise ValueError("overlay.position must be top or bottom")
        self.validate_instructions()
        return self

    def validate_instructions(self):
        """Check the instruction and modifier files, which share names and phrases."""
        if not isinstance(self.instructions, dict) or len(self.instructions) > 64:
            raise ValueError("Use at most 64 instruction files")
        for name, entry in self.instructions.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
                raise ValueError(
                    f"Instruction file names use letters, digits, - and _: {name}.toml"
                )
            check_table(f"instructions/{name}.toml", entry, INSTRUCTION_FIELDS)
            if name not in BUILTIN_INSTRUCTIONS and "say" not in entry:
                raise ValueError(f"instructions/{name}.toml needs say")
        phrases = {}

        def check_phrases(label, name, say, at, slots=False):
            if len(say) > 16 or not all(isinstance(p, str) and len(p) <= 60 for p in say):
                raise ValueError(f"{label}: say must be at most 16 short phrases")
            for phrase in say:
                want = pattern(phrase) if slots else words(phrase)
                if not any(want):
                    raise ValueError(f"{label}: say has a phrase without words")
                # A slot matches any word, so phrases that can match the same words collide.
                same = phrases.setdefault((at, len(want)), [])
                for other, owner in same:
                    if owner != name and all(
                        None in (a, b) or a == b for a, b in zip(want, other, strict=True)
                    ):
                        raise ValueError(
                            f"Instructions {owner} and {name} share the phrase {phrase!r}"
                        )
                same.append((want, name))

        # Instructions without phrases can still be chosen at start, so they are checked too.
        for name, entry in combine_instructions(self.instructions).items():
            label = f"instructions/{name}.toml"
            if entry.get("at") not in {"start", "end"}:
                raise ValueError(f"{label}: at must be start or end")
            if entry.get("insert", "paste") not in INSERT_MODES:
                raise ValueError(f"{label}: insert must be paste, type, or clipboard")
            if not any(entry.get(key) for key in ("before", "after", "insert")):
                raise ValueError(f"{label} needs before, after, or insert")
            if "paste_shortcut" in entry and not shortcut(entry["paste_shortcut"]):
                raise ValueError(f"{label}: paste_shortcut must look like shift+insert")
            if not 0 <= entry.get("paste_settle_ms", 0) <= 5000:
                raise ValueError(f"{label}: paste_settle_ms must be between 0 and 5000")
            for key in ("before", "after"):
                value = entry.get(key, "")
                if len(value) > 1000 or any(unicodedata.category(c).startswith("C") for c in value):
                    raise ValueError(
                        f"{label}: {key} must be at most 1000 characters without control characters"
                    )
                # Otherwise the dictated text or the next control could complete it.
                if not CONTROLS.fullmatch(value) or value.endswith("\\"):
                    raise ValueError(
                        f"{label}: {key} must close each < with > and not end with a backslash"
                    )
            check_phrases(label, name, entry["say"], entry["at"])
        if not isinstance(self.modifiers, dict) or len(self.modifiers) > 32:
            raise ValueError("Use at most 32 modifier files")
        for name, entry in self.modifiers.items():
            label = f"modifiers/{name}.toml"
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
                raise ValueError(f"Modifier file names use letters, digits, - and _: {name}.toml")
            check_table(label, entry, MODIFIER_FIELDS)
            if name in BUILTIN_INSTRUCTIONS or name in self.instructions:
                raise ValueError(f"{label}: an instruction has the same name")
            rule = entry.get("prompt", "")
            # Line breaks and tabs only format the rule; it reaches the model as one line.
            if (
                not rule.strip()
                or len(rule) > 2000
                or any(unicodedata.category(c).startswith("C") for c in rule if c not in "\n\t")
            ):
                raise ValueError(
                    f"{label} needs a prompt of at most 2000 characters without control characters"
                )
            check_phrases(label, name, entry.get("say", []), "start", slots=True)

    def as_dict(self):
        """Settings stored in config.toml; instructions have their own files."""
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


def load_files(folder):
    """Instructions or modifiers from the folder, one NAME.toml file each; hidden files
    are skipped."""
    try:
        paths = sorted(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return {}
    table = {}
    for path in paths:
        if path.suffix != ".toml" or path.name.startswith("."):
            continue
        try:
            with path.open("rb") as source:
                table[path.stem] = tomllib.load(source)
        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"{folder.name}/{path.name}: {error}") from error
    return table


def default_modifiers(instructions):
    """The packaged modifiers without those whose name or phrases the instructions
    already use, so adding them never invalidates a working configuration. Raises
    ValueError when the instructions are invalid themselves."""
    Config(instructions=instructions).validate_instructions()
    chosen = {}
    for name, entry in load_files(DEFAULT_MODIFIERS).items():
        try:
            Config(
                instructions=instructions, modifiers={**chosen, name: entry}
            ).validate_instructions()
        except ValueError:
            continue
        chosen[name] = entry
    return chosen


def seed_modifiers(folder, instructions):
    """Create an absent modifiers folder with the default modifiers. The user owns it
    afterwards: deleted files stay deleted, and deleting the folder restores them."""
    if folder.exists():
        return
    names = default_modifiers(instructions)
    folder.parent.mkdir(parents=True, exist_ok=True)
    # Filled under a hidden name, so the folder never appears half written.
    staging = Path(tempfile.mkdtemp(prefix=f".{folder.name}.", dir=folder.parent))
    try:
        for name in names:
            source = DEFAULT_MODIFIERS / f"{name}.toml"
            atomic_write(staging / source.name, source.read_text())
        # Fails if the folder appeared meanwhile; that one is kept.
        os.rename(staging, folder)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def load_modifiers(folder, instructions):
    """Modifiers from the folder, which starts with the defaults. If it cannot be created,
    as in a read-only configuration, the defaults apply from the package. With invalid
    instructions the folder waits, so their error is reported instead."""
    with contextlib.suppress(OSError, ValueError):
        seed_modifiers(folder, instructions)
    if folder.exists():
        return load_files(folder)
    try:
        return default_modifiers(instructions)
    except ValueError:
        return {}


def load_folders(directory):
    """The instructions and modifiers in their folders beside config.toml. They are read
    together, since each is only valid against the other."""
    instructions = load_files(directory / "instructions")
    return {
        "instructions": instructions,
        "modifiers": load_modifiers(directory / "modifiers", instructions),
    }


def load(path=None):
    path = path or config_path()
    files = load_folders(path.parent)
    if not path.exists():
        return Config(**files).validate()
    try:
        with path.open("rb") as source:
            return Config(**tomllib.load(source), **files).validate()
    except TypeError as error:
        raise ValueError(f"Unknown top-level configuration field in {path}") from error


def save(config, path=None):
    config.validate()
    atomic_write(path or config_path(), tomli_w.dumps(config.as_dict()))
