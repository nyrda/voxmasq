import asyncio
import contextlib
import json
import os

import pytest

from voxmasq.config import Config
from voxmasq.output import LiveOutput, Output, Session, literal_text


def test_literal_dictation_cannot_inject_controls():
    assert literal_text("say <enter>\n<shortcut:ctrl+l>\t\\<tab>") == (
        "say \\<enter> \\<shortcut:ctrl+l> \\\\<tab>"
    )


@pytest.mark.asyncio
async def test_completion_before_acceptance_and_other_events(tmp_path):
    async def client(reader, writer):
        await reader.readline()
        for message in (
            {"event": "config_reloaded", "status": "ok"},
            {"event": "macro_playback_finished", "playback_id": "a", "state": "completed"},
            {"status": "ok", "playback_id": "a", "state": "queued"},
        ):
            writer.write((json.dumps(message) + "\n").encode())
        await writer.drain()
        await reader.read()
        writer.close()

    path = tmp_path / "session.sock"
    server = await asyncio.start_unix_server(client, path=path)
    async with server:
        session = await Session().connect(path)
        try:
            reply = await session.request({"command": "type_text", "text": "hi"})
            assert (await session.completion(reply["playback_id"]))["state"] == "completed"
        finally:
            await session.close()


@pytest.fixture
def clipboard(tmp_path, monkeypatch):
    """A wl-copy stand-in that records each selection it was asked to own.

    Like the real tool, it leaves a background server holding its output streams.
    """
    log = tmp_path / "clipboard.log"
    tool = tmp_path / "bin" / "wl-copy"
    tool.parent.mkdir()
    tool.write_text(
        f'#!/bin/sh\n{{ printf "%s|" "$*"; cat; printf "\\n"; }} >> {log}\nsleep 30 &\n'
    )
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tool.parent}:{os.environ['PATH']}")
    return lambda: log.read_text().splitlines() if log.exists() else []


async def keymasq(path, received, *, complete=True):
    """Accept one tracked request; optionally report its completion."""

    async def client(reader, writer):
        received.append(json.loads(await reader.readline()))
        messages = [{"status": "ok", "playback_id": "one", "state": "queued"}]
        if complete:
            messages.append(
                {"event": "macro_playback_finished", "playback_id": "one", "state": "completed"}
            )
        for message in messages:
            writer.write((json.dumps(message) + "\n").encode())
        await writer.drain()
        await reader.read()
        writer.close()

    return await asyncio.start_unix_server(client, path=path)


GUILD = {"before": "<macro:Guild chat>"}
SEND = {"after": "<enter>"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "insert, instructions, text, copied, typed",
    [
        ("paste", [], "Run <enter>\nnow.", "Run <enter> now. ", "<shortcut:shift+insert>"),
        ("type", [], "Run <enter>\nnow.", "Run <enter> now. ", "Run \\<enter> now. "),
        # Instruction controls end the dictation, so no separating space is added.
        (
            "paste",
            [GUILD, SEND],
            "Hi.",
            "Hi.",
            "<macro:Guild chat><shortcut:shift+insert><wait:150><enter>",
        ),
        # An instruction can paste with its own shortcut and wait, as in a game's chat.
        (
            "type",
            [
                {"before": "/p ", "insert": "paste", "paste_shortcut": "ctrl+v"},
                {"paste_settle_ms": 40},
                SEND,
            ],
            "Hi.",
            "Hi.",
            "/p <shortcut:ctrl+v><wait:40><enter>",
        ),
        ("paste", [{"insert": "type"}, SEND], "a <b>", "a <b>", "a \\<b><enter>"),
        ("paste", [SEND], "", None, "<enter>"),
        # Clipboard mode sends nothing to Keymasq, not even instruction controls.
        ("type", [GUILD, {"insert": "clipboard"}], "Hi.", "Hi.", None),
        ("clipboard", [], "Hi.", "Hi.", None),
    ],
)
async def test_final_transcript_is_copied_then_inserted(
    tmp_path, clipboard, insert, instructions, text, copied, typed
):
    received = []
    path = tmp_path / "session.sock"
    async with await keymasq(path, received):
        output = Output(Config(keymasq={"session_socket": str(path), "insert": insert}))
        try:
            await asyncio.wait_for(output.deliver(text, instructions), 2)
        finally:
            await output.close()
    # Both selections hold the text before Keymasq presses the paste shortcut.
    selections = ("--type", "--primary --type")
    assert clipboard() == (
        [f"{flags} text/plain;charset=utf-8|{copied}" for flags in selections] if copied else []
    )
    assert [(r["text"], r["track"], r["ordered"]) for r in received] == (
        [(typed, True, True)] if typed else []
    )
    assert output.chars == len(copied or "")


