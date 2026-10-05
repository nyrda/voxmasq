"""Qwen3-ASR through the patched qwen-asr ROCm runtime, on the local worker protocol."""

import re
import struct

from . import Transcript
from .local import Backend as LocalBackend

HEADER = "Preserve spelling: "
# The model sometimes recites its prompt after short speech. Only a copy lists
# this many hints in prompt order; fewer may be what the user said.
ECHO_TERMS = 6
SEPARATORS = " \t,.;:"
RECITED_HEADER = re.compile(r"preserve spelling\s*:", re.IGNORECASE)


def _skip(text, pos):
    while pos < len(text) and text[pos] in SEPARATORS:
        pos += 1
    return pos


def _word(text, pos, pattern):
    """End of `pattern` matched as whole words at `pos`, or None."""
    match = pattern.match(text, pos)
    if match and not (match.end() < len(text) and text[match.end()].isalnum()):
        return match.end()
    return None


def _echo_end(text, start, patterns):
    """End of a recited hint run starting at `start`, or None."""
    if text[start] in SEPARATORS or (start and text[start - 1].isalnum()):
        return None
    header = _word(text, start, RECITED_HEADER)
    begin = start if header is None else _skip(text, header)
    best = None
    for first in range(len(patterns)):
        count, end = 0, begin
        while first + count < len(patterns):
            following = _word(text, _skip(text, end) if count else end, patterns[first + count])
            if following is None:
                break
            count, end = count + 1, following
        if count >= ECHO_TERMS and (best is None or end > best):
            best = end
    return best


def strip_echo(text, hints):
    """Remove runs of the spelling hints that the model copied from its prompt."""
    if len(hints) < ECHO_TERMS:
        return text
    patterns = [re.compile(re.escape(hint), re.IGNORECASE) for hint in hints]
    parts, start, i = [], 0, 0
    while i < len(text):
        end = _echo_end(text, i, patterns)
        if end is None:
            i += 1
            continue
        parts.append(text[start:i])
        start = i = _skip(text, end)
    if not parts:
        return text
    parts.append(text[start:])
    return "".join(parts).strip()


class Backend(LocalBackend):
    worker = "qwen-live-worker"
    model_env = "VOXMASQ_QWEN_MODEL"
    protocol = b"qwen-1"
    missing = "Qwen inference is not installed; install the Voxmasq qwen package"

    def arguments(self):
        return []

    async def begin(self, emit, terms=()):
        # Spelling hints bias recognition; they are not forced into the output.
        self.hints = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
        prompt = (HEADER + ", ".join(self.hints)).encode() if self.hints else b""
        await self._begin(emit, struct.pack("<I", len(prompt)) + prompt)

    def stream(self, tag, data):
        # Each P event is the whole current hypothesis; later ones may revise it,
        # and the final transcript at flush is authoritative.
        if tag == "P":
            self.emit(Transcript(strip_echo(data.decode(errors="replace"), self.hints)))

    async def finish(self):
        await self._send(0xFFFFFFFF)
        final = strip_echo((await self._expect("F")).decode(errors="replace"), self.hints)
        elapsed = float(await self._expect("D"))
        self.emit(Transcript(final, final=True))
        self.emit = lambda text: None
        return {"inference_seconds": elapsed}
