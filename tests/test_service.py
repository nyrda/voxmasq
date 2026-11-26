import json
from pathlib import Path

import pytest

from voxmasq import cli, service

ROOT = Path(__file__).parent.parent


def test_unit_matches_the_packaged_unit():
    packaged = (ROOT / "packaging/systemd/voxmasq.service").read_text()
    assert service.TEMPLATE == packaged


@pytest.fixture
def systemctl(tmp_path, monkeypatch):
    """A systemctl that records its arguments."""
    log = tmp_path / "systemctl.log"
    program = tmp_path / "tools/systemctl"
    program.parent.mkdir()
    program.write_text(f'#!/bin/sh\necho "$*" >> {log}\necho enabled\n')
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}:/usr/bin:/bin")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return lambda: log.read_text().splitlines() if log.exists() else []


async def run(*argv):
    return await cli.dispatch(cli.parser().parse_args(["service", *argv]))


@pytest.mark.asyncio
async def test_install_and_uninstall_this_executable(systemctl, tmp_path, monkeypatch, capsys):
    program = tmp_path / "my apps/50%/bin/voxmasq"
    monkeypatch.setenv("VOXMASQ_EXECUTABLE", str(program))
    unit = tmp_path / "config/systemd/user/voxmasq.service"
    assert await run("install") == 0
    # Quoted for the space, with % escaped from systemd's specifiers.
    assert f'ExecStart="{tmp_path}/my apps/50%%/bin/voxmasq" daemon' in unit.read_text()
    assert systemctl() == [
        "--user daemon-reload",
        "--user enable voxmasq.service",
        "--user restart voxmasq.service",
    ]
    capsys.readouterr()
    assert await run("status") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["managed"] and report["current"]
    assert await run("uninstall") == 0
    assert not unit.exists()
    assert systemctl()[-2:] == ["--user disable --now voxmasq.service", "--user daemon-reload"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["install", "uninstall"])
async def test_a_unit_voxmasq_did_not_write_is_kept(action, systemctl, tmp_path, monkeypatch):
    monkeypatch.setenv("VOXMASQ_EXECUTABLE", "/usr/bin/voxmasq")
    unit = tmp_path / "config/systemd/user/voxmasq.service"
    unit.parent.mkdir(parents=True)
    # Home Manager links its unit from the Nix store.
    target = tmp_path / "store-unit"
    target.write_text("[Service]\nExecStart=/nix/store/x/bin/voxmasq daemon\n")
    unit.symlink_to(target)
    with pytest.raises(RuntimeError, match="not written by"):
        await run(action)
    assert unit.is_symlink() and systemctl() == []
    if action == "install":
        assert await run("install", "--force") == 0
        assert not unit.is_symlink() and "/usr/bin/voxmasq daemon" in unit.read_text()
