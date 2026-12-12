import contextlib
import dataclasses
import os
import re
import stat
import tempfile
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import Comment, Table, Whitespace

from .backends import BACKENDS
from .instructions import SLOT, pattern, words
from .locations import default_backend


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


def _trivia(item):
    return isinstance(item, Whitespace | Comment)


def _end(table):
    """The items that end a table's text: its own, or those of its last sub-table."""
    body = table.body if hasattr(table, "body") else table.value.body
    return _end(body[-1][1]) if body and isinstance(body[-1][1], Table) else body


def _add(table, key, value):
    """Add a key where a person would: a value after the table's last value, a new table
    at the end, and both before the blank lines and comments that lead into what follows."""
    container = table if hasattr(table, "body") else getattr(table, "value", None)
    if not hasattr(container, "body"):
        # A table written in several places, with others between: tomlkit places the key.
        table[key] = value
        return
    body = container.body
    if isinstance(value, dict):
        end, trivia = _end(container), []
        while end and _trivia(end[-1][1]):
            trivia.insert(0, end.pop())
        if end:
            # The new table starts its own paragraph, and what led into the next
            # table still does.
            end.append((None, tomlkit.nl()))
        else:
            # Only comments so far: they head the file.
            end.extend(trivia)
            trivia = []
            if end and not isinstance(end[-1][1], Whitespace):
                end.append((None, tomlkit.nl()))
        table[key] = value
        _end(container).extend(trivia)
        return
    end = next((i for i, (_, item) in enumerate(body) if isinstance(item, Table)), len(body))
    index = end
    while index and _trivia(body[index - 1][1]):
        index -= 1
    if index:
        # Comments right below the values belong to them, up to the first blank line.
        blank = next((i for i in range(index, end) if isinstance(body[i][1], Whitespace)), None)
        index = index if blank is None else blank
    else:
        # Only comments so far: they head the file.
        index = end
    if index < len(body):
        container._insert_at(index, key, value)
    else:
        table[key] = value


def _merge(table, values):
    """Make a parsed TOML table hold `values`, touching only what differs."""
    for key in [key for key in table if key not in values]:
        del table[key]
    for key, value in values.items():
        current = table.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            _merge(current, value)
        elif current is None:
            # An empty table says nothing, so none is written.
            if value != {}:
                _add(table, key, value)
        elif (current.unwrap() if hasattr(current, "unwrap") else current) != value:
            table[key] = value


