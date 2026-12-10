"""Named term lists, which are spelling hints, and user-confirmed replacements, which always apply.

Term lists live as plain UTF-8 text files under `terms/<name>.txt` beside `vocabulary.toml`,
one term per line, ignoring blank lines and `#` comments. `vocabulary.toml` holds the optional
`default` list name and the `[replacements]` table.
"""

import contextlib
import fcntl
import os
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .config import atomic_write, write_toml

LIST_NAME = re.compile(r"[A-Za-z0-9_-]{1,32}")
MAX_LISTS = 64
MAX_TERMS_PER_LIST = 256
MAX_REPLACEMENTS = 512


class TermsError(ValueError):
    """An error reading or validating files under the `terms/` directory."""


@dataclass
class Vocabulary:
    """Loaded replacements and named term lists."""

    replacements: dict[str, str] = field(default_factory=dict)
    lists: dict[str, list[str]] = field(default_factory=dict)
    # Effective default list name (explicit, "default" if present, else first list), or None.
    default: str | None = None
    # Explicit `default` setting in vocabulary.toml, or None when left automatic.
    configured_default: str | None = None

    def resolve(self, selected=()):
        """Merge terms for a recording: explicitly selected lists first, then the default list.

        Raises ValueError if any selected list name does not exist. Duplicates are removed
        case- and whitespace-insensitively, keeping the first spelling.
        """
        names = []
        for name in selected:
            validate_list_name(name)
            if name not in names:
                names.append(name)
        if unknown := [name for name in names if name not in self.lists]:
            raise ValueError(
                f"Unknown term list: {', '.join(unknown)}; `voxmasq vocabulary list` shows them"
            )
        order = list(names)
        if self.default and self.default not in order:
            order.append(self.default)
        merged, seen = [], set()
        for name in order:
            for term in self.lists[name]:
                key = normalized(term)
                if key not in seen:
                    seen.add(key)
                    merged.append(term)
        return merged

    def hints(self, selected=()):
        """Spelling hints for recognition and correction: merged terms before replacement targets."""
        return [*self.resolve(selected), *self.replacements.values()]


def selected_terms(extra=(), chosen=None, given=()):
    """Order requested term list names by specificity: explicit `--terms`, then `--with`
    instructions' `terms`, then `always` instructions' `terms`."""
    names = list(extra)
    chosen = chosen or {}
    given_set = set(given)
    for name in given:
        if name in chosen:
            names.extend(chosen[name].get("terms", ()))
    for name, entry in chosen.items():
        if name not in given_set:
            names.extend(entry.get("terms", ()))
    return list(dict.fromkeys(names))


def path_for(config_path):
    return Path(config_path).parent / "vocabulary.toml"


def terms_dir(path):
    """The `terms/` folder beside `config.toml` or `vocabulary.toml`."""
    return Path(path).parent / "terms"


def list_path(path, name):
    validate_list_name(name)
    return terms_dir(path) / f"{name}.txt"


def normalized(text):
    return " ".join(text.casefold().split())


def validate_list_name(name):
    if not isinstance(name, str) or not LIST_NAME.fullmatch(name):
        raise ValueError(f"Term list names use 1–32 letters, digits, - and _: {name!r}")
    return name


def validate(mappings):
    if not isinstance(mappings, dict) or len(mappings) > MAX_REPLACEMENTS:
        raise ValueError(f"Vocabulary must contain at most {MAX_REPLACEMENTS} replacements")
    seen = set()
    for source, target in mappings.items():
        for value in (source, target):
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 200
                or any(unicodedata.category(c).startswith("C") for c in value)
            ):
                raise ValueError(
                    "Vocabulary phrases must be 1–200 characters without control characters"
                )
        key = normalized(source)
        if key in seen:
            raise ValueError(f"Duplicate vocabulary phrase: {source!r}")
        seen.add(key)
    return mappings


def validate_terms(terms):
    if not isinstance(terms, list) or len(terms) > MAX_TERMS_PER_LIST:
        raise ValueError(f"A term list may contain at most {MAX_TERMS_PER_LIST} names")
    for term in terms:
        if (
            not isinstance(term, str)
            or not term.strip()
            or term.strip().startswith("#")
            or len(term) > 100
            or any(unicodedata.category(c).startswith("C") for c in term)
        ):
            raise ValueError(
                "Vocabulary terms must be 1–100 characters without control characters or a leading #"
            )
    return terms


