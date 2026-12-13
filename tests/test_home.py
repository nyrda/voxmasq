"""Home setup and correction on a GTK display, without a desktop session or provider."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from voxmasq import cli, client, engines, firstrun, keymasq, models, service
from voxmasq.backends import BACKENDS
from voxmasq.config import ENGINES, Config, config_path
from voxmasq.gui import strings
from voxmasq.gui.state import Store


@pytest.fixture
def home(tmp_path, monkeypatch):
    required = os.environ.get("VOXMASQ_TEST_GTK") == "1"
    if required:
        import gi
    else:
        gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gtk

    Gtk.init()
    if Gdk.Display.get_default() is None:
        if required:
            pytest.fail("The GTK test display did not start")
        pytest.skip("Needs a GTK display")
    from voxmasq.gui.home import HomePage

    Adw.init()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = Store(config_path())
    store.config = Config(backend="qwen-local")
    store.recognition = firstrun.Recognition("qwen-local", None, False, "model")
    store.keymasq_setup = firstrun.KeymasqSetup(installed=False, device=False)
    store.keymasq = {"reachable": False, "connected": False}
    store.service = firstrun.Service("stopped", "start")
    store.correction = {
        "engine": "pi",
        "model": ENGINES["pi"][0],
        "enabled": True,
        "found": True,
        "engines": {engine: {"found": True} for engine in ENGINES},
    }
    window = SimpleNamespace(narrow=False, show_page=Mock(), open_keymasq=Mock(), toast=Mock())
    page = HomePage(window, store)
    store.changed()
    return page


def test_home_follows_device_and_service_changes(home):
    store = home.store
    assert home.status.get_title() == strings.HOME_SETUP
    assert home.keymasq.get_title() == strings.KEYMASQ_INSTALL
    home.transcription.suffixes.get_first_child().emit("clicked")
    home.window.show_page.assert_called_once_with("transcription")
    store.keymasq_setup = firstrun.KeymasqSetup(installed=True, device=False)
    store.changed()
    assert home.keymasq.get_title() == strings.KEYMASQ_START
    store.keymasq["reachable"] = True
    store.changed()
    assert home.keymasq.get_title() == strings.KEYMASQ_DISCONNECTED
    store.keymasq["connected"] = True
    store.changed()
    assert home.keymasq.get_title() == strings.KEYMASQ_ADD
    assert home.push.suffixes.get_first_child() is None
    home.keymasq.suffixes.get_first_child().emit("clicked")
    home.window.open_keymasq.assert_called_once()
    store.keymasq_setup = firstrun.KeymasqSetup(installed=True, device=True)
    store.changed()
    assert home.keymasq.get_title() == strings.KEYMASQ_CONNECTED
    assert home.push.suffixes.get_first_child().get_label() == strings.PTT_SET_UP

    store.bindings = [
        keymasq.Binding(
            "Work", "", keymasq.Input("1:2", "key_f8", "F8", "Keyboard"), True, True, False
        )
    ]
    store.service = firstrun.Service("running", None)
    store.recognition = firstrun.Recognition("qwen-local", models.CHOICES[0], True, None)
    store.correction["enabled"] = False
    store.changed()
    assert home.status.get_title() == strings.HOME_STATUS
    assert home.push.suffixes.get_first_child().get_label() == strings.KEYMASQ_OPEN
    store.health = {"backend": {"name": "qwen-local", "status": "loading"}}
    store.changed()
    assert home.status.get_title() == strings.HOME_STATUS
    assert home.transcription.get_subtitle() == strings.TRANSCRIPTION_LOADING
    store.health["backend"]["status"] = "error"
    store.changed()
    assert home.status.get_title() == strings.HOME_SETUP
    store.health = None
    store.keymasq["connected"] = False
    store.changed()
    assert home.status.get_title() == strings.HOME_SETUP
    assert home.push.suffixes.get_first_child() is None


def test_banner_distinguishes_install_start_and_connect(home):
    from voxmasq.gui.widgets import Banner
    from voxmasq.gui.window import Window

    window, store = home.window, home.store
    window.banner = Banner()
    window.pages = Mock()
    window.pages.get_visible_child_name.return_value = "transcription"
    Window._update_banner(window, store)
    assert strings.KEYMASQ_MISSING in window.banner.text.get_text()
    store.keymasq_setup = firstrun.KeymasqSetup(installed=True, device=False)
    Window._update_banner(window, store)
    assert strings.KEYMASQ_STOPPED in window.banner.text.get_text()
    store.keymasq["reachable"] = True
    Window._update_banner(window, store)
    assert strings.KEYMASQ_DISCONNECTED in window.banner.text.get_text()
    store.keymasq["connected"] = True
    Window._update_banner(window, store)
    assert not window.banner.get_reveal_child()


@pytest.mark.parametrize("backend, problem", [("openai-codex", "codex"), ("openai-api", "key")])
def test_credentials_need_a_change_not_another_model(home, backend, problem):
    assert home.transcription.suffixes.get_first_child().get_label() == strings.HOME_CHOOSE
    store = home.store
    store.config.backend = backend
    store.recognition = firstrun.Recognition(backend, None, False, problem)
    store.changed()
    assert home.transcription.suffixes.get_first_child().get_label() == strings.CHANGE


@pytest.mark.asyncio
async def test_first_download_failure_shows_immediately_before_config_is_saved(home, monkeypatch):
    store = home.store
    choice = models.CHOICES[0]
    monkeypatch.setattr(models, "download_async", AsyncMock(side_effect=OSError("Disk full")))
    entry = store.download(choice.model, select=choice)
    await entry.task
    assert home.transcription.get_title() == choice.label
    assert home.transcription.get_subtitle() == strings.MODEL_FAILED.format(error="Disk full")
    assert not store.config_path.exists()
    store.forget_pending()
    store.changed()
    assert home.transcription.get_title() == strings.HOME_SPEECH


@pytest.mark.asyncio
async def test_failed_local_download_keeps_the_active_provider_visible(home, monkeypatch):
    store = home.store
    store.daemon = "running"
    store.capture_armed = True
    store.config.backend = "openai-api"
    store.recognition = firstrun.Recognition("openai-api", None, True, None)
    choice = models.CHOICES[-1]
    monkeypatch.setattr(models, "download_async", AsyncMock(side_effect=OSError("Disk full")))
    await store.download(choice.model, select=choice).task
    provider = BACKENDS["openai-api"].provider
    assert home.transcription.get_title() == provider
    assert choice.label in home.transcription.get_subtitle()
    assert "Disk full" in home.transcription.get_subtitle()
    assert home.try_it.hold.get_sensitive()
    assert provider in home.try_it.hint.get_text()
    store.forget_pending()
    store.changed()
    assert "Disk full" not in home.transcription.get_subtitle()


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False])
async def test_failed_check_warns_without_disabling_configured_preview(home, monkeypatch, explicit):
    store = home.store
    store.daemon = "running"
    store.capture_armed = True
    store.recognition = firstrun.Recognition("qwen-local", models.CHOICES[0], True, None)
    checked = ("pi", ENGINES["pi"][0])
    if explicit:
        store.config.correction = {"engine": "pi"}
    else:
        await store.remember_check(*checked, True)
    await store.remember_check(*checked, False)
    await store._read_check()
    store.changed()
    assert home.correction.get_subtitle() == strings.HOME_CHECK_RETRY
    assert not store.correction_pending
    request = AsyncMock()
    monkeypatch.setattr(client, "request", request)
    home.try_it._press()
    await asyncio.sleep(0)
    request.assert_awaited_once_with("start")
    home.try_it._release()
    await asyncio.sleep(0)
    await store.remember_check(*checked, True)
    store.changed()
    assert home.correction.get_subtitle() == checked[1]


@pytest.mark.asyncio
async def test_old_wizard_and_cli_check_keep_default_correction_in_try_it(home, monkeypatch):
    store = home.store
    store.daemon = "running"
    store.capture_armed = True
    marker = firstrun.state_dir() / "first-run-done"
    marker.parent.mkdir(parents=True)
    marker.touch()
    store.config_path.parent.mkdir(parents=True)
    original = 'backend = "qwen-local"\n'
    store.config_path.write_text(original)
    monkeypatch.setattr(service, "status", AsyncMock(return_value=({"active": "active"}, True)))
    monkeypatch.setattr(
        firstrun,
        "recognition",
        Mock(return_value=firstrun.Recognition("qwen-local", None, True, None)),
    )
    health = {"keymasq": store.keymasq, "correction": store.correction}
    request = AsyncMock(return_value=health)
    monkeypatch.setattr(client, "request", request)
    await store.refresh()
    assert not store.correction_pending
    assert home.correction.suffixes.get_last_child().get_label() == strings.CHANGE
    home.try_it._press()
    await asyncio.sleep(0)
    request.assert_awaited_with("start")
    home.try_it._release()
    await asyncio.sleep(0)

    marker.unlink()
    await store.refresh()
    assert store.correction_pending
    result = {"engine": "pi", "model": ENGINES["pi"][0], "text": "Hi", "error": "Login required"}
    monkeypatch.setattr(cli, "run_correction", AsyncMock(return_value=result))
    assert await cli.check_correction(store.config, store.config_path) == 1
    await store.refresh()
    assert home.correction.get_title() == strings.CORRECTION_FAILS
    result["error"] = None
    assert await cli.check_correction(store.config, store.config_path) == 0
    await store.refresh()
    assert not store.correction_pending
    assert store.config_path.read_text() == original
    store.correction["found"] = False
    assert store.correction_pending


@pytest.mark.asyncio
async def test_hold_to_talk_works_before_shortcut_and_skips_unconfigured_correction(
    home, monkeypatch
):
    store = home.store
    trial = home.try_it
    store.daemon = "running"
    store.capture_armed = True
    store.changed()
    assert not trial.hold.get_sensitive()
    store.recognition = firstrun.Recognition("qwen-local", models.CHOICES[0], True, None)
    store.changed()
    assert trial.hold.get_sensitive()
    request = AsyncMock()
    monkeypatch.setattr(client, "request", request)
    trial._press()
    await asyncio.sleep(0)
    request.assert_awaited_once_with("start", correction=False)
    trial._release()
    await asyncio.sleep(0)
    request.assert_awaited_with("stop")
    assert not store.config_path.exists()

    store.change_correction = AsyncMock()
    home.correction.suffixes.get_last_child().emit("clicked")
    await asyncio.sleep(0)
    store.change_correction.assert_awaited_once_with(enabled=False)


def test_preview_waits_for_the_local_model_and_shows_enter(home):
    store = home.store
    store.daemon = "running"
    store.capture_armed = True
    store.config.backend = "openai-codex"
    store.recognition = firstrun.Recognition("openai-codex", None, True, None)
    store.correction.update(one_pass=True, found=True, engine="openai-codex")
    store.changed()
    assert not store.correction_pending
    assert home.try_it.hold.get_sensitive()
    assert "send" in home.try_it.hint.get_text()
    store.downloads["1.7b"] = SimpleNamespace(
        running=True, select=models.CHOICES[0], share=0.5, cancelling=False
    )
    store.changed()
    assert not home.try_it.hold.get_sensitive()
    store.downloads.clear()
    store.config.backend = "qwen-local"
    store.recognition = firstrun.Recognition("qwen-local", models.CHOICES[0], True, None)
    store.health = {"backend": {"name": "openai-codex", "status": "error"}}
    store.changed()
    assert not home.try_it.hold.get_sensitive()
    assert home.try_it.hint.get_text() == strings.TRANSCRIPTION_LOADING
    assert home.transcription.get_subtitle() == strings.TRANSCRIPTION_LOADING
    store.health = {"backend": {"name": "qwen-local", "status": "ready"}}
    store.changed()
    assert home.try_it.hold.get_sensitive()
    home.try_it.on_event(
        {
            "event": "result",
            "captured": True,
            "status": "completed",
            "text": "Good morning",
            "delivery": {"mode": "paste", "after": "<enter>"},
        }
    )
    assert "press Enter" in home.try_it.detail.get_text()


@pytest.mark.asyncio
async def test_pi_recommendation_and_correction_check_on_the_same_page(home, monkeypatch):
    from voxmasq.gui import correction

    store = home.store
    listing = {
        "engine": "pi",
        "default": ENGINES["pi"][0],
        "models": engines.pi_entries(
            [
                {"provider": "custom", "id": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash"},
                {"provider": "openai-codex", "id": "gpt-6.1-terra"},
            ]
        ),
        "error": None,
        "note": None,
    }
    monkeypatch.setattr(engines, "offered", AsyncMock(return_value=listing))
    check = AsyncMock(return_value={"error": "Not logged in"})
    monkeypatch.setattr(correction, "correct", check)
    page = correction.CorrectionPage(home.window, store)
    store.changed()
    await asyncio.sleep(0)
    assert page.deepseek.get_visible()
    assert "custom" in page.deepseek.get_title()
    check.assert_not_called()
    page.check_button.emit("clicked")
    await page.checking
    assert home.correction.get_title() == strings.CORRECTION_FAILS
    check.return_value = {"text": "Hello"}
    page.check_button.emit("clicked")
    await page.checking
    assert not store.correction_pending
    assert firstrun.last_check(store.config_path, "pi", ENGINES["pi"][0]).established
    assert not store.config_path.exists()
    store.config.correction["model"] = "custom/mine"
    store.changed()
    await asyncio.sleep(0)
    assert not page.deepseek.get_visible()


@pytest.mark.asyncio
async def test_pi_picker_offers_matching_providers_without_picking_one(home, monkeypatch):
    from voxmasq.gui import correction
    from voxmasq.gui.picker import PickerDialog

    store = home.store
    listing = {
        "engine": "pi",
        "default": ENGINES["pi"][0],
        "models": engines.pi_entries(
            [
                {"provider": "a", "id": "deepseek-v4.1-flash"},
                {"provider": "b", "id": "deepseek-v4-1-flash-1017"},
                {"provider": "c", "id": "unrelated"},
            ]
        ),
        "error": None,
        "note": None,
    }
    monkeypatch.setattr(engines, "offered", AsyncMock(return_value=listing))
    dialogs = []
    monkeypatch.setattr(PickerDialog, "present", lambda dialog, parent: dialogs.append(dialog))
    store.change_correction = AsyncMock()
    page = correction.CorrectionPage(home.window, store)
    store.changed()
    await asyncio.sleep(0)
    assert not page.check_button.get_sensitive()
    assert page.model.get_subtitle() == strings.MODEL_CHOOSE
    page.choose.emit("clicked")
    (dialog,) = dialogs
    await dialog.task
    assert [item.group for item in dialog.items] == ["a", "b"]
    store.change_correction.assert_not_called()
    dialog._pick(dialog.items[1].value)
    await asyncio.sleep(0)
    store.change_correction.assert_awaited_once_with(model="b/deepseek-v4-1-flash-1017")