def write_toml(path, values, defaults=None):
    """Write `values` to a TOML file. What the file already holds and did not change
    keeps its comments, order, and layout, and a value equal to its entry in `defaults`
    is only written where the file already has the key."""
    path = Path(path).expanduser()
    try:
        document = tomlkit.parse(path.read_text())
    except FileNotFoundError:
        document = tomlkit.document()
    except TOMLKitError as error:
        # Never replace a file that cannot be read back, with all it holds.
        raise ValueError(f"{path} was left unchanged, it is not valid TOML: {error}") from error
    defaults = defaults or {}
    values = {
        key: value
        for key, value in values.items()
        if key in document or key not in defaults or defaults[key] != value
    }
    _merge(document, values)
    atomic_write(path, tomlkit.dumps(document))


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
    "pi": ("openai-codex/gpt-6.1-terra", "low", ("off", "minimal", "low", "medium", "high")),
    "claude": ("claude-sonnet-5-5", "low", ("low", "medium", "high", "max")),
    "codex": ("gpt-6.1-terra", "low", ("low", "medium", "high", "xhigh", "max")),
}
# OpenAI service tiers, for pi's OpenAI providers and Codex.
SPEEDS = ("standard", "fast", "ultrafast")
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
}
OVERLAY_FIELDS = {
    "enabled": bool,
    "position": str,
    "margin": int,
    # No longer used: the overlay has one style. Older files still load.
    "style": str,
}
# The defaults of each settings table; `voxmasq settings` prints them. The correction
# command, model, and reasoning level default by engine, and the Keymasq socket by session.
DEFAULTS = {
    "keymasq": {
        "insert": "paste",
        "paste_shortcut": "shift+insert",
        "paste_settle_ms": 150,
        "trailing_space": True,
        "ordered": True,
        "down_ms": 2,
        "pause_ms": 2,
    },
    "notifications": {"enabled": True},
    "correction": {"enabled": True, "engine": "pi", "speed": "fast", "timeout_seconds": 20},
    "overlay": {"enabled": True, "position": "bottom", "margin": 48},
}
INSTRUCTION_FIELDS = {
    "say": list,
    "at": str,
    "before": str,
    "after": str,
    "insert": str,
    "paste_shortcut": str,
    "paste_settle_ms": int,
    "down_ms": int,
    "pause_ms": int,
    "prompt": str,
    "always": bool,
    "stream": bool,
    "discard": bool,
    "terms": list,
}
# The instructions Voxmasq ships, one file each. An absent instructions.toml starts
# with all of them, one table each, which the user then edits.
DEFAULT_INSTRUCTIONS = Path(__file__).with_name("defaults")
# The order of the tables in a new instructions.toml: those that wrap the text first.
SHIPPED_ORDER = ("send", "type", "copy", "paste", "translate", "clean-up", "path", "address")
INSTRUCTIONS_HEADER = """\
# Voxmasq instructions, one table each. Say one at the start or end of a dictation,
# or apply it with `voxmasq start --with NAME`. An instruction wraps the text with
# keys, changes it with a prompt, or both. Saved changes apply to the next dictation.
# `voxmasq instructions list` shows them all. See docs/instructions.md for every field.
"""
# Keymasq controls that read the same whatever follows: every < is closed or escaped.
CONTROLS = re.compile(r"(?:\\<|<[^>]*>|[^<])*")


# The modifier names Keymasq's shortcuts take.
SHORTCUT_MODIFIERS = {"ctrl", "control", "shift", "alt", "super", "meta", "win"}


def shortcut(value):
    """A Keymasq shortcut without its angle brackets, such as shift+insert.

    Keymasq needs modifiers it knows and one other key; it checks the key's name when
    it plays the shortcut."""
    # Keymasq reads them in any case.
    parts = value.lower().split("+")
    return (
        len(parts) >= 2
        and all(parts)
        and not any(c in value for c in "<> ")
        and set(parts[:-1]) <= SHORTCUT_MODIFIERS
        and parts[-1] not in SHORTCUT_MODIFIERS
    )


def check_table(name, table, fields):
    if not isinstance(table, dict):
        raise ValueError(f"{name} must be a configuration table")
    for key, value in table.items():
        if key not in fields or type(value) is not fields[key]:
            raise ValueError(f"Invalid {name} setting: {key}")
        if type(value) is int and value < 0:
            raise ValueError(f"{name}.{key} cannot be negative")


def load_files(folder):
    """The instructions in a folder, one NAME.toml file each; hidden files are skipped."""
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


def choices(names):
    """Instructions chosen as `NAME` or `NAME:SLOT=VALUE`, as {name: {slot: value}}."""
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
    return values


