import os

import pytest


@pytest.fixture(autouse=True)
def offline_tools(tmp_path_factory, monkeypatch):
    """Keep tests away from real model sessions, the overlay, and the clipboard."""
    directory = tmp_path_factory.mktemp("engines")
    for name in ("pi", "claude", "voxmasq-overlay", "wl-copy"):
        path = directory / name
        path.write_text("#!/bin/sh\nexit 1\n")
        path.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}:{os.environ['PATH']}")
    monkeypatch.delenv("VOXMASQ_OVERLAY", raising=False)
    # Tests without an explicit backend drive an append-only fake local worker.
    monkeypatch.setenv("VOXMASQ_DEFAULT_BACKEND", "voxtral-local")
