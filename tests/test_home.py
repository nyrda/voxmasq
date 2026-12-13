"""Home setup and correction on a GTK display, without a desktop session or provider."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from voxmasq import client, engines, firstrun, keymasq, models
from voxmasq.config import ENGINES, Config
from voxmasq.gui import strings
from voxmasq.gui.state import Store


@pytest.fixture
def home(tmp_path, monkeypatch):
    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gtk

    Gtk.init()
    if Gdk.Display.get_default() is None:
        pytest.skip("Needs a GTK display")
    from voxmasq.gui.home import HomePage

    Adw.init()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    store = Store(tmp_path / "config.toml")
    store.config = Config(backend="qwen-local")
    store.recognition = firstrun.Recognition("qwen-local", None, False, "model")
    store.keymasq_setup = firstrun.KeymasqSetup(False, False, False)
    store.keymasq = {"reachable": False, "connected": False}
    store.service = firstrun.Service("stopped", "start")
    store.correction = {
        "engine": "pi",
        "model": ENGINES["pi"][0],
        "enabled": True,
        "found": True,
        "engines": {engine: {"found": True} for engine in ENGINES},
    }
    store.refresh = AsyncMock()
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
    store.keymasq_setup = firstrun.KeymasqSetup(True, False, False)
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
    store.keymasq_setup = firstrun.KeymasqSetup(True, False, True)
    store.changed()
    assert home.keymasq.get_title() == strings.KEYMASQ_NO_PROFILE
    store.keymasq_setup = firstrun.KeymasqSetup(True, True, True)
    store.changed()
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
    store.keymasq["connected"] = False
    store.changed()
    assert home.status.get_title() == strings.HOME_SETUP
    assert home.push.suffixes.get_first_child() is None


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
    store.health = {"backend": {"name": "openai-codex"}}
    store.changed()
    assert not home.try_it.hold.get_sensitive()
    store.health = {"backend": {"name": "qwen-local"}}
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
    assert store.correction_failure is None
    assert "enabled = true" in store.config_path.read_text()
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
