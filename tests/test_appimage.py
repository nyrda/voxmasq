"""The AppImage launcher's interface as the settings app uses it."""

import os
import textwrap

import pytest

from voxmasq import appimage

STATUS = """\
integration_version=1
version=0.5.0
launch={launch}
installed={installed}
installed_version={installed_version}
wrapper=/home/user/.local/bin/voxmasq
wrapper_state={wrapper_state}
bin_dir_on_path=yes
update_signing_key=yes
missing_install_tools=
missing_update_tools=gpg
architecture=x86_64
"""


def appdir(tmp_path, integration="1"):
    folder = tmp_path / "AppDir"
    (folder / appimage.ASSETS).mkdir(parents=True)
    (folder / appimage.ASSETS / "integration-version").write_text(f"{integration}\n")
    return folder


def test_only_an_appimage_with_this_install_layout_has_a_launcher(tmp_path):
    folder = appdir(tmp_path)
    env = {"VOXMASQ_LAUNCHER": "/home/user/Voxmasq.AppImage", "VOXMASQ_APPDIR": str(folder)}
    assert appimage.detect(env) == appimage.Launcher("/home/user/Voxmasq.AppImage", str(folder))
    # Nix, a distribution package, or a wheel: nothing to install or update.
    assert appimage.detect({}) is None
    # A launcher of another layout would not understand these commands.
    other = appdir(tmp_path / "other", integration="2")
    assert appimage.detect({**env, "VOXMASQ_APPDIR": str(other)}) is None


@pytest.mark.parametrize(
    ("launch", "installed", "installed_version", "wrapper_state", "wanted"),
    [
        ("appimage", "no", "", "missing", "install"),
        ("appimage", "yes", "0.5.0", "managed", "open"),
        ("appimage", "yes", "0.4.0", "managed", "other"),
        # An install cut off before its command was written is repaired.
        ("appimage", "yes", "0.5.0", "missing", "install"),
        # The installed runtime opens the settings as any installation.
        ("installed", "yes", "0.5.0", "managed", None),
    ],
)
def test_a_loose_appimage_asks_to_install_or_open_the_installed_one(
    launch, installed, installed_version, wrapper_state, wanted
):
    status = appimage.parse_status(
        STATUS.format(
            launch=launch,
            installed=installed,
            installed_version=installed_version,
            wrapper_state=wrapper_state,
        )
    )
    assert appimage.need(status) == wanted
    assert status.missing_update_tools == ("gpg",)
    assert status.updates == (launch == "installed")
    assert appimage.parse_status("error: HOME is not set") is None


def test_update_checks_once_a_day_and_remember_what_they_found(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert appimage.check_due(now=1000)
    found = appimage.Update("0.5.0", "0.6.0", True, appimage.RELEASES_PAGE)
    appimage.checked(found, now=1000)
    # The next start shows the update again without asking GitHub.
    assert appimage.last_check() == (1000, found)
    assert not appimage.check_due(now=1000 + appimage.CHECK_SECONDS - 1)
    assert appimage.check_due(now=1000 + appimage.CHECK_SECONDS)
    # A clock set back does not stop checks for good.
    assert appimage.check_due(now=10)


@pytest.mark.asyncio
async def test_the_launcher_runs_in_the_users_environment_with_its_steps(tmp_path, monkeypatch):
    folder = appdir(tmp_path)
    launcher = tmp_path / "voxmasq"
    launcher.write_text(
        textwrap.dedent(
            """\
            #!/bin/sh
            echo "==> Copying the Voxmasq runtime"
            echo "args=$*"
            echo "pythonhome=${PYTHONHOME:-unset} executable=${VOXMASQ_EXECUTABLE:-unset}"
            echo "path=$PATH"
            echo "error: cannot write in /home/user/.local/share" >&2
            exit 3
            """
        )
    )
    launcher.chmod(0o755)
    monkeypatch.setenv("VOXMASQ_APPDIR", str(folder))
    monkeypatch.setenv("PYTHONHOME", str(folder))
    monkeypatch.setenv("PATH", f"{folder}/bin:{os.environ['PATH']}")
    monkeypatch.setenv("VOXMASQ_EXECUTABLE", "/home/user/Voxmasq.AppImage")
    steps = []
    code, lines = await appimage.run(
        appimage.Launcher(str(launcher), str(folder)),
        "--install",
        on_line=lambda line: steps.append(appimage.step(line)),
    )
    assert code == 3
    assert steps[0] == "Copying the Voxmasq runtime"
    assert "args=--install" in lines
    # Nothing the running AppImage set for its own Python reaches the launcher.
    assert "pythonhome=unset executable=unset" in lines
    assert f"{folder}/bin" not in next(line for line in lines if line.startswith("path="))
    assert appimage.failure(code, lines) == "Cannot write in /home/user/.local/share"


def test_an_update_check_names_the_release():
    update = appimage.parse_update(
        "installed_version=0.5.0\navailable_version=0.6.0\nupdate_available=yes\n"
        "release_url=https://github.com/nyrda/voxmasq/releases/tag/v0.6.0\n"
    )
    assert update == appimage.Update(
        "0.5.0", "0.6.0", True, "https://github.com/nyrda/voxmasq/releases/tag/v0.6.0"
    )
    # A link elsewhere is not shown.
    assert (
        appimage.parse_update(
            "installed_version=0.5.0\navailable_version=0.6.0\nrelease_url=https://example.com/x\n"
        ).release_url
        == appimage.RELEASES_PAGE
    )
