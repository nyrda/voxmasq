import asyncio
import dataclasses
import hashlib
import http.server
import json
import threading
from argparse import Namespace

import pytest

from voxmasq import daemon, models
from voxmasq.config import Config, save

DECODER = b"decoder weights " * 40000
ENCODER = b"encoder weights " * 20000


class Server(http.server.ThreadingHTTPServer):
    """Serves the test model's files with HTTP ranges, and misbehaves on request."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.files = {"decoder.gguf": DECODER, "mmproj-encoder.gguf": ENCODER}
        self.ranges = []
        # Bytes after which the first response breaks off, as a dropped connection.
        self.cut = None
        self.ignore_range = False
        # Set to hold every response until the test releases it.
        self.gate = None
        # Set to hold the first response after some bytes until the test releases it.
        self.stall = None


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        name = self.path.rsplit("/", 1)[-1]
        data = server.files[name]
        offset = 0
        header = self.headers.get("Range")
        server.ranges.append((name, header))
        if header and not server.ignore_range:
            offset = int(header.removeprefix("bytes=").removesuffix("-"))
        if server.gate:
            server.gate.wait(5)
        body = data[offset:]
        self.send_response(206 if offset else 200)
        if offset:
            self.send_header("Content-Range", f"bytes {offset}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if server.cut is not None:
            body, server.cut = body[: server.cut], None
        if server.stall:
            stall, server.stall = server.stall, None
            self.wfile.write(body[:200000])
            self.wfile.flush()
            stall.wait(5)
            body = body[200000:]
        self.wfile.write(body)


@pytest.fixture
def server(monkeypatch):
    server = Server()
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    monkeypatch.setenv("HF_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
    files = tuple(
        models.File(name, len(data), hashlib.sha256(data).hexdigest())
        for name, data in server.files.items()
    )
    model = models.Model("0.6b", "Qwen3-ASR 0.6B", "Small model", "test/model", "rev", files)
    monkeypatch.setattr(models, "MODELS", {**models.MODELS, "0.6b": model})
    yield server
    server.shutdown()
    server.server_close()


def visible():
    """The names in the models folder that the daemon and the backend look at."""
    root = models.root()
    return (
        sorted(p.name for p in root.iterdir() if not p.name.startswith("."))
        if root.exists()
        else []
    )


@pytest.mark.parametrize("ignore_range", [False, True])
def test_an_interrupted_download_resumes_and_installs_only_when_verified(server, ignore_range):
    server.cut = 300000
    events = []
    with pytest.raises(models.DownloadFailed, match="again to resume"):
        models.download("0.6b", progress=events.append)
    # A partial model is never visible.
    assert visible() == [] and models.installed() == []
    assert 0 < models.status("0.6b")["downloaded"] < models.MODELS["0.6b"].size
    # A server that ignores the range sends the whole file, which replaces the part.
    server.ignore_range = ignore_range
    path = models.download("0.6b", progress=events.append)
    assert path == models.path("0.6b") and visible() == ["0.6b"]
    assert (path / "decoder.gguf").read_bytes() == DECODER
    assert (path / "mmproj-encoder.gguf").read_bytes() == ENCODER
    assert server.ranges == [
        ("decoder.gguf", None),
        ("decoder.gguf", "bytes=300000-"),
        ("mmproj-encoder.gguf", None),
    ]
    assert events[-1].done == events[-1].total == models.MODELS["0.6b"].size
    assert "checking" in {event.phase for event in events}
    assert models.verify("0.6b") == []


def test_a_file_that_does_not_match_its_checksum_is_deleted(server):
    server.files["mmproj-encoder.gguf"] = ENCODER[:-1] + b"!"
    with pytest.raises(models.ChecksumMismatch):
        models.download("0.6b")
    assert visible() == []
    # The verified decoder is kept; the damaged file is fetched anew next time.
    server.files["mmproj-encoder.gguf"] = ENCODER
    models.download("0.6b")
    assert server.ranges[-1] == ("mmproj-encoder.gguf", None)
    assert [name for name, _ in server.ranges].count("decoder.gguf") == 1


def test_verify_reports_a_damaged_installed_file(server):
    path = models.download("0.6b")
    (path / "decoder.gguf").write_bytes(DECODER[:-1] + b"?")
    assert models.verify("0.6b") == ["decoder.gguf"]


@pytest.mark.asyncio
async def test_cancelling_keeps_the_partial_download_and_frees_the_lock(server):
    server.stall = stall = threading.Event()
    task = asyncio.create_task(models.download_async("0.6b"))
    # Cancel only once bytes are on disk: the server having sent them does not
    # mean the download thread has read them yet.
    async with asyncio.timeout(5):
        while models.status("0.6b")["downloaded"] == 0:
            await asyncio.sleep(0.01)
    task.cancel()
    # The thread notices at its next read.
    asyncio.get_running_loop().call_later(0.2, stall.set)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert visible() == [] and models.status("0.6b")["downloaded"] > 0
    # The thread has stopped, so a new download can take the lock and resume.
    await models.download_async("0.6b")
    assert server.ranges[1][1].startswith("bytes=")


def test_a_second_process_cannot_download_or_remove_the_same_model(server):
    server.gate = threading.Event()
    first = threading.Thread(target=models.download, args=("0.6b",))
    first.start()
    try:
        while not server.ranges:
            threading.Event().wait(0.01)
        with pytest.raises(models.Busy):
            models.download("0.6b")
        with pytest.raises(models.Busy):
            models.remove("0.6b", force=True)
    finally:
        server.gate.set()
        first.join()
    assert models.installed() == ["0.6b"]


def test_a_download_that_does_not_fit_fetches_nothing(server, monkeypatch):
    usage = type("Usage", (), {"free": models.MODELS["0.6b"].size})
    monkeypatch.setattr(models.shutil, "disk_usage", lambda path: usage)
    with pytest.raises(models.NotEnoughSpace, match="needs"):
        models.download("0.6b")
    assert server.ranges == []


@pytest.mark.asyncio
async def test_the_cli_refuses_to_remove_the_model_in_use(server, capsys):
    from voxmasq.model_cli import dispatch

    config = Config(backend="qwen-local", backends={"qwen-local": {"device": "cpu"}})
    download = Namespace(action="download", name="0.6b", json=True)
    assert await dispatch(download, config) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0]["event"] == "progress" and set(lines[0]) == {
        "event",
        "model",
        "phase",
        "file",
        "done",
        "total",
    }
    assert lines[-1] == {"event": "installed", "model": "0.6b", "path": str(models.path("0.6b"))}
    # Model auto on the CPU loads 0.6B.
    remove = Namespace(action="remove", name="0.6b", json=True, force=False)
    assert await dispatch(remove, config) == 1
    error = json.loads(capsys.readouterr().out)
    assert error["code"] == "in-use" and "--force" in error["message"]
    assert models.installed() == ["0.6b"]
    # Another backend does not use it.
    assert await dispatch(remove, Config(backend="voxtral-api")) == 0
    assert json.loads(capsys.readouterr().out) == {
        "event": "removed",
        "model": "0.6b",
        "removed": True,
    }
    assert visible() == []


@pytest.mark.asyncio
# With auto on the CPU, 1.7B being installed does not make 0.6B's absence fine.
@pytest.mark.parametrize("model, others", [("0.6b", []), ("auto", ["1.7b"])])
async def test_the_daemon_loads_a_model_downloaded_or_removed_while_it_runs(
    server, tmp_path, monkeypatch, model, others
):
    worker = tmp_path / "qwen-live-worker"
    worker.write_text("#!/bin/sh\nexit 1\n")
    worker.chmod(0o755)
    monkeypatch.setenv("VOXMASQ_QWEN_WORKER", str(worker))
    config = Config(
        backend="qwen-local",
        backends={"qwen-local": {"model": model, "device": "cpu"}},
        notifications={"enabled": False},
        overlay={"enabled": False},
        correction={"enabled": False},
    )
    for other in others:
        models.path(other).mkdir(parents=True)
    app = daemon.Daemon(config, tmp_path / "config.toml")
    save(config, app.path)
    shown = []
    monkeypatch.setattr(app.notifications, "show", lambda message, **_: shown.append(message))

    async def until(condition):
        async with asyncio.timeout(5):
            while not condition():
                await asyncio.sleep(0.01)

    task = asyncio.create_task(app.run())
    try:
        await until(lambda: app.state == "error")
        assert "voxmasq model download 0.6b" in app.error
        # Saved settings still apply while the model is missing.
        save(
            dataclasses.replace(config, correction={"enabled": False, "timeout_seconds": 30}),
            app.path,
        )
        await until(lambda: app.config.value("correction", "timeout_seconds") == 30)
        await until(lambda: (app.snapshot()["reload"] or {}).get("ok"))
        assert app.state == "error" and "voxmasq model download 0.6b" in app.error
        await models.download_async("0.6b")
        await until(lambda: app.state == "idle")
        assert app.error is None and "Qwen3-ASR 0.6B installed" in shown
        await asyncio.to_thread(models.remove, "0.6b", config=config, force=True)
        await until(lambda: app.state == "error")
        assert "voxmasq model download 0.6b" in app.error
    finally:
        app.shutdown.set()
        await task