@dataclass
class Config:
    backend: str = field(default_factory=default_backend)
    microphone: str = "auto"
    output: str = "keymasq"
    backends: dict = field(default_factory=dict)
    keymasq: dict = field(default_factory=dict)
    notifications: dict = field(default_factory=dict)
    correction: dict = field(default_factory=dict)
    overlay: dict = field(default_factory=dict)
    # One entry per file in the instructions folder; without a folder, the shipped ones.
    instructions: dict = field(default_factory=lambda: load_files(DEFAULT_INSTRUCTIONS))

    def options(self, name=None):
        name = name or self.backend
        result = {key: value.default for key, value in BACKENDS[name].fields.items()}
        result.update(self.backends.get(name, {}))
        for key, definition in BACKENDS[name].fields.items():
            if definition.secret and not result[key]:
                result[key] = str(credential_path(name))
        return result

    def value(self, table, key):
        """A setting of the keymasq, notifications, correction, or overlay table."""
        return getattr(self, table).get(key, DEFAULTS[table][key])

    @property
    def ordered(self):
        return self.value("keymasq", "ordered")

    @property
    def down_ms(self):
        return self.value("keymasq", "down_ms")

    @property
    def pause_ms(self):
        return self.value("keymasq", "pause_ms")

    @property
    def insert(self):
        return self.value("keymasq", "insert")

    @property
    def paste_shortcut(self):
        return self.value("keymasq", "paste_shortcut")

    @property
    def paste_settle_ms(self):
        return self.value("keymasq", "paste_settle_ms")

    def catalog(self):
        """Every instruction with the fields it left out."""
        return {
            name: {"say": [], "at": "start", "always": False, "stream": True, **entry}
            for name, entry in self.instructions.items()
        }

    def corrector(self):
        """Effective correction settings, or None when disabled."""
        if not self.value("correction", "enabled"):
            return None
        engine = self.value("correction", "engine")
        model, reasoning, _ = ENGINES[engine]
        return {
            "engine": engine,
            "command": self.correction.get("command") or engine,
            "model": self.correction.get("model") or model,
            "reasoning": self.correction.get("reasoning") or reasoning,
            "speed": self.value("correction", "speed"),
            "timeout_seconds": self.value("correction", "timeout_seconds"),
            # What the model listens for and applies: instructions that have phrases,
            # and prompts that apply without one.
            "instructions": {
                name: entry
                for name, entry in self.catalog().items()
                if entry["say"] or ("prompt" in entry and entry["always"])
            },
        }

    def choose(self, names=(), correction=None):
        """This configuration for one recording, with the instructions chosen at start;
        return it and the instructions that apply without being said, which are the
        chosen ones and those that always apply. A chosen prompt applies as if always
        on, and `correction` turns the correction pass on or off. A prompt with slots
        needs a value for each, given as `NAME:SLOT=VALUE`."""
        values = choices(names)
        names = list(values)
        table = self.catalog()
        if unknown := [name for name in names if name not in table]:
            raise ValueError(
                f"Unknown instruction: {', '.join(unknown)}; `voxmasq instructions list` shows them"
            )
        if dropped := [name for name in names if table[name].get("discard")]:
            raise ValueError(f"A discard is only said, not chosen: {', '.join(dropped)}")
        instructions = dict(self.instructions)
        for name, given in values.items():
            rule = table[name].get("prompt", "")
            slots = list(dict.fromkeys(s[1:-1] for s in SLOT.findall(rule)))
            if extra := set(given) - set(slots):
                raise ValueError(f"{name} has no slot {', '.join(sorted(extra))}")
            if missing := [s for s in slots if s not in given]:
                example = " ".join(f"--with {name}:{s}=VALUE" for s in missing)
                raise ValueError(f"{name} needs a value for each slot: {example}")
            if not rule:
                continue
            # The prompt then says exactly what to do; nothing is left for the model to
            # guess. Chosen like said: named with every chunk, and a reply must apply it.
            instructions[name] = {
                **self.instructions[name],
                "prompt": SLOT.sub(lambda m, given=given: given[m.group()[1:-1]], rule),
                "always": True,
                "chosen": True,
            }
        config = dataclasses.replace(self, instructions=instructions)
        if correction is not None:
            config.correction = {**self.correction, "enabled": correction}
        # Chosen instructions come last, so their settings win over the always-on ones.
        preset = {n: e for n, e in table.items() if e["always"] and n not in names}
        if config.corrector() is None:
            # Typed live, instructions only add controls; the rest needs the model.
            if needs := [n for n in names if "prompt" in table[n]]:
                raise ValueError(f"A prompt needs correction on: {', '.join(needs)}")
            if needs := [n for n in names if table[n].get("insert", "type") != "type"]:
                raise ValueError(
                    f"Live typing cannot paste or only copy: {', '.join(needs)}; turn correction on"
                )
            preset = {
                name: entry
                for name, entry in preset.items()
                if "prompt" not in entry and entry.get("insert", "type") == "type"
            }
        return config, {**preset, **{name: table[name] for name in names}}

    def indicator(self):
        """Effective overlay settings, or None when disabled."""
        if not self.value("overlay", "enabled"):
            return None
        return {key: self.value("overlay", key) for key in ("position", "margin")}

    def keymasq_socket(self):
        return Path(
            self.keymasq.get("session_socket") or runtime_dir().parent / "keymasq/session.sock"
        )

    def effective(self):
        """The settings in use with their defaults filled in, as `(table, key, value,
        default)`; the table is None for the settings above the tables."""
        rows = [
            (None, "backend", self.backend, Config().backend),
            (None, "microphone", self.microphone, "auto"),
            (None, "output", self.output, "keymasq"),
        ]
        defaults = Config().options(self.backend)
        rows += [
            (f"backends.{self.backend}", key, value, defaults[key])
            for key, value in self.options().items()
        ]
        engine = self.value("correction", "engine")
        model, reasoning, _ = ENGINES[engine]
        for table, values in DEFAULTS.items():
            if table == "correction":
                values = {
                    "enabled": values["enabled"],
                    "engine": values["engine"],
                    "model": model,
                    "reasoning": reasoning,
                    **values,
                    "command": engine,
                }
            if table == "keymasq":
                with contextlib.suppress(RuntimeError):
                    socket = str(runtime_dir().parent / "keymasq/session.sock")
                    values = {**values, "session_socket": socket}
            for key, default in values.items():
                rows.append((table, key, getattr(self, table).get(key, default), default))
        return rows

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
                if (
                    key == "model"
                    and BACKENDS[name].one_pass
                    and (not value or any(c.isspace() for c in value))
                ):
                    raise ValueError(f"Expected a model ID in backends.{name}.model")
                if type(value) is int and value < f.minimum:
                    raise ValueError(f"{key} must be at least {f.minimum}")
        check_table("keymasq", self.keymasq, KEYMASQ_FIELDS)
        if self.insert not in INSERT_MODES:
            raise ValueError("keymasq.insert must be paste, type, or clipboard")
        if not shortcut(self.paste_shortcut):
            raise ValueError("keymasq.paste_shortcut must look like shift+insert")
        check_table("correction", self.correction, CORRECTION_FIELDS)
        engine = self.value("correction", "engine")
        if engine not in ENGINES:
            raise ValueError("correction.engine must be pi, claude, or codex")
        reasoning = self.correction.get("reasoning")
        if reasoning and reasoning not in ENGINES[engine][2]:
            raise ValueError(
                f"correction.reasoning for {engine} must be one of {', '.join(ENGINES[engine][2])}"
            )
        if self.value("correction", "speed") not in SPEEDS:
            raise ValueError(f"correction.speed must be one of {', '.join(SPEEDS)}")
        if not 1 <= self.value("correction", "timeout_seconds") <= 300:
            raise ValueError("correction.timeout_seconds must be between 1 and 300")
        check_table("overlay", self.overlay, OVERLAY_FIELDS)
        if self.value("overlay", "position") not in {"top", "bottom"}:
            raise ValueError("overlay.position must be top or bottom")
        self.validate_instructions()
        return self

    def validate_instructions(self):
        """Check the instructions, which share their names and phrases."""
        if not isinstance(self.instructions, dict) or len(self.instructions) > 64:
            raise ValueError("Use at most 64 instructions")
        phrases = {}
        for name, entry in self.instructions.items():
            label = f"instructions.toml [{name}]"
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name):
                raise ValueError(f"Instruction names use letters, digits, - and _: [{name}]")
            check_table(label, entry, INSTRUCTION_FIELDS)
            rule = entry.get("prompt")
            # A setting of its own counts too, such as a paste shortcut chosen per application.
            acts = [
                key
                for key in ("before", "after", "insert", "paste_shortcut", "terms")
                if entry.get(key)
            ] + [
                key
                for key in ("paste_settle_ms", "down_ms", "pause_ms", "prompt", "stream")
                if key in entry
            ]
            if entry.get("discard"):
                # Dropping the dictation leaves nothing to wrap or change, and it only
                # makes sense when said: chosen or always on, it would drop everything.
                if acts or "terms" in entry:
                    bad = acts[0] if acts else "terms"
                    raise ValueError(f"{label}: discard cannot be combined with {bad}")
                if entry.get("always") or not entry.get("say"):
                    raise ValueError(f"{label}: discard needs say and cannot be always")
            elif not acts:
                raise ValueError(f"{label} needs before, after, insert, prompt, terms, or discard")
            at = entry.get("at", "start")
            if at not in {"start", "end"}:
                raise ValueError(f"{label}: at must be start or end")
            if entry.get("insert", "paste") not in INSERT_MODES:
                raise ValueError(f"{label}: insert must be paste, type, or clipboard")
            if "paste_shortcut" in entry and not shortcut(entry["paste_shortcut"]):
                raise ValueError(f"{label}: paste_shortcut must look like shift+insert")
            if not 0 <= entry.get("paste_settle_ms", 0) <= 5000:
                raise ValueError(f"{label}: paste_settle_ms must be between 0 and 5000")
            for key in ("down_ms", "pause_ms"):
                if not 0 <= entry.get(key, 0) <= 1000:
                    raise ValueError(f"{label}: {key} must be between 0 and 1000")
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
            if rule is None:
                if "stream" in entry:
                    raise ValueError(f"{label}: stream needs a prompt")
            else:
                # Line breaks and tabs only format the prompt; it reaches the model as one line.
                if (
                    not rule.strip()
                    or len(rule) > 2000
                    or any(unicodedata.category(c).startswith("C") for c in rule if c not in "\n\t")
                ):
                    raise ValueError(
                        f"{label}: prompt must be 1 to 2000 characters without control characters"
                    )
                # The model rewrites the text as it corrects, from the first sentence on.
                if at != "start":
                    raise ValueError(f"{label}: an instruction with a prompt is said at the start")
            say = entry.get("say", [])
            if len(say) > 16 or not all(isinstance(p, str) and len(p) <= 60 for p in say):
                raise ValueError(f"{label}: say must be at most 16 short phrases")
            term_lists = entry.get("terms", [])
            if len(term_lists) > 16 or not all(
                isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", t) for t in term_lists
            ):
                raise ValueError(
                    f"{label}: terms must be at most 16 list names (letters, digits, - and _)"
                )
            if acts == ["terms"] and say:
                raise ValueError(f"{label}: terms only apply via --with or always, not when spoken")
            for phrase in say:
                # A word in braces is a slot only for a prompt, which can refer to it.
                want = pattern(phrase) if rule is not None else words(phrase)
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


