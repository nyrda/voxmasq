import asyncio
import json
import os
import sys
import textwrap
import wave

import pytest

from voxmasq.backends import Transcript
from voxmasq.cli import correct
from voxmasq.config import Config
from voxmasq.correction import apply_patch, system_prompt
from voxmasq.instructions import BUILTIN
from voxmasq.recording import record

# Stand-ins for the pi and Claude Code CLIs. Each speaks its tool's line protocol,
# logs every received message, and answers drafts with the replies in $PATCH, in
# order, repeating the last one.
FAKE = {
    "pi": """
        for line in sys.stdin:
            message = json.loads(line)["message"]
            log(message)
            reply = patch(message)
            print(json.dumps({"type": "response", "command": "prompt", "success": True}))
            print(json.dumps({"type": "message_end", "message": {"role": "assistant",
                  "content": [{"type": "text", "text": reply}]}}))
            print(json.dumps({"type": "agent_settled"}), flush=True)
    """,
    "claude": """
        for line in sys.stdin:
            message = json.loads(line)["message"]["content"][0]["text"]
            log(message)
            print(json.dumps({"type": "result", "is_error": False, "result": patch(message)}),
                  flush=True)
    """,
}
COMMON = """
    import json, os, sys, time
    drafts = 0
    def log(message):
        with open(os.environ["LOG"], "a") as f:
            f.write(json.dumps({"argv": sys.argv[1:], "message": message}) + "\\n")
    def patch(message):
        global drafts
        if not message.startswith("<draft>"):
            time.sleep(float(os.environ.get("WARMUP_DELAY", "0")))
            return "ready"
        time.sleep(float(os.environ.get("DELAY", "0")))
        replies = json.loads(os.environ["PATCH"])
        drafts += 1
        return replies[min(drafts, len(replies)) - 1]
"""


@pytest.fixture
def engine(tmp_path, monkeypatch):
    log = tmp_path / "engine.log"
    monkeypatch.setenv("LOG", str(log))

    def make(name, patch):
        path = tmp_path / name
        body = textwrap.dedent(COMMON) + textwrap.dedent(FAKE[name])
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)
        monkeypatch.setenv("PATCH", json.dumps(patch if isinstance(patch, list) else [patch]))
        return str(path)

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    make.calls = calls
    return make


class Backend:
    """Emits one scripted delta or `Transcript` per audio chunk, then `final` at finish."""

    ready = True

    def __init__(self, deltas, final=""):
        self.deltas = list(deltas)
        self.final = final

    async def prepare(self):
        pass

    async def begin(self, emit, terms=()):
        self.emit = emit

    async def send(self, pcm):
        if self.deltas:
            self.emit(self.deltas.pop(0))

    async def finish(self):
        self.emit(self.final)
        return {}

    async def cancel(self):
        pass


def sample(path, seconds):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(b"\x00\x10" * 16000 * seconds)
    return path


async def dictate(tmp_path, capsys, backend, correction, seconds=1, instructions=None):
    config = Config(
        output="stdout",
        correction=correction,
        overlay={"enabled": False},
        instructions=instructions or {},
    )
    states = []
    result = await asyncio.wait_for(
        record(
            config,
            backend,
            asyncio.Event(),
            states.append,
            sample=sample(tmp_path / "sample.wav", seconds),
            fast=True,
            mappings={"key mask": "Keymasq"},
            terms=["Hyprland"],
        ),
        10,
    )
    return capsys.readouterr().out, result, states


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["pi", "claude"])
async def test_warm_session_corrects_final_draft(tmp_path, capsys, engine, name):
    command = engine(name, "<patch>\nthe demon -> the daemon\n</patch>")
    backend = Backend(["Restart the demon ", "via key mask."])
    out, result, states = await dictate(
        tmp_path, capsys, backend, {"engine": name, "command": command}
    )
    assert out == "Restart the daemon via Keymasq.\n"
    assert states[-2:] == ["correcting", "draining"]
    assert result["correction_edits"] == 1
    calls = engine.calls()
    # The warm-up turn goes out before the draft, in the same process.
    assert calls[0]["message"].startswith("Setup check")
    assert calls[1]["message"] == "<draft>Restart the demon via Keymasq.</draft>"
    assert calls[0]["argv"] == calls[1]["argv"]
    prompt = calls[0]["argv"][calls[0]["argv"].index("--system-prompt") + 1]
    assert "Keymasq" in prompt and "Hyprland" in prompt