def _parse_terms_text(text, label):
    terms, seen = [], set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            validate_terms([line])
        except ValueError as error:
            raise TermsError(f"{label}: {error}") from error
        key = normalized(line)
        if key not in seen:
            seen.add(key)
            terms.append(line)
    if len(terms) > MAX_TERMS_PER_LIST:
        raise TermsError(f"{label}: a term list may contain at most {MAX_TERMS_PER_LIST} names")
    return terms


def _load_lists(folder):
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name)
    except FileNotFoundError:
        return {}
    except NotADirectoryError as error:
        raise TermsError(f"{folder.name} must be a directory") from error
    lists = {}
    for entry in entries:
        if entry.name.startswith(".") or entry.suffix != ".txt":
            continue
        if not entry.is_file():
            raise TermsError(f"terms/{entry.name}: must be a regular file")
        name = entry.stem
        try:
            validate_list_name(name)
        except ValueError as error:
            raise TermsError(f"terms/{entry.name}: {error}") from error
        try:
            text = entry.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise TermsError(f"terms/{entry.name}: not valid UTF-8") from error
        lists[name] = _parse_terms_text(text, f"terms/{entry.name}")
    if len(lists) > MAX_LISTS:
        raise TermsError(f"terms: use at most {MAX_LISTS} term lists")
    return lists


def effective_default(lists, configured):
    if configured is not None:
        return configured
    if "default" in lists:
        return "default"
    return next(iter(lists), None)


def load(path):
    """Return a Vocabulary with replacements, named term lists, and the default list."""
    path = Path(path)
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        data = {}
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path.name}: {error}") from error
    if not set(data) <= {"default", "replacements"}:
        raise ValueError("vocabulary.toml may contain only default and a [replacements] table")
    configured = data.get("default")
    if configured is not None:
        validate_list_name(configured)
    replacements = validate(data.get("replacements", {}))
    lists = _load_lists(terms_dir(path))
    if configured is not None and configured not in lists:
        raise ValueError(f"Default term list {configured!r} not found in terms/")
    return Vocabulary(
        replacements=replacements,
        lists=lists,
        default=effective_default(lists, configured),
        configured_default=configured,
    )


