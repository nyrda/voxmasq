"""Known terms, which are spelling hints, and user-confirmed replacements, which always apply."""

import fcntl
import os
import tomllib
import unicodedata
from pathlib import Path

import tomli_w

from .config import atomic_write


def path_for(config_path):
    return Path(config_path).parent / "vocabulary.toml"


def normalized(text):
    return " ".join(text.casefold().split())


def validate(mappings):
    if not isinstance(mappings, dict) or len(mappings) > 512:
        raise ValueError("Vocabulary must contain at most 512 replacements")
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
    if not isinstance(terms, list) or len(terms) > 256:
        raise ValueError("Vocabulary terms must be a list of at most 256 names")
    for term in terms:
        if (
            not isinstance(term, str)
            or not term.strip()
            or len(term) > 100
            or any(unicodedata.category(c).startswith("C") for c in term)
        ):
            raise ValueError("Vocabulary terms must be 1–100 characters without control characters")
    return terms


def load(path):
    """Return the replacements and terms of a vocabulary file."""
    try:
        with Path(path).open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        return {}, []
    if not set(data) <= {"terms", "replacements"}:
        raise ValueError("Vocabulary TOML may contain only terms and a [replacements] table")
    return validate(data.get("replacements", {})), validate_terms(data.get("terms", []))


def update(path, additions=None, *, remove=None, force=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        mappings, terms = load(path)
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
        document = {"terms": terms} if terms else {}
        atomic_write(path, tomli_w.dumps({**document, "replacements": mappings}))
    return mappings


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
