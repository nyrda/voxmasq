"""The settings app's store, which touches no GTK."""

import asyncio

import pytest

from voxmasq import firstrun
from voxmasq.backends import BACKENDS, vercel
from voxmasq.config import Config
from voxmasq.gui import aio
from voxmasq.gui.state import Store

MODEL = "xai/grok-stt"


@pytest.mark.asyncio
async def test_poll_cannot_undo_a_new_correction_check(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = Store(tmp_path / "config.toml")
    checked = ("pi", "provider/example")
    store.correction = {"engine": checked[0], "model": checked[1]}
    read, resume = asyncio.Event(), asyncio.Event()

    async def pause_old_read(function, *args):
        result = function(*args)
        if function is firstrun.last_check:
            read.set()
            await resume.wait()
        return result

    monkeypatch.setattr(aio, "blocking", pause_old_read)
    poll = asyncio.create_task(store._read_check())
    await read.wait()
    save = asyncio.create_task(store.remember_check(*checked, True))
    await asyncio.sleep(0)
    resume.set()
    await asyncio.gather(poll, save)
    assert store.correction_check.established
    assert store.correction_check == firstrun.last_check(store.config_path, *checked)


@pytest.mark.asyncio
@pytest.mark.parametrize("readable", [True, False])
async def test_every_page_names_a_vercel_model_by_one_catalog_read(
    tmp_path, monkeypatch, readable
):
    reads = []

    def catalog():
        reads.append(MODEL)
        if not readable:
            raise OSError("offline")
        return {MODEL: {"id": MODEL, "name": "Grok STT", "creator": "xai"}}

    monkeypatch.setattr(vercel, "streaming_models", catalog)
    store = Store(tmp_path / "config.toml")
    store.config = Config(backend="vercel-api", backends={"vercel-api": {"model": MODEL}})
    changes = []
    store.listen(lambda changed: changes.append(changed))
    # The ID until the catalog is read, and the name for every page after.
    assert store.model_name("vercel-api") == MODEL
    # The picker opening during the pages' lookup shares its read.
    if readable:
        assert MODEL in await store.vercel_models()
    else:
        with pytest.raises(OSError):
            await store.vercel_models()
    await asyncio.sleep(0)
    assert store.model_name("vercel-api") == ("Grok STT" if readable else MODEL)
    store.model_name("vercel-api")  # asked again: no second read
    assert reads == [MODEL]
    assert len(changes) == (1 if readable else 0)


def test_the_default_vercel_model_needs_no_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(vercel, "streaming_models", pytest.fail)
    store = Store(tmp_path / "config.toml")
    store.config = Config(backend="vercel-api")
    assert store.model_name("vercel-api") == BACKENDS["vercel-api"].model_name
