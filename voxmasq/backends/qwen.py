"""Qwen3-ASR through the patched qwen-asr ROCm runtime, on the local worker protocol."""

import struct

from . import Transcript
from .local import Backend as LocalBackend

# One bulleted hint per line: a comma list makes the model recite it when speech
# starts with the first hint, and an English sentence makes it translate German.
HEADER = "Preserve spelling:"


class Backend(LocalBackend):
    worker = "qwen-live-worker"
    model_env = "VOXMASQ_QWEN_MODEL"
    protocol = b"qwen-1"
    missing = (
        "Qwen inference is not installed; install the default Voxmasq package on AMD "
        "or the qwen-cuda package on NVIDIA"
    )

    def arguments(self):
        return []

    async def begin(self, emit, terms=()):
        # Spelling hints bias recognition; they are not forced into the output.
        hints = dict.fromkeys(t.strip() for t in terms if t.strip())
        prompt = "".join([HEADER, *("\n- " + hint for hint in hints)]).encode() if hints else b""
        await self._begin(emit, struct.pack("<I", len(prompt)) + prompt)

    def stream(self, tag, data):
        # Each P event is the whole current hypothesis; later ones may revise it,
        # and the final transcript at flush is authoritative.
        if tag == "P":
            self.emit(Transcript(data.decode(errors="replace")))

    async def finish(self):
        await self._send(0xFFFFFFFF)
        final = (await self._expect("F")).decode(errors="replace")
        elapsed = float(await self._expect("D"))
        self.emit(Transcript(final, final=True))
        self.emit = lambda text: None
        return {"inference_seconds": elapsed}
