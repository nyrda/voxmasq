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
async def test_cancel_drops_buffer_and_closes_owner_connection(tmp_path):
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
        output.append("first")
        await asyncio.wait_for(started.wait(), 2)
        output.append("must never type")
        await output.close()
        await asyncio.wait_for(disconnected.wait(), 2)
    assert len(received) == 1
    assert received[0]["ordered"] is False


@pytest.mark.asyncio
async def test_disconnect_fails_without_replaying(tmp_path):
    async def client(reader, writer):
        await reader.readline()
        writer.close()

    path = tmp_path / "session.sock"
    server = await asyncio.start_unix_server(client, path=path)
    async with server:
        output = await Output(Config(keymasq={"session_socket": str(path)})).open()
        try:
            output.append("hello")
            with pytest.raises(ConnectionError):
                await asyncio.wait_for(output.drain(), 2)
        finally:
            await output.close()
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