def shipped_names():
    """The names of the shipped instructions, those that wrap the text first."""
    names = load_files(DEFAULT_INSTRUCTIONS)
    order = {name: index for index, name in enumerate(SHIPPED_ORDER)}
    return sorted(names, key=lambda name: (order.get(name, len(order)), name))


def shipped_block(name):
    """A shipped instruction as a table of instructions.toml, with the comment above it."""
    lines = (DEFAULT_INSTRUCTIONS / f"{name}.toml").read_text().splitlines()
    lead = 0
    while lead < len(lines) and lines[lead].startswith("#"):
        lead += 1
    return "\n".join([*lines[:lead], f"[{name}]", *lines[lead:]]) + "\n"


def read_instructions(path):
    """The instructions in an instructions.toml, one table each."""
    try:
        with path.open("rb") as source:
            table = tomllib.load(source)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path.name}: {error}") from error
    for name, entry in table.items():
        if not isinstance(entry, dict):
            raise ValueError(
                f"{path.name}: {name} is not an instruction; start each with a [NAME] line"
            )
    return table


def seed_instructions(path):
    """Create an absent instructions.toml with the shipped instructions. The user owns
    it afterwards: deleted tables stay deleted, and `restore_instructions` brings them
    back."""
    if path.exists():
        return
    text = "\n".join([INSTRUCTIONS_HEADER, *map(shipped_block, shipped_names())])
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written under a hidden name, so the file never appears half written.
    fd, staging = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as target:
            target.write(text)
        # Fails if the file appeared meanwhile; that one is kept.
        with contextlib.suppress(FileExistsError):
            os.link(staging, path)
    finally:
        Path(staging).unlink(missing_ok=True)


