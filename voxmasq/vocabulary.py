"""Known terms, which are spelling hints, and user-confirmed replacements, which always apply."""

import contextlib
import fcntl
import os
import re
import tomllib
import unicodedata
from pathlib import Path

from .config import write_toml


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


@contextlib.contextmanager
def _locked(path):
    """One change of the vocabulary at a time, also across processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _write(path, mappings, terms):
    # The file holds only what is set: no empty terms list or replacements table.
    document = {"terms": terms} if terms else {}
    write_toml(path, {**document, "replacements": mappings})


def update(path, additions=None, *, remove=None, force=False):
    path = Path(path)
    with _locked(path):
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
        _write(path, mappings, terms)
    return mappings


def set_terms(path, add=(), remove=()):
    """Add and remove terms, keeping their order and the rest of the file. A term
    already there, in any case, is not added twice; removing one that is missing
    raises ValueError."""
    path = Path(path)
    with _locked(path):
        mappings, terms = load(path)
        for term in remove:
            kept = [t for t in terms if normalized(t) != normalized(term)]
            if len(kept) == len(terms):
                raise ValueError(f"No term {term!r}")
            terms = kept
        for term in add:
            term = term.strip()
            validate_terms([term])
            if all(normalized(t) != normalized(term) for t in terms):
                terms.append(term)
        validate_terms(terms)
        _write(path, mappings, terms)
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
