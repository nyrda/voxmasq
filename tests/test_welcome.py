"""Wizard interactions on a GTK display, without a desktop session or provider."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from voxmasq.config import Config
from voxmasq.gui import strings
from voxmasq.gui.state import Store


@pytest.fixture
def wizard(tmp_path, monkeypatch):
    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gtk

    Gtk.init()
    if Gdk.Display.get_default() is None:
        pytest.skip("Needs a GTK display")
    from voxmasq.gui import correction, welcome

    Adw.init()
    monkeypatch.setattr(welcome, "qwen_worker", lambda: "/fake/worker")
    monkeypatch.setattr(correction, "daemon_correction", AsyncMock(side_effect=AssertionError))
    check = AsyncMock(return_value={"error": None})
    monkeypatch.setattr(correction, "local_correction", check)
    store = Store(tmp_path / "config.toml")
    store.config = Config(
        backend="qwen-local", backends={"qwen-local": {"model": "0.6b", "device": "cpu"}}
    )
    store.correction = {"engines": {name: {"found": True} for name in strings.ENGINE_ORDER}}
    store.refresh = AsyncMock()
    store.loaded.set()
    window = SimpleNamespace(narrow=False, finish_setup=pytest.fail, toast=pytest.fail)

    async def open_setup():
        setup = welcome.Welcome(window, store)
        await asyncio.sleep(0)
        setup.current = setup.step_widgets.index(setup.correction)
        setup.refresh()
        return setup, check

    return open_setup


async def advance(setup, button=None):
    (button or setup.next).emit("clicked")
    async with asyncio.timeout(5):
        while setup.busy:
            await asyncio.sleep(0.001)


@pytest.mark.asyncio
async def test_selected_engine_is_checked_before_saving_and_can_retry(wizard):
    setup, check = await wizard()
    step = setup.correction
    step.engine.set_selected(step.installed.index("codex"))
    check.assert_not_called()
    check.return_value = {"error": "Not logged in"}
    await advance(setup)
    assert check.call_args.args[0].value("correction", "engine") == "codex"
    assert setup.store.config.value("correction", "engine") == "pi"
    assert not setup.store.config_path.exists()
    assert step.error.get_visible() and "Not logged in" in step.error.get_label()
    assert setup.next.get_label() == strings.SETUP_RETRY
    check.return_value = {"error": None}
    await advance(setup)
    assert setup.store.config.value("correction", "engine") == "codex"
    assert setup.current == setup.route[-1]
    assert check.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_check", [False, True])
async def test_no_engine_or_failed_login_can_continue_live(wizard, failed_check):
    setup, check = await wizard()
    step = setup.correction
    if failed_check:
        check.side_effect = RuntimeError("Not logged in")
        await advance(setup)
        assert step.without.get_visible()
        await advance(setup, step.without)
        check.assert_called_once()
    else:
        setup.store.correction = {"engines": {}}
        setup.refresh()
        assert step.live.radio.get_active() and step.install.get_visible()
        assert step.privacy.get_label() == strings.SETUP_LIVE_LOCAL
        await advance(setup)
        check.assert_not_called()
    assert not setup.store.config.value("correction", "enabled")
    assert setup.current == setup.route[-1]
    assert setup.step_widgets[-1].title.detail.get_label() == strings.SETUP_PLAIN_EXAMPLE


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["openai-codex", "openai-responses"])
async def test_one_pass_skips_correction_both_ways(wizard, backend):
    setup, check = await wizard()
    setup._back()
    setup.store.keys[backend] = True
    setup.transcription.provider_card.set_active(True)
    setup.transcription.provider_rows[backend].radio.set_active(True)
    setup.store.config.backend = backend
    previous = setup.current
    await advance(setup)
    assert setup.current == len(setup.step_widgets) - 1
    assert "OpenAI" in setup.step_widgets[-1].title.detail.get_label()
    setup._back()
    assert setup.current == previous
    setup.transcription.local_card.set_active(True)
    await advance(setup)
    assert setup.step_widgets[setup.current] is setup.correction
    # Until the download succeeds the previous provider still receives audio.
    assert not setup.next.get_sensitive()
    check.assert_not_called()


@pytest.mark.asyncio
async def test_privacy_follows_the_selected_provider_and_live_typing(wizard):
    setup, check = await wizard()
    setup.store.keys["voxtral-api"] = True
    setup.transcription.provider_card.set_active(True)
    setup.transcription.provider_rows["voxtral-api"].radio.set_active(True)
    step = setup.correction
    assert "Mistral" in step.privacy.get_label()
    assert strings.SETUP_CHECK_PRIVACY in step.privacy.get_label()
    step.live.radio.set_active(True)
    assert "Mistral" in step.privacy.get_label()
    assert strings.SETUP_CHECK_PRIVACY not in step.privacy.get_label()
    setup.refresh()
    assert step.live.radio.get_active()
    check.assert_not_called()


@pytest.mark.asyncio
async def test_try_it_uses_the_planned_keys(wizard):
    from voxmasq.gui.tryit import TryIt

    setup, _ = await wizard()
    test = TryIt(setup.window, setup.store)
    for after, enter in [("<enter>", True), ("", False)]:
        test.on_event(
            {
                "event": "result",
                "captured": True,
                "status": "completed",
                "text": "Good morning",
                "delivery": {"mode": "paste", "after": after},
            }
        )
        assert ("press Enter" in test.detail.get_label()) is enter