@contextlib.contextmanager
def _locked(path):
    """One change of the vocabulary at a time, also across processes."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _write_toml(path, mappings, configured_default):
    # The file holds only what is set: no unset default or empty replacements table.
    document = {"default": configured_default} if configured_default is not None else {}
    write_toml(path, {**document, "replacements": mappings})


def _write_list_lines(path, lines):
    text = "\n".join(lines) + ("\n" if lines else "")
    atomic_write(path, text, mode=0o600)


def update(path, additions=None, *, remove=None, force=False):
    path = Path(path)
    with _locked(path):
        vocab = load(path)
        mappings = dict(vocab.replacements)
        if remove is not None:
            keys = [key for key in mappings if normalized(key) == normalized(remove)]
            if not keys:
                raise ValueError(f"No replacement for {remove!r}")
            del mappings[keys[0]]
        for source, target in validate(additions or {}).items():
            existing = next(
                (key for key in mappings if normalized(key) == normalized(source)), None
            )
            if existing is not None:
                if mappings[existing] != target and not force:
                    raise ValueError(
                        f"{source!r} already maps to {mappings[existing]!r}; use add --force"
                    )
                del mappings[existing]
            mappings[source.strip()] = target.strip()
        validate(mappings)
        _write_toml(path, mappings, vocab.configured_default)
    return mappings


def create_list(path, name, terms=(), *, comment=None):
    """Create `terms/<name>.txt`, optionally with initial terms and a header comment."""
    path = Path(path)
    validate_list_name(name)
    cleaned, seen = [], set()
    for term in terms:
        value = term.strip()
        validate_terms([value])
        key = normalized(value)
        if key not in seen:
            seen.add(key)
            cleaned.append(value)
    validate_terms(cleaned)
    with _locked(path):
        vocab = load(path)
        if name in vocab.lists:
            raise ValueError(f"Term list {name!r} already exists")
        if len(vocab.lists) >= MAX_LISTS:
            raise ValueError(f"Use at most {MAX_LISTS} term lists")
        lines = []
        if comment:
            lines.extend(f"# {line}" if line else "#" for line in comment.splitlines())
        lines.extend(cleaned)
        _write_list_lines(list_path(path, name), lines)
    return cleaned


def _instructions_using(vocab_path, list_name):
    """Instruction names in the sibling instructions.toml that reference `list_name`."""
    from .config import read_instructions

    inst_path = Path(vocab_path).parent / "instructions.toml"
    if not inst_path.exists():
        return inst_path, {}
    instructions = read_instructions(inst_path)
    users = {
        name: entry
        for name, entry in instructions.items()
        if isinstance(entry.get("terms"), list) and list_name in entry["terms"]
    }
    return inst_path, users


def delete_list(path, name):
    """Delete `terms/<name>.txt` and clear `default` in vocabulary.toml if it pointed here.

    Refuses if any instruction in the sibling `instructions.toml` references the list.
    """
    path = Path(path)
    validate_list_name(name)
    with _locked(path):
        vocab = load(path)
        if name not in vocab.lists:
            raise ValueError(f"No term list named {name!r}")
        _, users = _instructions_using(path, name)
        if users:
            raise ValueError(
                f"Term list {name!r} is used by instruction(s): {', '.join(users)}; "
                "remove it from them first"
            )
        list_path(path, name).unlink()
        if vocab.configured_default == name:
            _write_toml(path, vocab.replacements, None)


def rename_list(path, old, new):
    """Rename `terms/<old>.txt` to `terms/<new>.txt` and update `default` and instructions."""
    from . import configure

    path = Path(path)
    validate_list_name(old)
    validate_list_name(new)
    if old == new:
        return
    with _locked(path):
        vocab = load(path)
        if old not in vocab.lists:
            raise ValueError(f"No term list named {old!r}")
        if new in vocab.lists:
            raise ValueError(f"Term list {new!r} already exists")
        inst_path, users = _instructions_using(path, old)
        os.replace(list_path(path, old), list_path(path, new))
        if vocab.configured_default == old:
            _write_toml(path, vocab.replacements, new)
        for inst_name, entry in users.items():
            updated_terms = list(
                dict.fromkeys(new if t == old else t for t in entry.get("terms", ()))
            )
            configure.save_instruction(
                inst_path, inst_name, {**entry, "terms": updated_terms}, base=entry
            )


def set_default(path, name):
    """Set `default` in vocabulary.toml to an existing list name, or clear it with None."""
    path = Path(path)
    if name is not None:
        validate_list_name(name)
    with _locked(path):
        vocab = load(path)
        if name is not None and name not in vocab.lists:
            raise ValueError(f"No term list named {name!r}")
        _write_toml(path, vocab.replacements, name)


def set_terms(path, add=(), remove=(), *, list_name=None):
    """Add and remove terms in one list, keeping its comments and layout.

    When `list_name` is None, targets the effective default list (creating `default` when
    adding to an empty vocabulary). When adding to a named list that does not exist yet,
    creates it. A term already present in any case is not added twice; removing a missing
    term or from a missing list raises ValueError.
    """
    path = Path(path)
    if list_name is not None:
        validate_list_name(list_name)
    with _locked(path):
        vocab = load(path)
        target = list_name if list_name is not None else vocab.default
        if target is None:
            if remove or not add:
                raise ValueError("No term lists exist yet")
            target = "default"
        file = list_path(path, target)
        exists = target in vocab.lists
        if not exists and (remove or not add):
            raise ValueError(f"No term list named {target!r}")
        if not exists and len(vocab.lists) >= MAX_LISTS:
            raise ValueError(f"Use at most {MAX_LISTS} term lists")
        lines = file.read_text(encoding="utf-8").splitlines() if exists else []
        terms = list(vocab.lists.get(target, []))

        for term in remove:
            key = normalized(term)
            kept = [t for t in terms if normalized(t) != key]
            if len(kept) == len(terms):
                raise ValueError(f"No term {term!r} in {target!r}")
            terms = kept
            lines = [
                raw
                for raw in lines
                if not raw.strip() or raw.lstrip().startswith("#") or normalized(raw.strip()) != key
            ]

        for term in add:
            value = term.strip()
            validate_terms([value])
            key = normalized(value)
            if all(normalized(t) != key for t in terms):
                terms.append(value)
                lines.append(value)

        validate_terms(terms)
        _write_list_lines(file, lines)
    return terms


# Guided training


def span(text, selection):
    """The character span of the words chosen in a transcript, by number from 1, as
    `3`, a range such as `3-4`, or `a` for all, without punctuation at its edges."""
    words = list(re.finditer(r"\S+", text))
    if selection == "a":
        first, last = 1, len(words)
    else:
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", selection)
        if not match:
            raise ValueError("Enter a word number or range, such as 3-4")
        first, last = int(match[1]), int(match[2] or match[1])
    if not 1 <= first <= last <= len(words):
        raise ValueError("That range is outside the transcript")
    start, end = words[first - 1].start(), words[last - 1].end()

    def boundary(char):
        return char.isspace() or unicodedata.category(char).startswith("P")

    while start < end and boundary(text[start]):
        start += 1
    while end > start and boundary(text[end - 1]):
        end -= 1
    if start == end:
        raise ValueError("Select words, not just punctuation")
    return start, end


def marked_after(marked, index):
    """The words of a take marked after tapping word `index`, numbered from 1. The
    misheard words are one span: tapping a word outside it extends it, tapping one
    of its ends shortens it, and tapping a word inside it marks that word alone."""
    if index not in marked:
        found = marked | {index}
        return set(range(min(found), max(found) + 1))
    if index in (min(marked), max(marked)):
        return marked - {index}
    return {index}


# Phrases so short or common that they also occur in unrelated speech.
COMMON = {"the", "and", "der", "die", "das", "und"}


def broad(source):
    """Whether a replacement's source would also match in unrelated sentences."""
    key = normalized(source)
    return len(key) <= 3 or key in COMMON


