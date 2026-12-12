import asyncio
import json
import os
import sys
import textwrap
import wave
from pathlib import Path

import pytest

from voxmasq import correction
from voxmasq.backends import Transcript
from voxmasq.cli import correct
from voxmasq.config import DEFAULT_INSTRUCTIONS, Config, load_files
from voxmasq.correction import Corrector, apply_patch, apply_reply, system_prompt
from voxmasq.recording import record

# The shipped instructions that only act on delivery; tests add their own prompts.
BASIC = {
    name: entry for name, entry in load_files(DEFAULT_INSTRUCTIONS).items() if "prompt" not in entry
}

# What `timeline` reports after a corrected dictation, without a streamed first token.
STEPS = ["audio_closed", "draft_final", "correction_sent", "correction_done", "delivered"]

# Stand-ins for the pi, Claude Code, and Codex CLIs. Each speaks its tool's line
# protocol, logs every received message, and answers drafts with the replies in
# $PATCH, in order, repeating the last one.
FAKE = {
    "pi": """
        for line in sys.stdin:
            message = json.loads(line)["message"]
            log(message)
            reply = patch(message)
            print(json.dumps({"type": "response", "command": "prompt", "success": True}))
            print(json.dumps({"type": "message_update",
                  "assistantMessageEvent": {"type": "text_delta", "delta": reply}}))
            usage = {"input": 100, "output": 20, "cacheRead": 900, "cacheWrite": 0}
            print(json.dumps({"type": "message_end", "message": {"role": "assistant",
                  "content": [{"type": "text", "text": reply}], "usage": usage}}))
            print(json.dumps({"type": "agent_settled"}), flush=True)
    """,
    "claude": """
        for line in sys.stdin:
            message = json.loads(line)["message"]["content"][0]["text"]
            log(message)
            reply = patch(message)
            delta = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": reply}}
            print(json.dumps({"type": "stream_event", "event": delta}))
            usage = {"input_tokens": 2, "cache_read_input_tokens": 900,
                     "cache_creation_input_tokens": 98, "output_tokens": 20,
                     "output_tokens_details": {"thinking_tokens": 5}}
            print(json.dumps({"type": "result", "is_error": False, "result": reply,
                  "usage": usage}), flush=True)
    """,
    # `codex app-server`; the default model offers the service tiers in $TIERS.
    "codex": """
        if os.environ.get("REJECT_CATALOG") and any("model_catalog_json" in a for a in sys.argv):
            sys.exit("cannot read the model catalog")
        tiers = json.loads(os.environ.get("TIERS", '["priority"]'))
        names = {"priority": "Fast", "ultrafast": "Ultrafast"}
        threads = {}
        def send(message):
            print(json.dumps(message), flush=True)
        for line in sys.stdin:
            request = json.loads(line)
            method, params = request.get("method"), request.get("params", {})
            result = {}
            if method == "model/list":
                offered = [{"id": t, "name": names[t]} for t in tiers]
                result = {"data": [{"model": "gpt-6.1-terra", "serviceTiers": offered}]}
            elif method == "thread/start":
                thread = f"thread-{len(threads) + 1}"
                threads[thread] = params
                tier = params["serviceTier"] if params["serviceTier"] in tiers else None
                result = {"thread": {"id": thread}, "serviceTier": tier}
            elif method == "thread/unsubscribe":
                log(None, unsubscribed=params["threadId"])
            elif method == "turn/start":
                thread, text = params["threadId"], params["input"][0]["text"]
                start = threads[thread]
                log(text, thread=thread, system=start["baseInstructions"], tier=start["serviceTier"])
                turn = {"id": f"{thread}-turn-{drafts}", "status": "completed"}
                send({"id": request["id"], "result": {"turn": {"id": turn["id"]}}})
                reply = patch(text)
                if "<draft" in text and os.environ.get("FAIL_TURN"):
                    turn.update(status="failed", error={"message": os.environ["FAIL_TURN"]})
                else:
                    ids = {"threadId": thread, "turnId": turn["id"]}
                    send({"method": "item/agentMessage/delta", "params": {**ids, "delta": reply}})
                    last = {"inputTokens": 1000, "cachedInputTokens": 900, "outputTokens": 20,
                            "reasoningOutputTokens": 5}
                    send({"method": "thread/tokenUsage/updated",
                          "params": {**ids, "tokenUsage": {"last": last}}})
                    item = {"type": "agentMessage", "text": reply}
                    send({"method": "item/completed",
                          "params": {"threadId": thread, "turnId": turn["id"], "item": item}})
                send({"method": "turn/completed", "params": {"threadId": thread, "turn": turn}})
                continue
            if "id" in request:
                send({"id": request["id"], "result": result})
    """,
}
COMMON = """
    import json, os, sys, time
    drafts = 0
    def log(message, **extra):
        entry = {"argv": sys.argv[1:], "pid": os.getpid(), "message": message,
                 "tier_env": os.environ.get("VOXMASQ_SERVICE_TIER"),
                 "home": os.environ.get("CODEX_HOME"), **extra}
        with open(os.environ["LOG"], "a") as f:
            f.write(json.dumps(entry) + "\\n")
    def patch(message):
        global drafts
        if message.startswith("Setup check:"):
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


async def dictate(tmp_path, capsys, backend, correction, seconds=1, instructions=None, **settings):
    config = Config(
        **{"output": "stdout", **settings},
        correction=correction,
        overlay={"enabled": False},
        instructions={**BASIC, **(instructions or {})},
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
@pytest.mark.parametrize("name", ["pi", "claude", "codex"])
async def test_warm_session_corrects_final_draft(tmp_path, capsys, engine, name):
    command = engine(name, "<patch>\nthe demon -> the daemon\n</patch>")
    backend = Backend(["Restart the demon ", "via key mask."])
    out, result, states = await dictate(
        tmp_path, capsys, backend, {"engine": name, "command": command}
    )
    assert out == "Restart the daemon via Keymasq.\n"
    assert states[-2:] == ["correcting", "draining"]
    assert result["correction_edits"] == 1
    # Each engine's own token report, with reasoning where it counts it apart.
    reasoning = {} if name == "pi" else {"reasoning": 5}
    assert result["correction_tokens"] == {"input": 1000, "cached": 900, "output": 20, **reasoning}
    timeline = result["timeline"]
    assert list(timeline) == [*STEPS[:3], "first_token", *STEPS[3:]]
    assert list(timeline.values()) == sorted(timeline.values())
    calls = engine.calls()
    # The warm-up turn goes out before the draft, in the same process.
    assert calls[0]["message"].startswith("Setup check")
    assert calls[1]["message"] == "<draft>Restart the demon via Keymasq.</draft>"
    assert calls[0]["argv"] == calls[1]["argv"]
    argv = calls[0]["argv"]
    prompt = calls[0]["system"] if name == "codex" else argv[argv.index("--system-prompt") + 1]
    assert "Keymasq" in prompt and "Hyprland" in prompt


@pytest.mark.asyncio
async def test_pi_sessions_share_a_session_id_and_load_the_priority_extension(
    tmp_path, capsys, engine
):
    command = engine("pi", "<patch></patch>")
    for _ in range(2):
        await dictate(tmp_path, capsys, Backend(["Fine."]), {"command": command})
    first, second = (call["argv"] for call in engine.calls()[::2])
    assert first[first.index("--model") + 1] == "openai-codex/gpt-6.1-terra"
    assert first[first.index("--thinking") + 1] == "low"
    assert first[first.index("--extension") + 1].endswith("pi_fast.ts")
    # pi keys the provider's prompt cache by session ID, so recordings must reuse it.
    assert "--no-session" in first
    assert first[first.index("--session-id") + 1] == second[second.index("--session-id") + 1]


def test_codex_audio_and_text_catalogs_can_be_read_after_both_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    models = ["gpt-6.3-astra", "vendor/text"]
    cache = {"models": [{"slug": model} for model in models]}
    (tmp_path / "models_cache.json").write_text(json.dumps(cache))
    paths = [correction.codex_catalog(model) for model in models]
    for model, path in zip(models, paths, strict=True):
        assert path.parent == correction.runtime_dir()
        [entry] = json.loads(path.read_text())["models"]
        assert entry["slug"] == model


def test_codex_catalog_uses_the_newer_lookup_from_settings(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    isolated = correction.runtime_dir() / "codex-home"
    model = "gpt-6.3-astra"
    for folder, tier in [(home, "priority"), (isolated, "ultrafast")]:
        folder.mkdir(parents=True)
        entry = {"slug": model, "service_tiers": [{"id": tier}]}
        (folder / "models_cache.json").write_text(json.dumps({"models": [entry]}))
    os.utime(home / "models_cache.json", (1, 1))
    assert correction.codex_catalog(None) is None
    [latest] = json.loads(correction.codex_catalog(model).read_text())["models"]
    assert latest["service_tiers"] == [{"id": "ultrafast"}]
    assert latest["tool_mode"] == "default"


@pytest.mark.asyncio
@pytest.mark.parametrize("reject", [False, True])
async def test_codex_recordings_share_one_app_server_without_agent_extras(
    tmp_path, capsys, engine, monkeypatch, reject
):
    home = Path(os.environ["CODEX_HOME"])
    home.mkdir()
    (home / "config.toml").write_text(
        '[mcp_servers.docs]\ncommand = "docs"\n[mcp_servers."my.tools"]\ncommand = "tools"\n'
    )
    cached = {"slug": "gpt-6.1-terra", "base_instructions": "x", "tool_mode": "code_mode_only"}
    (home / "models_cache.json").write_text(json.dumps({"models": [cached]}))
    if reject:
        monkeypatch.setenv("REJECT_CATALOG", "1")
    command = engine("codex", "<patch>\nFine -> Fine\n</patch>")
    for _ in range(2):
        out, _, _ = await dictate(
            tmp_path, capsys, Backend(["Fine."]), {"engine": "codex", "command": command}
        )
        assert out == "Fine.\n"
    calls = engine.calls()
    turns = [c for c in calls if c["message"]]
    # Each recording gets its own thread and warm-up turn on the same process.
    assert len({c["pid"] for c in calls}) == 1
    assert [c["thread"] for c in turns] == ["thread-1"] * 2 + ["thread-2"] * 2
    assert [c["unsubscribed"] for c in calls if not c["message"]] == ["thread-1", "thread-2"]
    argv = calls[0]["argv"]
    assert {"features.hooks=false", "features.plugins=false"} <= set(argv)
    assert {"mcp_servers.docs.enabled=false", 'mcp_servers."my.tools".enabled=false'} <= set(argv)
    catalog = [a.partition("=")[2] for a in argv if a.startswith("model_catalog_json=")]
    if reject:
        # A Codex version that cannot read the catalog runs with its own.
        assert catalog == []
    else:
        (entry,) = json.loads(Path(json.loads(catalog[0])).read_text())["models"]
        assert entry["tool_mode"] == "default" and entry["multi_agent_version"] == "disabled"
        assert entry["base_instructions"] == "x"


@pytest.mark.asyncio
async def test_codex_runs_in_its_own_home_that_shares_the_login(tmp_path, capsys, engine):
    home = Path(os.environ["CODEX_HOME"])
    home.mkdir()
    (home / "auth.json").write_text("{}")
    (home / "AGENTS.md").write_text("Always answer in French.")
    (home / "config.toml").write_text('[mcp_servers.docs]\ncommand = "docs"\n')
    command = engine("codex", "<patch>\n</patch>")
    await dictate(tmp_path, capsys, Backend(["Fine."]), {"engine": "codex", "command": command})
    call = engine.calls()[0]
    # The user's AGENTS.md, hooks, and configuration stay in their own home.
    isolated = Path(os.environ["XDG_RUNTIME_DIR"]) / "voxmasq" / "codex-home"
    assert call["home"] == str(isolated)
    assert (isolated / "auth.json").readlink() == home / "auth.json"
    assert not any(arg.startswith("mcp_servers.") for arg in call["argv"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tiers, speed, tier",
    [
        (["priority"], "fast", "priority"),
        (["priority", "ultrafast"], "ultrafast", "ultrafast"),
        # Codex would silently drop a tier the plan lacks and run at standard speed.
        (["priority"], "ultrafast", "priority"),
        (["priority", "ultrafast"], "standard", "default"),
        ([], "fast", "default"),
    ],
)
async def test_codex_requests_the_fastest_tier_the_plan_offers(
    tmp_path, capsys, engine, monkeypatch, tiers, speed, tier
):
    monkeypatch.setenv("TIERS", json.dumps(tiers))
    command = engine("codex", "<patch>\n</patch>")
    config = Config(correction={"engine": "codex", "command": command, "speed": speed})
    assert await correct(config, tmp_path / "config.toml", "Fine.") == 0
    assert engine.calls()[0]["tier"] == tier
    report = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert report["correction_tier"] == tier
    assert correction.CODEX["server"] is None


@pytest.mark.asyncio
async def test_failed_codex_turn_delivers_the_draft(tmp_path, capsys, engine, monkeypatch):
    monkeypatch.setenv("FAIL_TURN", "You've hit your usage limit.")
    command = engine("codex", "<patch>\nKeep -> Lose\n</patch>")
    out, result, _ = await dictate(
        tmp_path, capsys, Backend(["Keep this draft."]), {"engine": "codex", "command": command}
    )
    assert out == "Keep this draft.\n"
    assert result["correction_error"] == "You've hit your usage limit."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model, speed, tier",
    [
        ("openai/gpt-6.1-sol", "ultrafast", "ultrafast"),
        ("openai-codex/gpt-6-astra", "ultrafast", "ultrafast"),
        # The OpenAI API rejects ultrafast for other models.
        ("openai/gpt-6-sol", "ultrafast", "priority"),
        # The default; Codex lists only the priority tier for it.
        ("openai-codex/gpt-6.1-terra", "ultrafast", "priority"),
        ("openai/gpt-6.1-sol", "fast", "priority"),
        ("anthropic/claude-sonnet-5-5", "ultrafast", None),
    ],
)
async def test_pi_requests_ultrafast_only_from_models_that_have_it(
    tmp_path, capsys, engine, model, speed, tier
):
    command = engine("pi", "<patch>\n</patch>")
    config = Config(correction={"command": command, "model": model, "speed": speed})
    assert await correct(config, tmp_path / "config.toml", "Fine.") == 0
    assert engine.calls()[0]["tier_env"] == tier
    report = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert report.get("correction_tier") == tier


def test_terms_and_instructions_follow_a_cacheable_prefix():
    guild = {"guild": {"say": ["guild chat"], "at": "start"}}
    basic = Config(instructions=BASIC).corrector()["instructions"]
    prefix = os.path.commonprefix(
        [system_prompt(["Hyprland"], basic), system_prompt(["Keymasq", "NixOS"], guild)]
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
@pytest.mark.parametrize(
    "deltas, delay, waited_for, rest",
    [
        # A sentence sent while speaking is still being answered at stop.
        (EARLY, "DELAY", "turn", "Last won."),
        # Nothing was sent while speaking, and the warm-up is still running.
        (
            [*[""] * 12, "Batch won. ", "Still talking"],
            "WARMUP_DELAY",
            "warmup",
            "Batch won. Still talking.",
        ),
    ],
)
async def test_wait_at_stop_is_measured(
    tmp_path, capsys, engine, monkeypatch, deltas, delay, waited_for, rest
):
    command = engine("pi", WON)
    # The replay outpaces this delay, so the turn or the warm-up still runs at stop.
    monkeypatch.setenv(delay, "0.5")
    _, result, _ = await dictate(
        tmp_path, capsys, Backend(deltas, final="."), {"command": command}, seconds=4
    )
    assert result["correction_waited_for"] == waited_for
    assert result["correction_rest_characters"] == len(rest)
    timeline = result["timeline"]
    # Most of the 0.5 s remains at stop, so the rest goes out that much later.
    assert timeline["correction_sent"] - timeline["draft_final"] > 0.25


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
        # Only an instruction with a prompt allows a reply to rewrite the draft.
        ({}, "<text>Keep this text, send.</text>", "without an instruction to"),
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


TRANSLATE = {"say": ["translate to {language}"], "prompt": "Translate the text into {language}."}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "instructions, deltas, replies, drafts, out",
    [
        # Said in the first chunk, then named with every later one.
        (
            {"translate": TRANSLATE},
            ["Translate to English, guten Morgen. ", *[""] * 18, "Bis bald"],
            [
                (
                    "<text>Translate to English, good morning.</text>\n"
                    "<instructions>\ntranslate: Translate to English\n</instructions>"
                ),
                "<text>See you soon.</text>\n<instructions>\n</instructions>",
            ],
            [
                "<draft>Translate to English, guten Morgen.</draft>",
                "<modifiers>\ntranslate: Translate to English\n</modifiers>\n<draft>Bis bald.</draft>",
            ],
            "good morning. See you soon.\n",
        ),
        # Heard after a chunk went out early: the whole dictation goes again in one turn.
        (
            {"path": {"say": ["path"], "prompt": "Write it as a path.", "stream": False}},
            ["Path, copy, home Anna. ", *[""] * 18, "Projects"],
            [
                (
                    "<text>Path, copy, /home/anna.</text>\n"
                    "<instructions>\npath: Path\ncopy: copy\n</instructions>"
                ),
                # The model leaves what it heard at the start out of its list this time.
                "<text>Path, copy, /home/anna/projects</text>\n<instructions>\n</instructions>",
            ],
            [
                "<draft>Path, copy, home Anna.</draft>",
                (
                    "<modifiers>\npath: Path\n</modifiers>\n"
                    "<draft complete>Path, copy, home Anna. Projects.</draft>"
                ),
            ],
            "/home/anna/projects\n",
        ),
        # Always on without being said; without streaming, nothing goes out early.
        (
            {"tidy": {"prompt": "Remove filler words.", "always": True, "stream": False}},
            ["Um, this works. ", *[""] * 18, "I think"],
            ["<text>This works, I think.</text>\n<instructions>\n</instructions>"],
            ["<draft>Um, this works. I think.</draft>"],
            "This works, I think.\n",
        ),
        # Chosen at start: named with every chunk like a spoken one.
        (
            {"tidy": {"prompt": "Remove filler words.", "always": True, "chosen": True}},
            ["Um, this works"],
            ["<text>This works.</text>\n<instructions>\n</instructions>"],
            [
                "<modifiers>\ntidy: chosen without words\n</modifiers>\n<draft>Um, this works.</draft>"
            ],
            "This works.\n",
        ),
    ],
)
async def test_prompts_change_the_whole_text(
    tmp_path, capsys, engine, instructions, deltas, replies, drafts, out
):
    command = engine("pi", replies)
    backend = Backend(deltas, final=".")
    printed, _, _ = await dictate(
        tmp_path, capsys, backend, {"command": command}, seconds=4, instructions=instructions
    )
    calls = engine.calls()
    assert [c["message"] for c in calls[1:]] == drafts
    assert printed == out
    argv = calls[0]["argv"]
    [rule] = [entry["prompt"] for entry in instructions.values()]
    assert rule in argv[argv.index("--system-prompt") + 1]


HEARD = "<instructions>\ntranslate: Translate to English\n</instructions>"
HEARD_SEND = "<instructions>\ntranslate: Translate to English\nsend: send\n</instructions>"
ENTER = ("keymasq", "<shortcut:shift+insert><wait:150><enter>")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "replies, deltas, sent",
    [
        # Applied to all of the text: pasted, and "send" presses Enter.
        (
            [f"<text>Translate to English, good morning, send.</text>\n{HEARD_SEND}"],
            ["Translate to English, guten Morgen, send"],
            [("clipboard", "good morning"), ENTER],
        ),
        # The first reply drops the instruction's phrase, so its rewrite is rejected; the
        # phrase is then matched exactly, and the text stays German.
        (
            [f"<text>Good morning.</text>\n{HEARD}", "Sure! Here you go."],
            ["Translate to English, guten Morgen. ", *[""] * 18, "Bis bald, send"],
            [("clipboard", "guten Morgen. Bis bald")],
        ),
        # A patch without an instruction list: the phrase is matched exactly, but
        # the model never applied the prompt.
        (
            ["<patch>\n</patch>"],
            ["Translate to English, guten Morgen, send"],
            [("clipboard", "guten Morgen")],
        ),
        # The phrase follows a lead-in the exact match cannot skip, and the rewrite
        # drops it, so the report is all that shows the instruction was said.
        (
            [f"<text>Good morning, send.</text>\n{HEARD_SEND}"],
            ["Okay, translate to English, guten Morgen, send"],
            [("clipboard", "Okay, translate to English, guten Morgen")],
        ),
        # A patch while the prompt applies: it needs the whole text.
        (
            [f"<patch>\n</patch>\n{HEARD_SEND}"],
            ["Translate to English, guten Morgen, send"],
            [("clipboard", "guten Morgen")],
        ),
    ],
)
async def test_text_a_spoken_prompt_did_not_fully_reach_is_only_copied(
    tmp_path, capsys, engine, delivered, replies, deltas, sent
):
    command = engine("pi", replies)
    await dictate(
        tmp_path,
        capsys,
        Backend(deltas, final="."),
        {"command": command},
        seconds=4,
        output="keymasq",
        keymasq={"session_socket": "/unused"},
        instructions={"translate": TRANSLATE},
    )
    # Otherwise the text is only copied: no paste, and no Enter for "send".
    assert delivered == sent


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resent",
    [
        # The resent dictation's turn fails before it names anything.
        "Sure! Here you go.",
        # Or it rewrites the text without the phrases said at the start.
        "<text>/home/anna/projects, send.</text>\n<instructions>\nsend: send\n</instructions>",
    ],
)
async def test_a_resent_dictation_keeps_the_instructions_heard_before(
    tmp_path, capsys, engine, delivered, resent
):
    first = "<text>Okay, path, /home/anna.</text>\n<instructions>\npath: path\n</instructions>"
    await dictate(
        tmp_path,
        capsys,
        Backend(["Okay, path, home Anna. ", *[""] * 18, "Projects, send"], final="."),
        {"command": engine("pi", [first, resent])},
        seconds=4,
        output="keymasq",
        keymasq={"session_socket": "/unused"},
        instructions={"path": {"say": ["path"], "prompt": "Write it as a path.", "stream": False}},
    )
    assert delivered == [("clipboard", "Okay, path, home Anna. Projects")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "said, sent",
    [
        # A short lead-in the model leaves out of its quote goes with the phrase.
        ("Okay, translate to English", "good morning"),
        # Further in, the phrase is text: the rewrite is dropped, the draft pasted.
        (
            "Okay so then translate to English",
            "Okay so then translate to English, guten Morgen",
        ),
    ],
)
async def test_a_prompt_phrase_counts_only_at_the_start(
    tmp_path, capsys, engine, delivered, said, sent
):
    command = engine("pi", f"<text>{said}, good morning, send.</text>\n{HEARD_SEND}")
    await dictate(
        tmp_path,
        capsys,
        Backend([f"{said}, guten Morgen, send"], final="."),
        {"command": command},
        output="keymasq",
        keymasq={"session_socket": "/unused"},
        instructions={"translate": TRANSLATE},
    )
    # Either way the text is pasted, and "send" presses Enter.
    assert delivered == [("clipboard", sent), ENTER]


@pytest.mark.asyncio
async def test_one_instruction_can_change_the_text_and_wrap_it(tmp_path, capsys, engine, delivered):
    party = {
        "say": ["party chat"],
        "before": "/p ",
        "after": "<enter>",
        "paste_shortcut": "ctrl+v",
        "prompt": "Translate the text into English.",
    }
    reply = (
        "<text>Party chat, good morning.</text>\n<instructions>\nparty: Party chat\n</instructions>"
    )
    await dictate(
        tmp_path,
        capsys,
        Backend(["Party chat, guten Morgen"], final="."),
        {"command": engine("pi", reply)},
        output="keymasq",
        keymasq={"session_socket": "/unused"},
        instructions={"party": party},
    )
    assert delivered == [
        ("clipboard", "good morning."),
        ("keymasq", "/p <shortcut:ctrl+v><wait:150><enter>"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("answered", [False, True])
async def test_replies_for_chunks_a_revision_dropped_do_not_count(engine, monkeypatch, answered):
    # The first chunk's reply names the instruction, but a revision drops the chunk while
    # the turn runs or after it answered; the whole draft's reply then names none.
    command = engine("pi", [f"<text>Good.</text>\n{HEARD}", "<patch>\n</patch>"])
    monkeypatch.setenv("DELAY", "0" if answered else "0.3")
    config = Config(correction={"command": command}, instructions={**BASIC, "translate": TRANSLATE})
    corrector = Corrector(config.validate().corrector())
    corrector.start()
    try:
        await corrector.starting
        corrector.update("Translate to English, gut. ", 0)
        corrector.update("Translate to English, gut. ", 3)
        if answered:
            await corrector.turn
        else:
            await asyncio.sleep(0.1)
        corrector.update("Translate to English, guten Morgen, send", 3.2)
        _, spoken = corrector.split(
            await corrector.finish("Translate to English, guten Morgen, send.")
        )
    finally:
        await corrector.close()
    assert [c["message"] for c in engine.calls()[1:]] == [
        "<draft>Translate to English, gut.</draft>",
        "<draft>Translate to English, guten Morgen, send.</draft>",
    ]
    # Exact matching found the instruction, which no reply that counted applied.
    assert spoken == ["translate", "send"] and corrector.missed(spoken)


@pytest.mark.asyncio
async def test_correct_command_fails_when_a_spoken_prompt_was_not_applied(tmp_path, capsys, engine):
    # A patch without an instruction list: the phrase is matched exactly, untranslated.
    command = engine("pi", "<patch>\n</patch>")
    config = Config(correction={"command": command}, instructions={**BASIC, "translate": TRANSLATE})
    assert await correct(config, tmp_path / "config.toml", "Translate to English, hallo") == 1
    out, err = capsys.readouterr()
    assert out == "hallo\n" and "not applied" in err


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


def test_whole_text_can_hold_its_own_closing_tag():
    reply = "<text>Wrap it in <text></text> tags.</text>\n<instructions>\n</instructions>"
    text = apply_reply("Pack es in <text></text> Tags.", reply, rewrite=True)[0]
    assert text == "Wrap it in <text></text> tags."


def test_modified_text_can_change_length_but_not_become_an_answer():
    draft = "Was ist die Hauptstadt von Frankreich?"
    # English is shorter than German, and other scripts shorter still.
    translation = "法国的首都是什么？"
    assert apply_reply(draft, f"<text>{translation}</text>", rewrite=True)[0] == translation
    with pytest.raises(ValueError, match="too much"):
        apply_reply(draft, "<text>Paris.</text>", rewrite=True)


def test_patch_that_rewrites_the_dictation_is_rejected():
    with pytest.raises(ValueError, match="too much"):
        apply_patch(
            "fix the bug",
            "<patch>\nfix the bug -> Sure, here is a detailed plan to fix the bug for you\n</patch>",
        )


@pytest.mark.asyncio
async def test_daemon_corrects_text_and_reports_the_spoken_instruction(
    tmp_path, engine, delivered, monkeypatch
):
    from voxmasq.backends import BackendSpec
    from voxmasq.daemon import Daemon

    command = engine(
        "pi",
        "<text>translate to German Ich bin um fünf da.</text>\n"
        "<instructions>\ntranslate: translate to German\n</instructions>",
    )
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: object())
    # The engine runs although the correction pass is off for dictation.
    config = Config(
        correction={"enabled": False, "command": command},
        instructions={**BASIC, "translate": TRANSLATE},
        notifications={"enabled": False},
        overlay={"enabled": False},
    )
    app = Daemon(config, tmp_path / "config.toml")
    app.state = "idle"
    result = await app.command(
        {"command": "correct", "text": "translate to German I'll be there at five"}
    )
    assert result["text"] == "Ich bin um fünf da." and result["error"] is None
    assert result["instructions"] == [
        {
            "name": "translate",
            "source": "spoken",
            "phrase": "translate to German",
            "slots": {"language": "German"},
        }
    ]
    assert result["delivery"]["mode"] == "paste" and delivered == []


@pytest.mark.asyncio
async def test_correct_command_applies_a_chosen_instruction_with_its_slot(tmp_path, capsys, engine):
    reply = "<text>Je serai là à cinq heures.</text>\n<instructions>\n</instructions>"
    command = engine("pi", reply)
    config = Config(correction={"command": command}, instructions={**BASIC, "translate": TRANSLATE})
    path = tmp_path / "config.toml"
    choice = ["translate:language=French"]
    assert await correct(config, path, "I'll be there at five", choice, as_json=True) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["text"] == "Je serai là à cinq heures."
    assert result["instructions"] == [
        {"name": "translate", "source": "chosen", "slots": {"language": "French"}}
    ]
    # The model was told the value, as with `start --with`.
    assert any("into French" in (call.get("system") or str(call)) for call in engine.calls())


def test_parse_suggested_terms_cleans_deduplicates_and_excludes_existing():
    from voxmasq.correction import parse_suggested_terms

    reply = """Here are the terms:
