import contextlib
import os
import signal

import pytest

from voxmasq import correction


@pytest.fixture(autouse=True)
def offline_tools(tmp_path_factory, monkeypatch):
    """Keep tests away from real model sessions, the overlay, and the clipboard."""
    directory = tmp_path_factory.mktemp("engines")
    for name in ("pi", "claude", "codex", "voxmasq-overlay", "wl-copy"):
        path = directory / name
        path.write_text("#!/bin/sh\nexit 1\n")
        path.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}:{os.environ['PATH']}")
    monkeypatch.setenv("VOXMASQ_OVERLAY", str(directory / "voxmasq-overlay"))
    # An installed Qwen worker or voxmasq stays out of the tests.
    monkeypatch.delenv("VOXMASQ_QWEN_WORKER", raising=False)
    monkeypatch.delenv("VOXMASQ_EXECUTABLE", raising=False)
    # Nor do the AppImage launcher's bundled tools and runtime.
    monkeypatch.delenv("VOXMASQ_TOOLS_DIR", raising=False)
    monkeypatch.delenv("VOXMASQ_APPDIR", raising=False)
    monkeypatch.setattr("voxmasq.locations.prefixes", list)
    # Models the user downloaded stay out of the tests, and no test reaches Hugging Face.
    monkeypatch.delenv("VOXMASQ_QWEN_MODELS", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(directory / "data"))
    monkeypatch.setenv("HF_ENDPOINT", "http://127.0.0.1:9")
    # Tests without an explicit backend use the local backend.
    monkeypatch.setenv("VOXMASQ_DEFAULT_BACKEND", "qwen-local")
    # Codex's settings and model cache, and the catalog Voxmasq writes, stay per test.
    monkeypatch.setenv("CODEX_HOME", str(directory / "codex-home"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(directory))
    yield
    server, correction.CODEX["server"] = correction.CODEX["server"], None
    # A test's Codex app server must not outlive its event loop.
    if server and server.process:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(server.process.pid, signal.SIGKILL)


@pytest.fixture
def delivered(monkeypatch):
    """What reaches the clipboard and Keymasq, in order."""
    from voxmasq import output

    sent = []

    async def copy(text):
        sent.append(("clipboard", text))

    class Session:
        async def connect(self, path):
            return self

        async def request(self, payload):
            sent.append(("keymasq", payload["text"]))
            return {"playback_id": "test"}

        async def completion(self, ident):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(output, "copy", copy)
    monkeypatch.setattr(output, "Session", Session)
    return sent
