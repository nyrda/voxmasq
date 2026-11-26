import asyncio
import json

import pytest

from voxmasq.indicator import Indicator

SETTINGS = {"position": "bottom", "margin": 48}


def fake_overlay(tmp_path, monkeypatch, body):
    path = tmp_path / "voxmasq-overlay"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    monkeypatch.setenv("VOXMASQ_OVERLAY", str(path))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-test")


async def exited(process):
    await asyncio.wait_for(process.wait(), 5)


async def spawned(indicator):
    await asyncio.wait_for(indicator.task, 5)


@pytest.mark.asyncio
async def test_each_recording_gets_its_own_overlay_that_exits_after_the_outcome(
    tmp_path, monkeypatch
):
    # Like the real overlay, it reads until stdin closes and then exits.
    fake_overlay(tmp_path, monkeypatch, f'cat > "{tmp_path}/overlay-$$.jsonl"')
    indicator = Indicator(SETTINGS)

    indicator.show("recording")
    indicator.transcript("first draft")
    await spawned(indicator)
    first = indicator.process
    assert first is not None
    indicator.show("done", "Pasted")
    await exited(first)

    indicator.show("connecting")
    indicator.show("recording")
    indicator.show("hidden")  # cancelled
    await spawned(indicator)
    second = indicator.leaving
    assert second not in {None, first}
    await exited(second)
    await indicator.close()

    logs = sorted(tmp_path.glob("overlay-*.jsonl"), key=lambda p: p.stat().st_mtime)
    received = [[json.loads(line) for line in log.read_text().splitlines()] for log in logs]
    assert received == [
        [
            {"type": "state", "state": "recording", "message": ""},
            {"type": "text", "text": "first draft"},
            {"type": "state", "state": "done", "message": "Pasted"},
        ],
        [
            {"type": "state", "state": "connecting", "message": ""},
            {"type": "state", "state": "recording", "message": ""},
            {"type": "state", "state": "hidden", "message": ""},
        ],
    ]
    assert not indicator.failed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        "exit 1",  # such as on a compositor without wlr-layer-shell
        "kill -ABRT $$",  # a panic aborts the overlay
    ],
)
async def test_an_overlay_that_cannot_run_hands_over_to_notifications(tmp_path, monkeypatch, body):
    fake_overlay(tmp_path, monkeypatch, body)
    indicator = Indicator(SETTINGS)
    indicator.show("recording")
    await spawned(indicator)
    assert indicator.process is not None
    await exited(indicator.process)
    await asyncio.gather(*indicator.watchers)
    assert indicator.failed
    indicator.show("recording")
    assert indicator.task.done()  # no new overlay is started
    await indicator.close()


@pytest.mark.asyncio
async def test_an_overlay_closed_during_a_recording_hands_over_until_the_next(
    tmp_path, monkeypatch
):
    # Like the real overlay when the compositor closes its surface: exit 0 early.
    fake_overlay(tmp_path, monkeypatch, "exit 0")
    indicator = Indicator(SETTINGS)
    indicator.show("recording")
    await spawned(indicator)
    # The watcher sees the exit and clears the process, maybe before this resumes.
    await asyncio.wait_for(asyncio.gather(*indicator.watchers), 5)
    assert indicator.lost and not indicator.failed and indicator.process is None
    indicator.show("flushing")
    assert indicator.task.done()  # nothing restarts it for this recording
    indicator.show("done", "Pasted")
    indicator.show("recording")
    assert not indicator.lost
    await spawned(indicator)  # the next recording gets its own overlay
    await indicator.close()


@pytest.mark.asyncio
async def test_an_overlay_that_does_not_exit_after_its_recording_is_terminated(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("voxmasq.indicator.EXIT_SECONDS", 0.2)
    # Ignores stdin closing, like an overlay stuck on an unresponsive compositor.
    fake_overlay(tmp_path, monkeypatch, "exec sleep 30 <&-")
    indicator = Indicator(SETTINGS)
    indicator.show("recording")
    await spawned(indicator)
    process = indicator.process
    indicator.show("done", "Pasted")
    await exited(process)
    await asyncio.gather(*indicator.watchers)
    assert not indicator.failed and not indicator.lost
    await indicator.close()