@pytest.mark.asyncio
async def test_pi_sessions_share_a_session_id_and_load_the_priority_extension(
    tmp_path, capsys, engine
):
    command = engine("pi", "<patch></patch>")
    for _ in range(2):
        await dictate(tmp_path, capsys, Backend(["Fine."]), {"command": command})
    first, second = (call["argv"] for call in engine.calls()[::2])
    assert first[first.index("--model") + 1] == "openai-codex/gpt-6.1-sol"
    assert first[first.index("--thinking") + 1] == "low"
    assert first[first.index("--extension") + 1].endswith("pi_fast.ts")
    # pi keys the provider's prompt cache by session ID, so recordings must reuse it.
    assert "--no-session" in first
    assert first[first.index("--session-id") + 1] == second[second.index("--session-id") + 1]


def test_terms_and_instructions_follow_a_cacheable_prefix():
    guild = {"guild": {"say": ["guild chat"], "at": "start"}}
    prefix = os.path.commonprefix(
        [system_prompt(["Hyprland"], BUILTIN), system_prompt(["Keymasq", "NixOS"], guild)]
    )
    # Providers cache prompt prefixes from 1024 tokens, roughly 4 characters each.
    assert len(prefix) > 4400


# Chunks of 160 ms: four seconds of audio take 25 of them.
WON = "<patch>\nwon -> one\n</patch>"
EARLY = ["Batch won. Still talking. ", *[""] * 18, "Last won"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "deltas, drafts, out",
    [
        # Stable for 2.5 s of audio before stop: corrected while speaking.
        (
            EARLY,
            ["Batch won. Still talking.", "Last won."],
            "Batch one. Still talking. Last one.\n",
        ),
        # Stable for about 2 s at stop: waits for the rest.
        (
            [*[""] * 12, "Batch won. ", "Still talking"],
            ["Batch won. Still talking."],
            "Batch one. Still talking.\n",
        ),
    ],
)
async def test_finished_sentences_are_corrected_while_speaking(
    tmp_path, capsys, engine, deltas, drafts, out
):
    command = engine("pi", WON)
    printed, result, _ = await dictate(
        tmp_path, capsys, Backend(deltas, final="."), {"command": command}, seconds=4
    )
    assert [c["message"] for c in engine.calls()[1:]] == [f"<draft>{d}</draft>" for d in drafts]
    assert result["correction_chunks"] == len(drafts)
    assert result["correction_early_chunks"] == len(drafts) - 1
    assert printed == out


