"""Instructions said at the start or end of a dictation, such as "send".

An instruction wraps the text, changes it, or both. Wrapping acts on delivery: it adds
Keymasq controls or chooses how the text is inserted. An instruction with a `prompt`
changes the text itself: the correction model applies the prompt while it corrects. The
model's own prompt calls those modifiers, and so does the code that talks to it. The
model names the instructions it heard and quotes their words. The quotes must match the
edges of the corrected text, so the model can only choose configured instructions, never
write keystrokes or drop other text. Without a usable answer, the configured phrases
are matched exactly.
"""

import re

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
    """Consume reported phrases from one edge; None if any does not match there.
    Return the new edge and `(name, start, length)` in word positions, in spoken order."""
    found = []
    for name, phrase in reported if forward else reversed(reported):
        want = words(phrase)
        start = head if forward else tail - len(want)
        if forward and not found:
            # The model may quote the first start phrase without its lead-in, such as
            # "okay"; the lead-in goes with it.
            start = next(
                (s for s in range(head, head + LEAD_IN + 1) if keys[s : s + len(want)] == want),
                head,
            )
        if start < head or keys[start : start + len(want)] != want:
            return None
        found.append((name, start, len(want)))
        if forward:
            head = start + len(want)
        else:
            tail -= len(want)
    return (head if forward else tail), found if forward else found[::-1]


def leads(text, reported):
    """Whether text starts with the reported `(name, phrase)` pairs, in order."""
    keys = words(text)
    return _quoted(keys, 0, len(keys), reported, True) is not None


def _match(keys, head, tail, choices, forward):
    """The longest configured phrase at this edge, without crossing the other edge."""
    best = None
    for name, entry in choices.items():
        for phrase in entry["say"]:
            # A word in braces is a slot only for a prompt; otherwise it is a word.
            want = pattern(phrase) if "prompt" in entry else words(phrase)
            if len(want) > tail - head or (best and len(want) <= best[2]):
                continue
            start = head if forward else tail - len(want)
            matched = keys[start : start + len(want)]
            if all(w in (None, k) for w, k in zip(want, matched, strict=True)):
                best = (name, start, len(want), want[-1] is None)
    return best


def _exact(keys, head, tail, choices, forward, order, tokens):
    """With a one-pass report, consume only the named occurrences in order."""
    found = []
    while order is None or len(found) < len(order):
        candidates = choices
        if order is not None:
            name = order[len(found)] if forward else order[-1 - len(found)]
            candidates = {name: choices[name]}
        best = _match(keys, head, tail, candidates, forward)
        # Do not skip arbitrary dictated words to make a control match.
        first_start = order is not None and forward and not found
        if not best and first_start and head < tail and keys[head] in ("ok", "okay"):
            best = _match(keys, head + 1, tail, candidates, forward)
        if best is None:
            break
        name, start, length, final_slot = best
        if forward:
            head = start + length
            if final_slot and order and len(found) + 1 == len(order):
                head = _slot_end(tokens, head)
                length = head - start
        else:
            tail -= length
        found.append((name, start, length))
    return (head if forward else tail), found if forward else found[::-1]


def _slot_end(tokens, head):
    """Allow a short compound like "Brazilian Portuguese: " in the final slot.
    Never scan across punctuation or search the whole dictation for a colon."""
    text = tokens[head - 1].string
    for end in range(head + 1, min(head + 2, len(tokens)) + 1):
        if not text[tokens[end - 2].end() : tokens[end - 1].start()].isspace():
            break
        if text.startswith(": ", tokens[end - 1].end()):
            return end
    return head


def resolve(text, catalog, starts=None, ends=None, heard=None, *, reported_names=None):
    """Remove instructions from the edges of text; return the rest and their names.

    `starts` and `ends` are the model's `(name, phrase)` pairs for the first and
    last chunk, in spoken order; only instructions for that edge are used. None,
    or pairs that do not match the text, use exact matching. A repeated
    instruction is removed each time and named once. A `heard` list receives each
    removed `(name, phrase)`, the phrase as it reads in the text, in spoken order.
    For one-pass dictation, `reported_names` limits exact matching to one
    occurrence per name. The caller checks the resulting order against the report.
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
        order = None if reported_names is None else [n for n in reported_names if n in choices]
        edge, spans = found or _exact(keys, head, tail, choices, forward, order, tokens)
        if forward:
            head = edge
        else:
            tail = edge
        edges.append(spans)
    if heard is not None:
        for name, start, length in edges[0] + edges[1]:
            words_said = tokens[start : start + length]
            phrase = text[words_said[0].start() : words_said[-1].end()] if words_said else ""
            heard.append((name, phrase))
    begin = tokens[head - 1].end() if head else 0
    end = tokens[tail].start() if tail < len(tokens) else len(text)
    core = text[begin:end]
    if head:
        core = core.lstrip(LEADING)
    if tail < len(tokens):
        core = core.rstrip().rstrip(TRAILING)
    names = [name for name, _, _ in edges[0] + edges[1]]
    return core.strip(), list(dict.fromkeys(names))


def slots(entry, phrase):
    """The words said in place of the slots of an instruction's phrase, such as
    {"language": "German"} for "translate to German"; empty without slots or a match.
    Only a prompt has slots, as in exact matching."""
    if "prompt" not in entry:
        return {}
    said = WORD.findall(phrase)
    keys = [w.casefold() for w in said]
    # The longest phrase first, as exact matching takes it.
    for configured in sorted(entry["say"], key=lambda p: -len(TOKEN.findall(p))):
        tokens = TOKEN.findall(configured)
        if not any(SLOT.fullmatch(t) for t in tokens):
            continue
        want = pattern(configured)
        # The phrase can include lead-in words, such as "and then".
        for start in range(len(keys) - len(want) + 1):
            window = keys[start : start + len(want)]
            if all(w in (None, k) for w, k in zip(want, window, strict=True)):
                return {
                    token[1:-1]: (
                        " ".join(said[start + index :])
                        if index == len(tokens) - 1
                        else said[start + index]
                    )
                    for index, token in enumerate(tokens)
                    if SLOT.fullmatch(token)
                }
    return {}
