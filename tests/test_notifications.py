import asyncio

import pytest

from voxmasq.notifications import Notifications


@pytest.mark.asyncio
async def test_replacement_and_coalescing_do_not_block(monkeypatch):
    calls = []
    release = asyncio.Event()

    class Process:
        returncode = 0

        async def communicate(self):
            await release.wait()
            return b"42\n", b""

    async def spawn(*args, **kwargs):
        calls.append(args)
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    notifications = Notifications()
    notifications.show("Listening", ongoing=True)
    await asyncio.sleep(0)
    notifications.show("Finishing…", ongoing=True)
    notifications.show("Finished")
    release.set()
    await notifications.close()
    assert len(calls) == 2
    assert "--replace-id=0" in calls[0]
    assert "--expire-time=300000" in calls[0]
    assert "--replace-id=42" in calls[1]
    assert "--expire-time=2000" in calls[1]
    assert calls[1][-1] == "Finished"


@pytest.mark.asyncio
async def test_disabled_and_failed_notifications(monkeypatch):
    calls = []

    async def spawn(*args, **kwargs):
        calls.append(args)
        raise OSError("notification service unavailable")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    notifications = Notifications(enabled=False)
    notifications.show("Listening")
    await notifications.close()
    assert not calls
    notifications.enabled = True
    notifications.show("Listening")
    await notifications.close()
    notifications.show("Finished")
    await notifications.close()
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_timed_out_sender_is_reaped(monkeypatch):
    class Process:
        returncode = None
        terminated = False
        reaped = False

        async def communicate(self):
            raise TimeoutError

        def terminate(self):
            self.terminated = True

        async def wait(self):
            self.returncode = -15
            self.reaped = True

    process = Process()

    async def spawn(*args, **kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    notifications = Notifications()
    notifications.show("Listening", ongoing=True)
    await notifications.close()
    assert process.terminated and process.reaped
