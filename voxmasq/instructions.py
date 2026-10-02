"""Spoken instructions at the start or end of a dictation, such as "send".

The correction model names the instructions it heard and quotes their words.
The quotes must match the edges of the corrected text, so the model can only
choose configured instructions, never write keystrokes or drop other text.
Without a usable answer, the configured phrases are matched exactly.
"""

import re

BUILTIN = {
    "send": {"say": ["send"], "at": "end", "after": "<enter>"},
    "type": {"say": ["type", "type out"], "at": "start", "insert": "type"},
    # Off by default: paste is the default mode, and "paste" often starts a sentence.
    "paste": {"say": [], "at": "start", "insert": "paste"},
    "copy": {"say": ["copy", "to clipboard"], "at": "start", "insert": "clipboard"},
}
WORD = re.compile(r"\w+(?:['’]\w+)*")
# Separators left behind where an instruction was removed.
LEADING = " \t.,;:!?…–—"
TRAILING = " \t,;:–—"

PROMPT = """

The user can also speak instructions to the dictation tool. They are not part of the text. Instructions said at the very start of the dictation:
{starts}
Instructions said at the very end of the dictation:
{ends}
Each line holds an instruction name and the phrases the user says for it. Treat words as an instruction only where they are addressed to the tool rather than part of the text. An instruction stands apart from the sentence; a word that belongs to the sentence's grammar is text, even if it matches a phrase. "Send it to Anna." and "Copy the config file into the docs folder." are text, while "Good morning, send." ends with the send instruction and "Copy, here is the link." starts with the copy instruction. Instruction phrases can be misheard like any other words. Several instructions can follow each other, and a dictation can consist of instructions only. Patch misheard instruction phrases like any other text, but never remove them.

After the patch, list the instructions in the newest chunk inside <instructions></instructions>, one per line in spoken order:
name: phrase
- Copy the phrase exactly as it reads in the newest chunk after your patch.
- Include words that only lead into the instruction, such as "and then" in "and then send".
- Write empty tags if there are none."""


def merge(table):
    """Built-in instructions overlaid with configured ones; entries without phrases are off."""
    merged = {name: dict(entry) for name, entry in BUILTIN.items()}
    for name, entry in table.items():
        merged[name] = {**merged.get(name, {}), **entry}
    return {name: entry for name, entry in merged.items() if entry.get("say")}


def words(text):
    return [w.casefold() for w in WORD.findall(text)]


def prompt(catalog):
    def lines(at):
        found = [
            f"- {name}: " + ", ".join(f'"{p}"' for p in entry["say"])
            for name, entry in catalog.items()
            if entry["at"] == at
        ]
        return "\n".join(found) or "none"

    return PROMPT.format(starts=lines("start"), ends=lines("end"))


def parse(reply, catalog):
    """Return the `(name, phrase)` pairs of a reply's instruction list."""
    match = re.search(r"<instructions>(.*?)</instructions>", reply, re.DOTALL)
    if not match:
        raise ValueError("Correction reply has no instruction list")
    found = []
    for line in match.group(1).strip().splitlines():
        if not line.strip():
            continue
        name, sep, phrase = line.partition(":")
        name = name.strip()
        if not sep or name not in catalog or not words(phrase):
            raise ValueError("Correction reply has an invalid instruction")
        found.append((name, phrase.strip()))
    return found


def _quoted(keys, head, tail, reported, forward):
    """Consume reported phrases from one edge; None if any does not match there."""
    names = []
    for name, phrase in reported if forward else reversed(reported):
        want = words(phrase)
        start = head if forward else tail - len(want)
        if name in names or start < head or keys[start : start + len(want)] != want:
            return None
        names.append(name)
        if forward:
            head += len(want)
        else:
            tail -= len(want)
    return (head if forward else tail), names if forward else names[::-1]


def _exact(keys, head, tail, choices, forward):
    """Consume configured phrases from one edge, longest first."""
    names = []
    while True:
        best = None
        for name, entry in choices.items():
            if name in names:
                continue
            for phrase in entry["say"]:
                want = words(phrase)
                start = head if forward else tail - len(want)
                matches = start >= head and keys[start : start + len(want)] == want
                if matches and (best is None or len(want) > best[1]):
                    best = (name, len(want))
        if best is None:
            return (head if forward else tail), names if forward else names[::-1]
        names.append(best[0])
        if forward:
            head += best[1]
        else:
            tail -= best[1]


def resolve(text, catalog, starts=None, ends=None):
    """Remove instructions from the edges of text; return the rest and their names.

    `starts` and `ends` are the model's `(name, phrase)` pairs for the first and
    last chunk, in spoken order; only instructions for that edge are used. None,
    or pairs that do not match the text, use exact matching.
    """
    tokens = list(WORD.finditer(text))
    keys = [t.group().casefold() for t in tokens]
    edges = []
    head, tail = 0, len(keys)
    for at, reported in (("start", starts), ("end", ends)):
        choices = {n: e for n, e in catalog.items() if e["at"] == at}
        forward = at == "start"
        found = reported is not None and _quoted(
            keys, head, tail, [(n, p) for n, p in reported if n in choices], forward
        )
        edge, names = found or _exact(keys, head, tail, choices, forward)
        if forward:
            head = edge
        else:
            tail = edge
        edges.append(names)
    begin = tokens[head - 1].end() if head else 0
    end = tokens[tail].start() if tail < len(tokens) else len(text)
    core = text[begin:end] if head < tail else ""
    if head:
        core = core.lstrip(LEADING)
    if tail < len(tokens):
        core = core.rstrip().rstrip(TRAILING)
    return core.strip(), edges[0] + edges[1]
