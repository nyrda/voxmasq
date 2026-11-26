import asyncio
import json
import sys
import wave
from pathlib import Path

import pytest

from voxmasq.audio import frames, sources


def sample(path, seconds):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(bytes(int(seconds * 32000)))


@pytest.mark.asyncio
async def test_sample_tail_and_limit_are_exact(tmp_path):
    path = tmp_path / "sample.wav"
    sample(path, 1)
    stop = asyncio.Event()
    states = []
    chunks = [
        chunk
        async for chunk in frames(
            "auto",
            stop,
            160,
            0.35,
            lambda reason=None: states.append(reason),
            sample=path,
            fast=True,
        )
    ]
    assert list(map(len, chunks)) == [10240, 10240, 1920]
    assert stop.is_set()
    assert states == [None, "duration_limit"]


@pytest.mark.asyncio
async def test_cancel_with_full_sample_queue_does_not_hang(tmp_path):
    path = tmp_path / "sample.wav"
    sample(path, 60)
    source = frames("auto", asyncio.Event(), 160, 60, lambda: None, sample=path, fast=True)
    assert await anext(source)
    await asyncio.sleep(0.05)
    await asyncio.wait_for(source.aclose(), 1)


@pytest.mark.asyncio
async def test_stop_interrupts_paced_sample_wait(tmp_path):
    path = tmp_path / "sample.wav"
    sample(path, 1)
    stop = asyncio.Event()
    source = frames("auto", stop, 640, 60, lambda: None, sample=path)
    task = asyncio.create_task(anext(source, None))
    await asyncio.sleep(0.01)
    stop.set()
    assert await asyncio.wait_for(task, 0.1) is None
    await source.aclose()


@pytest.mark.asyncio
async def test_24khz_sample_chunking_tail_and_rate_validation(tmp_path):
    path = tmp_path / "sample.wav"
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", ""))
        output.writeframes(bytes(48000))
    chunks = [
        chunk
        async for chunk in frames(
            "auto",
            asyncio.Event(),
            80,
            0.19,
            lambda reason=None: None,
            sample=path,
            fast=True,
            sample_rate=24000,
        )
    ]
    assert list(map(len, chunks)) == [7680, 7680, 2880]
    with pytest.raises(ValueError, match="16000 Hz"):
        await anext(frames("auto", asyncio.Event(), 80, 1, lambda: None, sample=path))


def test_pcm_conversion_preserves_samples_and_clamps_invalid_values():
    import struct

    from voxmasq.audio import float_to_pcm16, pcm16_to_float

    pcm = struct.pack("<5h", -32768, -16384, 0, 16384, 32767)
    assert float_to_pcm16(pcm16_to_float(pcm)) == pcm
    values = struct.pack("<5f", -2, 2, float("nan"), float("inf"), float("-inf"))
    assert float_to_pcm16(values) == struct.pack("<5h", -32768, 32767, 0, 0, 0)
    with pytest.raises(ValueError, match="Invalid float PCM"):
        float_to_pcm16(b"123")


# Sources from a captured `pw-dump`: two virtual ones, a USB microphone, and the
# built-in input, the virtual filter being the default, and a sink to leave out.
PW_DUMP = Path(__file__).with_name("data") / "pw-dump.json"


def test_microphones_are_described_from_pw_dump():
    dump = json.loads(PW_DUMP.read_text())
    assert [(s["description"], s["detail"], s["default"]) for s in sources(dump)] == [
        ("Echo-Cancel Source", "Virtual source · echo cancellation", False),
        ("Filtered Microphone", "Virtual source · filter chain", True),
        ("Yeti Stereo Microphone Analog Stereo", "USB microphone · Blue Microphones", False),
        (
            "Starship/Matisse HD Audio Controller Analog Stereo",
            "Built-in audio input · ALC1220 Analog",
            False,
        ),
    ]


def test_microphones_with_equal_descriptions_show_their_names():
    dump = json.loads(PW_DUMP.read_text())
    yeti = next(
        item for item in dump if "Yeti" in json.dumps(item) and "node.name" in json.dumps(item)
    )
    twin = json.loads(json.dumps(yeti))
    twin["info"]["props"]["node.name"] = "alsa_input.usb-second-yeti"
    found = sources([*dump, twin])
    assert [s["detail"] for s in found if s["description"].startswith("Yeti")] == [
        f"USB microphone · Blue Microphones · {yeti['info']['props']['node.name']}",
        "USB microphone · Blue Microphones · alsa_input.usb-second-yeti",
    ]


def test_level_is_the_peak_on_a_decibel_scale():
    import struct

    from voxmasq.audio import FLOOR_DB, level

    def floats(*values):
        return struct.pack(f"<{len(values)}f", *values)

    assert level(floats(0.0, 0.0)) == 0.0
    assert level(floats(0.0, -1.0)) == 1.0
    # Halfway between the floor and full scale, by the loudest sample.
    half = 10 ** (FLOOR_DB / 40)
    assert level(floats(half / 2, -half)) == pytest.approx(0.5)
    assert level(floats(10 ** (FLOOR_DB / 20) / 10)) == 0.0
    # Overloaded or broken samples neither exceed full scale nor count, and a
    # partial sample at the end is left out.
    assert level(floats(4.0)) == 1.0
    assert level(floats(float("nan"), float("inf")) + b"\x01\x02") == 0.0


@pytest.fixture
def pw_record(tmp_path, monkeypatch):
    """A pw-record that writes full-scale samples, `frames` 50 ms frames of them
    or forever, recording its arguments and its process ID."""
    folder = tmp_path / "tools"
    folder.mkdir()
    script = folder / "pw-record"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, struct, sys, time\n"
        f"open({str(tmp_path / 'call')!r}, 'w').write(' '.join([str(os.getpid())] + sys.argv[1:]))\n"
        "frames = int(os.environ.get('FRAMES', '-1'))\n"
        "frame = struct.pack('<800f', *([1.0] * 800))\n"
        "while frames:\n"
        "    sys.stdout.buffer.write(frame); sys.stdout.buffer.flush(); frames -= 1\n"
        "    time.sleep(0.01)\n"
        "time.sleep(float(os.environ.get('STALL', '0')))\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("VOXMASQ_TOOLS_DIR", str(folder))
    return tmp_path / "call"


@pytest.mark.asyncio
async def test_levels_read_their_own_stream_and_end_it_when_stopped(pw_record):
    import os

    from voxmasq.audio import levels

    stream = levels("alsa_input.usb-mic")
    assert await anext(stream) == 1.0
    pid, arguments = pw_record.read_text().split(" ", 1)
    assert "--target alsa_input.usb-mic" in arguments
    await stream.aclose()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid), 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("stall", ["0", "30"])
async def test_levels_fail_when_the_stream_ends_or_stalls(pw_record, monkeypatch, stall):
    from voxmasq import audio
    from voxmasq.audio import levels

    monkeypatch.setenv("FRAMES", "2")
    monkeypatch.setenv("STALL", stall)
    monkeypatch.setattr(audio, "LEVEL_TIMEOUT", 0.3)
    seen = []
    with pytest.raises(RuntimeError, match="level cannot be read"):
        async for value in levels("auto"):
            seen.append(value)
    assert seen == [1.0, 1.0]
