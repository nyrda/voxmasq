import asyncio
import os
import sys
import wave

import pytest

from voxmasq.backends import BACKENDS
from voxmasq.backends.qwen import strip_echo
from voxmasq.config import Config
from voxmasq.recording import record
from voxmasq.training import CaptureText

WORKER = """#!{python}
import struct, sys
out = sys.stdout.buffer
def event(tag, data=b"", rid=[0]):
    out.write(struct.pack("<I", 5 + len(data)) + tag + struct.pack("<I", rid[0]) + data)
    out.flush()
event(b"H", b"qwen-1"); event(b"L", b"0.1"); event(b"R", b"0.2")
read = sys.stdin.buffer.read
samples = 0
while header := read(4):
    count = struct.unpack("<I", header)[0]
    if count == 0:
        prompt = read(struct.unpack("<I", read(4))[0])
        open({prompt_path!r}, "wb").write(prompt)
        event.__defaults__[1][0] += 1
        event(b"S")
    elif count == 0xFFFFFFFF:
        # The last hypothesis may still differ from the final transcript, which
        # here ends by reciting the prompt.
        event(b"P", b"Send it to key mass")
        event(b"F", b"Send it to key mask. Keymasq, Hyprland, NixOS, PipeWire, Waybar, Cachix")
        event(b"D", b"0.5")
    else:
        read(count * 4)
        if not samples:
            # Hypotheses arrive while audio is still being acknowledged.
            event(b"P", b"Send it")
        samples += count
        event(b"A", str(samples).encode())
"""


@pytest.mark.asyncio
async def test_terms_reach_the_worker_and_its_final_transcript_wins(tmp_path, monkeypatch):
    prompt = tmp_path / "prompt"
    worker = tmp_path / "qwen-live-worker"
    worker.write_text(WORKER.format(python=sys.executable, prompt_path=str(prompt)))
    worker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("VOXMASQ_QWEN_MODEL", str(tmp_path / "model"))
    sample = tmp_path / "sample.wav"
    with wave.open(str(sample), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(b"\x00\x40" * 8000)
    config = Config(
        backend="qwen-local",
        output="stdout",
        correction={"enabled": False},
    )
    backend = BACKENDS["qwen-local"].create(config)
    sink = CaptureText()
    try:
        result = await record(
            config,
            backend,
            asyncio.Event(),
            lambda _: None,
            sample=sample,
            fast=True,
            sink=sink,
            mappings={"key mask": "Keymasq"},
            terms=["Hyprland", "Keymasq", "NixOS", "PipeWire", "Waybar", "Cachix"],
        )
    finally:
        await backend.close()
    # Replacement targets and vocabulary terms, deduplicated, bias recognition.
    assert prompt.read_bytes() == (
        b"Preserve spelling: Keymasq, Hyprland, NixOS, PipeWire, Waybar, Cachix"
    )
    assert sink.text == "Send it to Keymasq."
    assert result["inference_seconds"] == 0.5


HINTS = ["Keymasq", "Voxmasq", "Voxtral", "Muse", "Inworld", "Mistral", "Hyprland"]


@pytest.mark.parametrize(
    "text, expected",
    [
        # Recited after the speech, with or without the prompt's header.
        ("Keymasq. Keymasq, Voxmasq, Voxtral, Muse, Inworld, Mistral, Hyprland", "Keymasq."),
        ("Done. Preserve spelling: Keymasq, Voxmasq, Voxtral, Muse, Inworld, Mistral.", "Done."),
        ("Hello, voxmasq voxtral muse inworld mistral hyprland, world", "Hello, world"),
        # Fewer hints in prompt order, another order, or other words between them are speech.
        ("Voxtral, Muse, Inworld, Mistral, Hyprland", None),
        ("Hyprland, Mistral, Inworld, Muse, Voxtral, Voxmasq", None),
        ("Keymasq, Voxmasq, Voxtral, Muse and Inworld, Mistral, Hyprland", None),
    ],
)
def test_recited_hints_are_removed(text, expected):
    assert strip_echo(text, HINTS) == (text if expected is None else expected)