def mapped_to(mappings, source):
    """The target `source` maps to already, matched as the replacements match, or None."""
    key = normalized(source)
    return next((v for k, v in mappings.items() if normalized(k) == key), None)


def word(char):
    return bool(char) and (
        char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")
    )


def folded_positions(text):
    folded, ends = [], []
    for i, char in enumerate(text):
        if char.isspace():
            if folded and folded[-1] == " ":
                ends[-1] = i + 1
                continue
            folded.append(" ")
            ends.append(i + 1)
        else:
            for value in char.casefold():
                folded.append(value)
                ends.append(i + 1)
    return "".join(folded), ends


class Replacer:
    def __init__(self, mappings):
        self.rules = sorted(
            ((normalized(source), target) for source, target in validate(mappings).items()),
            key=lambda rule: len(rule[0]),
            reverse=True,
        )
        self.pending = ""
        self.previous = ""

    def feed(self, text, *, final=False):
        if not self.rules:
            return text
        self.pending += text
        output = []
        while self.pending:
            folded, ends = folded_positions(self.pending)
            match = None
            partial = False
            for source, target in self.rules:
                if word(self.previous) and word(source[0]):
                    continue
                if not final and len(folded) < len(source) and source.startswith(folded):
                    partial = True
                if not folded.startswith(source):
                    continue
                end = ends[len(source) - 1]
                # A casefold expansion must not be split (for example ß -> ss).
                if len(ends) > len(source) and ends[len(source)] == end:
                    continue
                if word(source[-1]):
                    if end == len(self.pending) and not final:
                        partial = True
                        continue
                    if end < len(self.pending) and word(self.pending[end]):
                        continue
                if match is None:
                    match = (end, target)
            if partial and not final:
                if len(self.pending) > 4096:
                    raise RuntimeError("Vocabulary match exceeded the text buffer limit")
                break
            if match:
                end, target = match
                output.append(target)
                self.previous = self.pending[end - 1]
                self.pending = self.pending[end:]
            else:
                self.previous = self.pending[0]
                output.append(self.pending[0])
                self.pending = self.pending[1:]
        return "".join(output)

    def finish(self):
        return self.feed("", final=True)


def replace(text, mappings):
    return Replacer(mappings).feed(text, final=True)
