import shlex
import tomllib
from unittest.mock import AsyncMock

import pytest

from voxmasq import cli
from voxmasq.keymasq import install_superkey


def test_install_superkey(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    executable = tmp_path / "profile with spaces/bin/voxmasq"
    monkeypatch.setattr("voxmasq.locations.shutil.which", lambda name: str(executable))
    path, created = install_superkey()
    assert created
    assert path == tmp_path / "config/keymasq/superkeys/voxmasq.toml"
    definition = tomllib.loads(path.read_text())
    assert definition["name"] == "Voxmasq"
    assert definition["mode"] == "overload"
    for slot, arguments in (("overload_down", ["start"]), ("overload_up", ["stop", "--wait"])):
        (action,) = definition["actions"][slot]
        assert action["action"] == "exec"
        assert shlex.split(action["cmd"]) == [str(executable), *arguments]


def test_existing_superkey_is_preserved(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = tmp_path / "keymasq/superkeys/voxmasq.toml"
    path.parent.mkdir(parents=True)
    original = '# User-customized definition\nname = "My dictation"\n'
    path.write_text(original)
    assert install_superkey() == (path, False)
    assert path.read_text() == original


def test_default_paths(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr("voxmasq.locations.shutil.which", lambda name: None)
    path, created = install_superkey()
    assert created
    assert path == tmp_path / ".config/keymasq/superkeys/voxmasq.toml"
    definition = tomllib.loads(path.read_text())
    command = definition["actions"]["overload_down"][0]["cmd"]
    # Without an installed voxmasq, Keymasq finds it on PATH.
    assert shlex.split(command) == ["voxmasq", "start"]


@pytest.mark.asyncio
@pytest.mark.parametrize("config_result", [0, 1])
async def test_setup_installs_only_after_configuration_succeeds(
    monkeypatch, tmp_path, config_result
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "prompt", lambda label, default: default)
    monkeypatch.setattr(cli, "configure_fields", lambda *args: None)
    monkeypatch.setattr(cli, "choose_setup", AsyncMock())
    monkeypatch.setattr(cli, "use_setup", AsyncMock())
    monkeypatch.setattr(cli, "choose_microphone", AsyncMock())
    monkeypatch.setattr(cli, "apply_config", AsyncMock(return_value=config_result))
    monkeypatch.setattr(cli, "setup_service", AsyncMock())
    assert await cli.dispatch(cli.parser().parse_args(["setup"])) == config_result
    assert (tmp_path / "keymasq/superkeys/voxmasq.toml").exists() == (config_result == 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("installed", [True, False])
async def test_setup_warns_when_superkey_target_is_missing(
    monkeypatch, tmp_path, capsys, installed
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    target = str(tmp_path / "bin/voxmasq") if installed else None
    monkeypatch.setattr("voxmasq.locations.shutil.which", lambda name: target)
    monkeypatch.setattr(cli, "prompt", lambda label, default: default)
    monkeypatch.setattr(cli, "configure_fields", lambda *args: None)
    monkeypatch.setattr(cli, "choose_setup", AsyncMock())
    monkeypatch.setattr(cli, "use_setup", AsyncMock())
    monkeypatch.setattr(cli, "choose_microphone", AsyncMock())
    monkeypatch.setattr(cli, "apply_config", AsyncMock(return_value=0))
    monkeypatch.setattr(cli, "setup_service", AsyncMock())
    assert await cli.dispatch(cli.parser().parse_args(["setup"])) == 0
    assert ("not installed yet" in capsys.readouterr().err) == (not installed)