@pytest.mark.asyncio
async def test_an_instruction_can_hold_keys_longer_for_a_game(tmp_path, clipboard):
    received = []
    path = tmp_path / "session.sock"
    party = {"before": "/p ", "after": "<enter>", "down_ms": 20, "pause_ms": 15}
    async with await keymasq(path, received):
        for instructions in ([party], [party, {"pause_ms": 5}], []):
            output = Output(Config(keymasq={"session_socket": str(path), "down_ms": 3}))
            try:
                await asyncio.wait_for(output.deliver("Hi.", instructions), 2)
            finally:
                await output.close()
    # The last instruction that sets one wins; without one, [keymasq]'s apply.
    assert [(r["down_ms"], r["pause_ms"]) for r in received] == [(20, 15), (20, 5), (3, 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "insert, typed",
    [("paste", ["Hello.<enter>"]), ("type", ["Hello.<enter>"]), ("clipboard", None)],
)
async def test_a_failed_clipboard_still_types_the_dictation(tmp_path, monkeypatch, insert, typed):
    """Without a clipboard, pasting types the text instead; clipboard-only delivery
    has no other way to deliver it and says so."""
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    received = []
    path = tmp_path / "session.sock"
    async with await keymasq(path, received):
        output = Output(Config(keymasq={"session_socket": str(path), "insert": insert}))
        try:
            if typed is None:
                with pytest.raises(RuntimeError, match="WAYLAND_DISPLAY is not set.*not delivered"):
                    await asyncio.wait_for(output.deliver("Hello.", [SEND]), 2)
            else:
                await asyncio.wait_for(output.deliver("Hello.", [SEND]), 2)
        finally:
            await output.close()
    assert [r["text"] for r in received] == (typed or [])
    if typed:
        assert output.inserted == "type"
        assert "WAYLAND_DISPLAY is not set" in output.warning


@pytest.mark.asyncio
async def test_missing_or_timed_out_wl_copy_falls_back_to_typing(tmp_path, monkeypatch):
    from voxmasq import output as module

    received = []
    path = tmp_path / "session.sock"

    async def missing(*args, **kwargs):
        raise FileNotFoundError("wl-copy")

    monkeypatch.setattr(module.asyncio, "create_subprocess_exec", missing)
    async with await keymasq(path, received):
        out = Output(Config(keymasq={"session_socket": str(path), "insert": "paste"}))
        try:
            await asyncio.wait_for(out.deliver("Hello.", [SEND]), 2)
        finally:
            await out.close()
    assert [r["text"] for r in received] == ["Hello.<enter>"]
    assert out.inserted == "type"
    assert "wl-copy is not installed" in out.warning

    # A hung wl-copy also falls back to typing instead of failing delivery.
    received.clear()

    class HungProcess:
        returncode = None

        class Stdin:
            def write(self, data):
                pass

            async def drain(self):
                pass

            def close(self):
                pass

        stdin = Stdin()

        async def wait(self):
            if self.returncode is None:
                raise TimeoutError
            return self.returncode

        def terminate(self):
            self.returncode = -15

        def kill(self):
            self.returncode = -9

    async def hung(*args, **kwargs):
        return HungProcess()

    monkeypatch.setattr(module.asyncio, "create_subprocess_exec", hung)
    async with await keymasq(path, received):
        out = Output(Config(keymasq={"session_socket": str(path), "insert": "paste"}))
        try:
            await asyncio.wait_for(out.deliver("Hello.", [SEND]), 2)
        finally:
            await out.close()
    assert [r["text"] for r in received] == ["Hello.<enter>"]
    assert out.inserted == "type"
    assert "timed out" in out.warning


@pytest.mark.asyncio
async def test_primary_selection_failure_keeps_standard_clipboard_paste(tmp_path, monkeypatch):
    log = tmp_path / "clipboard.log"
    wl = tmp_path / "bin" / "wl-copy"
    wl.parent.mkdir()
    wl.write_text(
        f'#!/bin/sh\n'
        f'for arg in "$@"; do\n'
        f'  if [ "$arg" = "--primary" ]; then\n'
        f'    echo "primary selection unsupported" >&2\n'
        f'    exit 1\n'
        f'  fi\n'
        f'done\n'
        f'cat >> {log}\n'
    )
    wl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{wl.parent}:{os.environ['PATH']}")

    received = []
    path = tmp_path / "session.sock"
    async with await keymasq(path, received):
        out = Output(Config(keymasq={"session_socket": str(path), "insert": "paste"}))
        try:
            await asyncio.wait_for(out.deliver("Hello."), 2)
        finally:
            await out.close()
    assert log.read_text() == "Hello. "
    assert [r["text"] for r in received] == ["<shortcut:shift+insert>"]
    assert out.inserted == "paste"
    assert out.warning is None

    # Clipboard-only delivery also succeeds when only --primary fails.
    clip_only = Output(Config(keymasq={"session_socket": str(path), "insert": "clipboard"}))
    await asyncio.wait_for(clip_only.deliver("Again."), 2)
    assert clip_only.inserted == "clipboard"
    assert clip_only.warning is None


@pytest.mark.asyncio
async def test_unavailable_keymasq_leaves_transcript_on_clipboard(tmp_path, clipboard):
    output = Output(Config(keymasq={"session_socket": str(tmp_path / "missing.sock")}))
    with pytest.raises(RuntimeError, match="on the clipboard"):
        await output.deliver("Hello.")
    assert clipboard()[0].endswith("|Hello. ")


@pytest.mark.asyncio
async def test_cancel_during_playback_closes_owner_connection(tmp_path, clipboard):
    received = []
    path = tmp_path / "session.sock"
    async with await keymasq(path, received, complete=False):
        output = Output(Config(keymasq={"session_socket": str(path)}))
        task = asyncio.create_task(output.deliver("hello"))
        async with asyncio.timeout(2):
            while not received:
                await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await output.close()
        assert output.session is None
    assert len(received) == 1


@pytest.mark.asyncio
async def test_disconnect_fails_without_replaying(tmp_path, clipboard):
    requests = []

    async def client(reader, writer):
        requests.append(await reader.readline())
        writer.close()

    path = tmp_path / "session.sock"
    server = await asyncio.start_unix_server(client, path=path)
    async with server:
        output = Output(Config(keymasq={"session_socket": str(path)}))
        try:
            with pytest.raises(RuntimeError, match="disconnected"):
                await asyncio.wait_for(output.deliver("hello"), 2)
        finally:
            await output.close()
    assert len(requests) == 1
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


@pytest.mark.asyncio
async def test_stdout_prints_final_transcript_once(capsys):
    output = Output(Config(output="stdout"))
    await output.deliver("correct")
    assert capsys.readouterr().out == "correct\n"
    assert output.chars == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("revisable", [False, True])
async def test_live_cancel_drops_buffer_and_closes_owner_connection(tmp_path, revisable):
    started = asyncio.Event()
    disconnected = asyncio.Event()
    received = []

    async def client(reader, writer):
        received.append(json.loads(await reader.readline()))
        writer.write(b'{"status":"ok","playback_id":"one","state":"queued"}\n')
        await writer.drain()
        started.set()
        assert await reader.read() == b""
        disconnected.set()
        writer.close()

    path = tmp_path / "session.sock"
    server = await asyncio.start_unix_server(client, path=path)
    async with server:
        output = await LiveOutput(
            Config(keymasq={"session_socket": str(path), "ordered": False})
        ).open()
        update = output.replace if revisable else output.append
        update("first")
        await asyncio.wait_for(started.wait(), 2)
        update("must never type")
        await output.close()
        await asyncio.wait_for(disconnected.wait(), 2)
    assert len(received) == 1
    assert received[0]["ordered"] is revisable


@pytest.mark.asyncio
@pytest.mark.parametrize("revisable", [False, True])
async def test_live_disconnect_fails_without_replaying(tmp_path, revisable):
    async def client(reader, writer):
        await reader.readline()
        writer.close()

    path = tmp_path / "session.sock"
    server = await asyncio.start_unix_server(client, path=path)
    async with server:
        output = await LiveOutput(Config(keymasq={"session_socket": str(path)})).open()
        try:
            update = output.replace if revisable else output.append
            update("hello")
            with pytest.raises(ConnectionError):
                await asyncio.wait_for(output.drain(), 2)
        finally:
            await output.close()
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


@pytest.mark.asyncio
async def test_revision_patches_wait_for_completion_and_coalesce(monkeypatch):
    from voxmasq import output as module

    received = []
    accepted = asyncio.Queue()
    completions = asyncio.Queue()

    class Peer:
        async def connect(self, path):
            return self

        async def request(self, payload):
            received.append(payload)
            await accepted.put(len(received))
            return {"status": "ok", "playback_id": str(len(received))}

        async def completion(self, playback_id):
            assert await completions.get() == playback_id

        async def close(self):
            pass

    monkeypatch.setattr(module, "Session", Peer)
    output = await LiveOutput(
        Config(keymasq={"ordered": False, "session_socket": "/unused"})
    ).open()
    try:
        output.replace("Send it to Mark.")
        assert await asyncio.wait_for(accepted.get(), 1) == 1
        output.replace("Send it to Mary.")
        output.replace("Send it to Martin. <enter>")
        await completions.put("1")
        assert await asyncio.wait_for(accepted.get(), 1) == 2
        assert received[1]["text"] == "<backspace:2>tin. \\<enter>"
        assert all(p["ordered"] and p["track"] for p in received)
        # A shorter final can arrive while the correction is still playing.
        output.replace("Send it.", final=True)
        await completions.put("2")
        assert await asyncio.wait_for(accepted.get(), 1) == 3
        assert received[2]["text"] == "<backspace:19>."
        await completions.put("3")
        await asyncio.wait_for(output.drain(), 1)
        assert output.chars == len("Send it.")
        assert len(received) == 3
    finally:
        await output.close()


def test_large_deletion_and_literal_replacement():
    from voxmasq.output import suffix_patch

    assert suffix_patch("x" * 205, "<shortcut:ctrl+a>") == (
        "<backspace:100><backspace:100><backspace:5>\\<shortcut:ctrl+a>"
    )
    assert suffix_patch("hello", "") == "<backspace:5>"
    assert suffix_patch("é", "ê") == "<backspace:1>ê"
    assert suffix_patch("same", "same") == ""


@pytest.mark.asyncio
async def test_live_revisable_stdout_emits_only_final_once(capsys):
    output = await LiveOutput(Config(output="stdout")).open()
    try:
        output.replace("wrong")
        await output.drain()
        assert capsys.readouterr().out == ""
        output.replace("correct", final=True)
        await output.drain()
        output.replace("correct", final=True)
        await output.drain()
        assert capsys.readouterr().out == "correct"
        assert output.chars == 7
    finally:
        await output.close()
