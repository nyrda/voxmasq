import asyncio
import contextlib
import json

import pytest

from voxmasq.config import Config
from voxmasq.output import Output, Session, literal_text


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


@pytest.mark.asyncio
@pytest.mark.parametrize("revisable", [False, True])
async def test_cancel_drops_buffer_and_closes_owner_connection(tmp_path, revisable):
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
        output = await Output(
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
async def test_disconnect_fails_without_replaying(tmp_path, revisable):
    async def client(reader, writer):
        await reader.readline()
        writer.close()

    path = tmp_path / "session.sock"
    server = await asyncio.start_unix_server(client, path=path)
    async with server:
        output = await Output(Config(keymasq={"session_socket": str(path)})).open()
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
    output = await Output(Config(keymasq={"ordered": False, "session_socket": "/unused"})).open()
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
async def test_revisable_stdout_emits_only_final_once(capsys):
    output = await Output(Config(output="stdout")).open()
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