@pytest.mark.asyncio
async def test_rejected_reply_keeps_only_its_chunk_as_drafted(tmp_path, capsys, engine):
    command = engine("pi", ["Sure! Here is the corrected text.", WON])
    printed, result, _ = await dictate(
        tmp_path, capsys, Backend(EARLY, final="."), {"command": command}, seconds=4
    )
    assert printed == "Batch won. Still talking. Last one.\n"
    assert "no patch" in result["correction_error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "deltas, final, text",
    [
        # A snapshot revises the words of a cut chunk.
        (
            [Transcript("Fix won."), *[""] * 18, Transcript("Fix one thing and then push")],
            Transcript("Fix one thing and then push.", final=True),
            "Fix one thing and then push.",
        ),
        # A delta continues the mark that ended a cut chunk.
        (["Bump to version 3.", *[""] * 18, "14 now"], ".", "Bump to version 3.14 now."),
    ],
)
async def test_revised_text_is_corrected_again(
    tmp_path, capsys, engine, monkeypatch, deltas, final, text
):
    command = engine("pi", WON)
    # The replay outpaces this warm-up, so the revision arrives while the first
    # chunk's turn still waits for the session.
    monkeypatch.setenv("WARMUP_DELAY", "0.5")
    backend = Backend(deltas, final=final)
    printed, result, _ = await dictate(tmp_path, capsys, backend, {"command": command}, seconds=4)
    # The revision dropped the first chunk before the session could take it.
    assert [c["message"] for c in engine.calls()[1:]] == [f"<draft>{text}</draft>"]
    assert printed == f"{text}\n"
    assert result["correction_discarded_chunks"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "correction, patch, error",
    [
        ({"command": "/nonexistent/pi"}, "", "No such file"),
        ({"timeout_seconds": 1}, "<patch></patch>", "timed out"),
        ({}, "Sure! Here is the corrected text.", "no patch"),
    ],
)
async def test_failed_correction_delivers_the_draft_with_exact_instructions(
    tmp_path, capsys, engine, monkeypatch, correction, patch, error
):
    command = engine("pi", patch)
    monkeypatch.setenv("DELAY", "2" if "timeout_seconds" in correction else "0")
    out, result, _ = await dictate(
        tmp_path, capsys, Backend(["Keep this draft, send."]), {"command": command, **correction}
    )
    assert out == "Keep this draft\n"
    assert result["instructions"] == ["send"]
    assert error in result["correction_error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "instructions, out, spoken",
    [
        # Misheard phrases are patched, then the quoted instructions are removed.
        ("guild: In guild chat\nsend: Send", "good morning.\n", ["guild", "send"]),
        # The model decides a configured phrase is part of the text.
        ("", "In guild chat, good morning. Send.\n", None),
        # A quote that is not at its edge falls back to exact matching.
        ("send: good morning", "In guild chat, good morning.\n", ["send"]),
    ],
)
async def test_model_reports_spoken_instructions(
    tmp_path, capsys, engine, instructions, out, spoken
):
    command = engine(
        "pi", f"<patch>\ngild -> guild\n</patch>\n<instructions>\n{instructions}\n</instructions>"
    )
    guild = {"say": ["guild chat"], "at": "start", "before": "<macro:Guild chat>"}
    printed, result, _ = await dictate(
        tmp_path,
        capsys,
        Backend(["In gild chat, good morning. Send."]),
        {"command": command},
        instructions={"guild": guild},
    )
    assert printed == out
    assert result.get("instructions") == spoken
    argv = engine.calls()[0]["argv"]
    assert '"guild chat"' in argv[argv.index("--system-prompt") + 1]


@pytest.mark.asyncio
async def test_correct_command_applies_replacements_like_a_recording(tmp_path, capsys, engine):
    command = engine("pi", "<patch>\n</patch>\n<instructions>\n</instructions>")
    (tmp_path / "vocabulary.toml").write_text('[replacements]\n"key mask" = "Keymasq"\n')
    config = Config(correction={"command": command})
    assert await correct(config, tmp_path / "config.toml", "Restart key mask") == 0
    assert capsys.readouterr().out == "Restart Keymasq\n"


@pytest.mark.parametrize(
    "reply, text, counts",
    [
        ("<patch>\nb c -> B C\nx -> y\n</patch>", "a B C d", (1, 1)),
        # Ambiguous edits are skipped rather than applied to the wrong place.
        ("<patch>\na -> A\n</patch>", "a b a", (0, 1)),
        ("<patch>\n</patch>", "a b a", (0, 0)),
    ],
)
def test_patch_applies_only_unique_exact_edits(reply, text, counts):
    draft = "a b c d" if "B C" in text else "a b a"
    assert apply_patch(draft, reply) == (text, *counts)


def test_patch_that_rewrites_the_dictation_is_rejected():
    with pytest.raises(ValueError, match="too much"):
        apply_patch(
            "fix the bug",
            "<patch>\nfix the bug -> Sure, here is a detailed plan to fix the bug for you\n</patch>",
        )
