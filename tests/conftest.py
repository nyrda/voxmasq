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
    monkeypatch.delenv("VOXMASQ_OVERLAY", raising=False)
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
