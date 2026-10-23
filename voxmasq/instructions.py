"""Spoken instructions at the start or end of a dictation, such as "send".

Instructions act on delivery: they add Keymasq controls or choose how the text
is inserted. Modifiers, said at the start or always on, change the text itself:
the correction model applies their rule while it corrects. The model names the
instructions and modifiers it heard and quotes their words. The quotes must
match the edges of the corrected text, so the model can only choose configured
ones, never write keystrokes or drop other text. Without a usable answer, the
configured phrases are matched exactly.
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
# A {slot} in a phrase stands for any one spoken word, as in "translate to {language}".
SLOT = re.compile(r"\{\w+\}")
TOKEN = re.compile(f"{SLOT.pattern}|{WORD.pattern}")
# Separators left behind where an instruction was removed.
LEADING = " \t.,;:!?…–—"
TRAILING = " \t,;:–—"
# Words a reported start phrase may follow; they are removed with it.
LEAD_IN = 2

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

MODIFIERS = """

Modifiers are instructions that change the text itself, and their rules override the rules above where they conflict, for example to translate or rephrase. A modifier is said at the very start of the dictation, among the instructions there, or always applies, and it covers the whole dictation. A word in braces in a modifier's phrase stands for whatever the user says in its place, and the same word in braces in its rule means that. Modifiers:
{lines}

Recognize modifiers like instructions, only where they are addressed to the tool, and list them in the same instruction list. A message can name the modifiers heard in earlier chunks inside <modifiers></modifiers>; they apply to the newest chunk too. A draft marked <draft complete> holds the whole dictation again and replaces the earlier chunks.

While a modifier applies, reply with the whole changed chunk inside <text></text> in place of the patch, then the instruction list. Keep the words of instructions and modifiers at the start and end of the chunk, corrected as in a patch but never translated or rephrased, and change only the text between them."""


def combine(table):
    """Built-in instructions overlaid with configured ones, including those without phrases,
    which can still be chosen at start."""
    merged = {name: dict(entry) for name, entry in BUILTIN.items()}
    for name, entry in table.items():
        merged[name] = {**merged.get(name, {}), **entry}
    return merged


def merge(table):
    """The instructions that can be spoken; entries without phrases are off."""
    return {name: entry for name, entry in combine(table).items() if entry.get("say")}


def words(text):
    return [w.casefold() for w in WORD.findall(text)]


def pattern(phrase):
    """A phrase's words to match, with None for each slot."""
    return [None if SLOT.fullmatch(t) else t.casefold() for t in TOKEN.findall(phrase)]


def prompt(catalog):
    def quoted(entry):
        return ", ".join(f'"{p}"' for p in entry["say"])

    def lines(at):
        found = [
            f"- {name}: {quoted(entry)}"
            for name, entry in catalog.items()
            if entry["at"] == at and "prompt" not in entry
        ]
        return "\n".join(found) or "none"

    text = PROMPT.format(starts=lines("start"), ends=lines("end"))
    modifiers = []
    for name, entry in catalog.items():
        if "prompt" not in entry:
            continue
        if entry["always"]:
            how = "always applies" + (f"; also said as {quoted(entry)}" if entry["say"] else "")
        else:
            how = f"said as {quoted(entry)}"
        modifiers.append(f"- {name} ({how}): {' '.join(entry['prompt'].split())}")
    if modifiers:
        text += MODIFIERS.format(lines="\n".join(modifiers))
    return text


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
        if forward and not names:
            # The model may quote the first start phrase without its lead-in, such as
            # "okay"; the lead-in goes with it.
            start = next(
                (s for s in range(head, head + LEAD_IN + 1) if keys[s : s + len(want)] == want),
                head,
            )
        if start < head or keys[start : start + len(want)] != want:
            return None
        names.append(name)
        if forward:
            head = start + len(want)
        else:
            tail -= len(want)
    return (head if forward else tail), names if forward else names[::-1]


def leads(text, reported):
    """Whether text starts with the reported `(name, phrase)` pairs, in order."""
    keys = words(text)
    return _quoted(keys, 0, len(keys), reported, True) is not None


def _exact(keys, head, tail, choices, forward):
    """Consume configured phrases from one edge, longest first."""
    names = []
    while True:
        best = None
        for name, entry in choices.items():
            for phrase in entry["say"]:
                # Slots are a modifier feature; instruction phrases match literally.
                want = pattern(phrase) if "prompt" in entry else words(phrase)
                start = head if forward else tail - len(want)
                found = keys[start : start + len(want)]
                matches = (
                    start >= head
                    and len(found) == len(want)
                    and all(w in (None, k) for w, k in zip(want, found, strict=True))
                )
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
    or pairs that do not match the text, use exact matching. A repeated
    instruction is removed each time and named once.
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
    core = text[begin:end]
    if head:
        core = core.lstrip(LEADING)
    if tail < len(tokens):
        core = core.rstrip().rstrip(TRAILING)
    return core.strip(), list(dict.fromkeys(edges[0] + edges[1]))