<terms>
- WeakAuras
1. Mythic+
• weakauras
#comment
Raider.IO
ExistingTerm
  Orgrimmar
</terms>
"""
    assert parse_suggested_terms(reply, existing=["existingterm"]) == [
        "WeakAuras",
        "Mythic+",
        "Raider.IO",
        "Orgrimmar",
    ]
    assert parse_suggested_terms(reply, existing=["existingterm"], limit=2) == [
        "WeakAuras",
        "Mythic+",
    ]
    with pytest.raises(ValueError, match="<terms>"):
        parse_suggested_terms("WeakAuras\nMythic+\n")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["pi", "claude", "codex"])
async def test_suggest_terms_queries_correction_harness_without_warmup(kind, engine):
    from voxmasq.correction import retire, suggest_terms

    command = engine(kind, "<terms>\nWeakAuras\nMythic+\nRaider.IO\n</terms>")
    config = Config(correction={"enabled": False, "engine": kind, "command": command})
    try:
        terms = await suggest_terms(
            config, "World of Warcraft Mythic+ and addons", existing=["Mythic+"], count=20
        )
    finally:
        await retire()
    assert terms == ["WeakAuras", "Raider.IO"]
    calls = engine.calls()
    # One-shot turn without the dictation warmup message or pi's shared session id.
    assert not any("Setup check:" in str(call) for call in calls)
    if kind == "pi":
        assert all("--session-id" not in (call.get("argv") or []) for call in calls)


@pytest.mark.asyncio
async def test_correct_command_merges_selected_term_lists(tmp_path, capsys, engine):
    reply = "<patch>\n</patch>\n<instructions>\n</instructions>"
    command = engine("pi", reply)
    terms = tmp_path / "terms"
    terms.mkdir()
    (terms / "default.txt").write_text("Voxmasq\n")
    (terms / "wow.txt").write_text("WeakAuras\n")
    config = Config(correction={"command": command})
    assert (
        await correct(config, tmp_path / "config.toml", "Check WeakAuras", term_lists=["wow"]) == 0
    )
    assert capsys.readouterr().out == "Check WeakAuras\n"
    system_calls = [str(call) for call in engine.calls()]
    assert any("WeakAuras, Voxmasq" in call for call in system_calls)
