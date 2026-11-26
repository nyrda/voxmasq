import sys

import pytest

from voxmasq import locations

LOOKUPS = {
    "qwen-live-worker": ("VOXMASQ_QWEN_WORKER", locations.qwen_worker),
    "voxmasq-overlay": ("VOXMASQ_OVERLAY", locations.overlay),
}


@pytest.mark.parametrize("program", LOOKUPS)
@pytest.mark.parametrize(
    ("env", "private", "path", "found"),
    [
        # The override wins, then the private directory, then PATH.
        (True, True, True, "override"),
        (False, True, True, "private"),
        (False, False, True, "path"),
        (False, False, False, None),
    ],
)
def test_program_lookup(program, env, private, path, found, tmp_path, monkeypatch):
    variable, lookup = LOOKUPS[program]
    places = {
        "override": tmp_path / "override" / program,
        "private": tmp_path / "prefix/lib/voxmasq" / program,
        "path": tmp_path / "bin" / program,
    }
    for name, present in (("override", env), ("private", private), ("path", path)):
        if present:
            places[name].parent.mkdir(parents=True)
            places[name].write_text("#!/bin/sh\n")
            places[name].chmod(0o755)
    monkeypatch.setattr(locations, "prefixes", lambda: [tmp_path / "prefix"])
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    for other in ("VOXMASQ_QWEN_WORKER", "VOXMASQ_OVERLAY"):
        monkeypatch.delenv(other, raising=False)
    if env:
        monkeypatch.setenv(variable, str(places["override"]))
    assert lookup() == (str(places[found]) if found else None)


@pytest.mark.parametrize(("installed", "backend"), [(True, "qwen-local"), (False, "voxtral-api")])
def test_default_backend_follows_the_worker(installed, backend, tmp_path, monkeypatch):
    # Without a worker, a fresh configuration starts on a hosted backend.
    worker = tmp_path / "prefix/lib/voxmasq/qwen-live-worker"
    if installed:
        worker.parent.mkdir(parents=True)
        worker.write_text("#!/bin/sh\n")
        worker.chmod(0o755)
    monkeypatch.setattr(locations, "prefixes", lambda: [tmp_path / "prefix"])
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.delenv("VOXMASQ_DEFAULT_BACKEND")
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


def test_bundled_tools_come_first(tmp_path, monkeypatch):
    bundled = tmp_path / "bin/pw-record"
    bundled.parent.mkdir()
    bundled.write_text("#!/bin/sh\n")
    bundled.chmod(0o755)
    assert locations.tool("pw-record") == "pw-record"
    monkeypatch.setenv("VOXMASQ_TOOLS_DIR", str(bundled.parent))
    assert locations.tool("pw-record") == str(bundled)
    # A tool the installation does not bundle comes from PATH.
    assert locations.tool("wl-copy") == "wl-copy"
