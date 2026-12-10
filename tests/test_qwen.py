import asyncio
import json
import sys
import wave

import pytest

from voxmasq.backends import BACKENDS
from voxmasq.config import Config
from voxmasq.recording import record
from voxmasq.training import CaptureText

WORKER = """#!{python}
import json, struct, sys
open({argv_path!r}, "w").write(json.dumps(sys.argv[1:]))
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
        # The last hypothesis may still differ from the final transcript.
        event(b"P", b"Send it to key mass")
        event(b"F", b"Send it to key mask.")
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
    prompt, argv = tmp_path / "prompt", tmp_path / "argv"
    worker = tmp_path / "qwen-live-worker"
    worker.write_text(
        WORKER.format(python=sys.executable, prompt_path=str(prompt), argv_path=str(argv))
    )
    worker.chmod(0o755)
    (tmp_path / "models" / "0.6b").mkdir(parents=True)
    monkeypatch.setenv("VOXMASQ_QWEN_WORKER", str(worker))
    monkeypatch.setenv("VOXMASQ_QWEN_MODELS", str(tmp_path / "models"))
    sample = tmp_path / "sample.wav"
    with wave.open(str(sample), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(b"\x00\x40" * 8000)
    config = Config(
        backend="qwen-local",
        output="stdout",
        correction={"enabled": False},
        backends={"qwen-local": {"device": "cpu", "model": "0.6b", "threads": 3}},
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
    # Vocabulary terms and replacement targets, deduplicated, bias recognition.
    assert prompt.read_bytes() == (
        b"Preserve spelling:\n- Hyprland\n- Keymasq\n- NixOS\n- PipeWire\n- Waybar\n- Cachix"
    )
    assert sink.text == "Send it to Keymasq."
    # The worker loads the chosen model's folder on the chosen device.
    assert json.loads(argv.read_text()) == [
        "--device",
        "cpu",
        "--threads",
        "3",
        str(tmp_path / "models" / "0.6b"),
    ]
    assert result["inference_seconds"] == 0.5


@pytest.mark.asyncio
async def test_qwen_begin_bounds_prompt_to_worker_limit(monkeypatch, capsys):
    from voxmasq.backends import qwen
    from voxmasq.config import Config

    backend = qwen.Backend(Config(backend="qwen-local"))
    sent = []

    async def fake_send(count, pcm=b""):
        sent.append((count, pcm))

    async def fake_expect(tag):
        return b""

    monkeypatch.setattr(backend, "_send", fake_send)
    monkeypatch.setattr(backend, "_expect", fake_expect)
    # Build hints that exceed 1 MiB total.
    terms = [f"term-{i:05d}-" + ("x" * 90) for i in range(12000)]
    await backend.begin(lambda _: None, terms=terms)
    assert len(sent) == 1
    count, payload = sent[0]
    assert count == 0
    prompt = payload[4:]
    assert len(prompt) <= qwen.MAX_PROMPT_BYTES
    assert b"term-00000-" in prompt
    assert "qwen-local uses the first" in capsys.readouterr().err
