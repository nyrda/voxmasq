import sys

import pytest

from voxmasq import locations


@pytest.mark.parametrize(
    ("env", "private", "path", "found", "backend"),
    [
        # The override wins, then the private directory, then PATH.
        (True, True, True, "override", "qwen-local"),
        (False, True, True, "private", "qwen-local"),
        (False, False, True, "path", "qwen-local"),
        # Without a worker, a fresh configuration starts on a hosted backend.
        (False, False, False, None, "voxtral-api"),
    ],
)
def test_worker_lookup_and_default_backend(
    env, private, path, found, backend, tmp_path, monkeypatch
):
    places = {
        "override": tmp_path / "override/qwen-live-worker",
        "private": tmp_path / "prefix/lib/voxmasq/qwen-live-worker",
        "path": tmp_path / "bin/qwen-live-worker",
    }
    for name, present in (("override", env), ("private", private), ("path", path)):
        if present:
            places[name].parent.mkdir(parents=True)
            places[name].write_text("#!/bin/sh\n")
            places[name].chmod(0o755)
    monkeypatch.setattr(locations, "prefixes", lambda: [tmp_path / "prefix"])
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.delenv("VOXMASQ_DEFAULT_BACKEND")
    if env:
        monkeypatch.setenv("VOXMASQ_QWEN_WORKER", str(places["override"]))
    assert locations.qwen_worker() == (str(places[found]) if found else None)
    assert locations.default_backend() == backend


@pytest.mark.parametrize(
    "started", ["/venv/bin/voxmasq", "voxmasq", "/nix/store/x-voxmasq/bin/voxmasq"]
)
def test_executable_prefers_the_running_script(started, tmp_path, monkeypatch):
    script = tmp_path / "venv/bin/voxmasq"
    script.parent.mkdir(parents=True)
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    on_path = tmp_path / "profile/bin/voxmasq"
    monkeypatch.setattr(sys, "argv", [started.replace("/venv", str(tmp_path / "venv"))])
    monkeypatch.setattr(locations.shutil, "which", lambda name: str(on_path))
    # A bare name, or Nix's unwrapped store script, falls back to PATH, unresolved.
    expected = script if started.startswith("/venv") else on_path
    assert locations.executable() == expected