def load_instructions(path):
    """The instructions in instructions.toml, which starts with the shipped ones. If it
    cannot be created, as in a read-only configuration, the shipped ones apply from the
    package."""
    with contextlib.suppress(OSError):
        seed_instructions(path)
    return read_instructions(path) if path.exists() else load_files(DEFAULT_INSTRUCTIONS)


def restore_instructions(path, names=()):
    """Put shipped instructions into instructions.toml: the named ones, replacing their
    tables in place, or without names each one that is missing, added at the end. The
    rest of the file keeps its comments and layout. Return the names written; nothing is
    written when the result would not be valid, such as two instructions sharing a phrase."""
    shipped = load_files(DEFAULT_INSTRUCTIONS)
    if unknown := [name for name in names if name not in shipped]:
        raise ValueError(
            f"Voxmasq ships no instruction named {', '.join(unknown)}; "
            f"it ships {', '.join(shipped_names())}"
        )
    try:
        document = tomlkit.parse(path.read_text())
    except FileNotFoundError:
        document = tomlkit.document()
    except TOMLKitError as error:
        raise ValueError(
            f"{path.name} is not valid TOML, so nothing was restored: {error}"
        ) from error
    present = document.unwrap()
    names = list(dict.fromkeys(names)) or [n for n in shipped_names() if n not in present]
    if not names:
        return []
    Config(
        instructions={**present, **{name: shipped[name] for name in names}}
    ).validate_instructions()
    added = []
    for name in names:
        if name not in document:
            added.append(shipped_block(name).rstrip("\n"))
            continue
        # The blank lines and comments that end the old table lead into the next one,
        # so they stay. The comment above the table stays too.
        old, tail = document[name], []
        body = getattr(getattr(old, "value", None), "body", [])
        while body and _trivia(body[-1][1]):
            tail.insert(0, body.pop())
        document[name] = tomlkit.parse(shipped_block(name))[name]
        new = document[name].value.body
        while new and _trivia(new[-1][1]) and tail:
            new.pop()
        new.extend(tail)
    text = tomlkit.dumps(document).rstrip("\n")
    text = "\n\n".join(part for part in (text, *added) if part) + "\n"
    atomic_write(path, text)
    return names


def load(path=None):
    path = path or config_path()
    instructions = load_instructions(path.parent / "instructions.toml")
    if not path.exists():
        return Config(instructions=instructions).validate()
    try:
        with path.open("rb") as source:
            return Config(**tomllib.load(source), instructions=instructions).validate()
    except TypeError as error:
        raise ValueError(f"Unknown top-level configuration field in {path}") from error


def save(config, path=None):
    config.validate()
    # The file holds what was chosen; settings left at their default stay out of it.
    defaults = {"microphone": "auto", "output": "keymasq"}
    write_toml(path or config_path(), config.as_dict(), defaults)
