import asyncio
import os
import socket

import pytest

from voxmasq import daemon
from voxmasq.backends import BackendSpec
from voxmasq.config import Config, load, save


class FakeBackend:
    def __init__(self):
        self.ready = True
        self.closed = False

    def validate(self):
        pass

    async def prepare(self):
        self.ready = True

    async def close(self):
        self.ready = False
        self.closed = True


async def recording_started(app):
    async with asyncio.timeout(1):
        while app.state != "recording":
            await asyncio.sleep(0.001)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: FakeBackend())
    d = daemon.Daemon(
        Config(
            output="stdout",
            notifications={"enabled": False},
            correction={"enabled": False},
            overlay={"enabled": False},
        ),
        tmp_path / "config.toml",
    )
    d.state = "idle"
    return d


@pytest.mark.asyncio
async def test_correction_preparations_run_one_after_another(app, monkeypatch):
    from voxmasq import correction

    events, release = [], asyncio.Event()

    async def prepare(settings):
        events.append(("start", settings["engine"] if settings else None))
        if len(events) == 1:
            await release.wait()
        events.append(("end", settings["engine"] if settings else None))

    monkeypatch.setattr(correction, "prepare", prepare)
    app.config.correction = {"engine": "codex"}
    first = asyncio.create_task(app.prepare_correction())
    await asyncio.sleep(0)
    app.config.correction = {"enabled": False}
    second = asyncio.create_task(app.prepare_correction(first))
    await asyncio.sleep(0.01)
    release.set()
    await second
    assert events == [("start", "codex"), ("end", "codex"), ("start", None), ("end", None)]


def test_state_transitions_do_not_spam_the_log(app, capsys):
    for state in (
        "connecting",
        "recording",
        "flushing",
        "flushing",
        "correcting",
        "draining",
        "idle",
    ):
        app.set_state(state)
    assert capsys.readouterr().err == ""


@pytest.mark.asyncio
async def test_repeated_start_and_stop_no_surprise_recording(app, monkeypatch):
    flushing = asyncio.Event()
    release = asyncio.Event()

    async def recording(config, backend, stop, state, **kwargs):
        state("recording")
        await stop.wait()
        state("flushing")
        flushing.set()
        await release.wait()
        return {}

    monkeypatch.setattr(daemon, "record", recording)
    first = await app.command({"command": "start"})
    await recording_started(app)
    second = await app.command({"command": "start"})
    assert first["recording_id"] == second["recording_id"]
    await app.command({"command": "stop"})
    await flushing.wait()
    await app.command({"command": "toggle"})
    with pytest.raises(RuntimeError, match="finishing"):
        await app.command({"command": "start"})
    with pytest.raises(RuntimeError, match="Stop"):
        await app.command({"command": "backend", "backend": "voxtral-api"})
    release.set()
    await app.active
    assert app.state == "idle"


@pytest.mark.asyncio
async def test_stop_before_start_task_runs_is_safe(app):
    shown = []

    class Overlay:
        failed = False
        lost = False

        def show(self, state, message=""):
            shown.append(state)

    app.indicator = Overlay()
    await app.command({"command": "start"})
    response = await app.command({"command": "stop"})
    assert response["state"] == "idle"
    assert app.active.done()
    # The overlay that showed Starting closes too.
    assert shown == ["connecting", "hidden"]


@pytest.mark.asyncio
async def test_switch_releases_old_backend_and_persists(app):
    old = app.backend
    await app.command({"command": "backend", "backend": "voxtral-api"})
    assert old.closed
    assert app.backend is not old
    assert app.state == "idle"
    assert load(app.path).backend == "voxtral-api"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["stop", "cancel"])
async def test_wait_on_idle_noop_returns_state(app, name):
    response = await app.command({"command": name})
    result = await app.wait_for_command({"command": name, "timeout": 1}, response)
    assert result["status"] == "ok" and result["state"] == "idle"


@pytest.mark.asyncio
async def test_wait_does_not_block_cancellation(app, monkeypatch):
    async def recording(config, backend, stop, state, **kwargs):
        state("recording")
        await asyncio.Event().wait()

    monkeypatch.setattr(daemon, "record", recording)
    response = await app.command({"command": "start"})
    await recording_started(app)
    waiter = asyncio.create_task(app.wait_for_command({"command": "stop", "timeout": 2}, response))
    await app.command({"command": "cancel"})
    assert (await asyncio.wait_for(waiter, 1))["last_result"]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_notifications_follow_recording_completion_and_cancellation(app, monkeypatch):
    messages = []
    monkeypatch.setattr(app.notifications, "show", lambda text, **kwargs: messages.append(text))

    async def recording(config, backend, stop, state, **kwargs):
        state("recording")
        await stop.wait()
        state("flushing")
        state("draining")
        return {}

    monkeypatch.setattr(daemon, "record", recording)
    await app.command({"command": "start"})
    assert messages == []
    await recording_started(app)
    await app.command({"command": "stop"})
    await app.active
    assert messages == ["Listening", "Finishing…", "Finished"]
    messages.clear()
    await app.command({"command": "start"})
    await recording_started(app)
    await app.command({"command": "cancel"})
    assert messages == ["Listening", "Cancelled"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "correction, result, final",
    [
        ({}, {"insert": "paste"}, ("done", "Pasted")),
        ({}, {"insert": "paste", "correction_error": "x"}, ("error", "Pasted uncorrected")),
        # Without a clipboard, the text was typed instead of pasted.
        ({}, {"insert": "type", "delivery_warning": "x"}, ("error", "Typed, clipboard failed")),
        # Without correction the text was already typed live.
        ({"enabled": False}, {}, ("done", "Typed")),
        (
            {},
            {"insert": "clipboard", "instructions": ["guild", "send"]},
            ("done", "Copied · guild, send"),
        ),
        (
            {},
            {"discarded": True, "instructions": ["scratch"]},
            ("done", "Discarded · scratch"),
        ),
        # Keystroke-only instructions insert no text.
        ({}, {"instructions": ["send"]}, ("done", "Done · send")),
    ],
)
async def test_overlay_replaces_notifications_and_reports_outcome(
    app, monkeypatch, correction, result, final
):
    shown, messages = [], []

    class Overlay:
        failed = False
        lost = False

        def show(self, state, message=""):
            shown.append((state, message))

    app.indicator = Overlay()
    app.config.output = "keymasq"
    app.config.correction = correction
    monkeypatch.setattr(app.notifications, "show", lambda text, **kwargs: messages.append(text))

    async def recording(config, backend, stop, state, indicator, **kwargs):
        assert indicator is app.indicator
        state("recording")
        await stop.wait()
        state("flushing")
        state("correcting")
        state("draining")
        return result

    monkeypatch.setattr(daemon, "record", recording)
    await app.command({"command": "start"})
    await recording_started(app)
    await app.command({"command": "stop"})
    await app.active
    assert shown == [
        ("connecting", ""),
        ("recording", ""),
        ("flushing", ""),
        ("correcting", ""),
        final,
    ]
    assert messages == []


@pytest.mark.asyncio
async def test_notification_error_does_not_include_exception_content(app, monkeypatch):
    messages = []
    monkeypatch.setattr(app.notifications, "show", lambda text, **kwargs: messages.append(text))

    async def recording(*args):
        raise RuntimeError("private provider response")

    monkeypatch.setattr(daemon, "record", recording)
    await app.command({"command": "start"})
    await app.active
    assert messages == ["Dictation failed. Run voxmasq status for details."]


@pytest.mark.asyncio
@pytest.mark.parametrize("manager", ["WAYLAND_DISPLAY=wayland-1", ""])
async def test_a_service_started_before_the_compositor_finds_its_display(
    app, tmp_path, monkeypatch, manager
):
    """At login, systemd can start the service before the compositor exports
    WAYLAND_DISPLAY: the next recording takes the user manager's, and the overlay
    that had no display may start again."""
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(runtime / "wayland-1"))
    listener.listen(1)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "systemctl").write_text(f"#!/bin/sh\nprintf 'PATH=/bin\\n{manager}\\n'\n")
    (tools / "systemctl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    class Overlay:
        failed = True
        lost = False

        def show(self, state, message=""):
            pass

    async def recording(*args, **kwargs):
        return {}

    app.indicator = Overlay()
    monkeypatch.setattr(daemon, "record", recording)
    try:
        await app.command({"command": "start"})
        await app.active
        display = (await app.health())["display"]
    finally:
        listener.close()
    if manager:
        assert display["display"] == "wayland-1" and display["connected"]
        assert os.environ["WAYLAND_DISPLAY"] == "wayland-1"
        assert not app.indicator.failed
    else:
        assert not display["connected"] and app.indicator.failed
        assert "systemctl --user import-environment WAYLAND_DISPLAY" in display["error"]


@pytest.mark.asyncio
async def test_overlay_recovers_when_same_named_socket_appears_without_looping(
    app, tmp_path, monkeypatch
):
    """If WAYLAND_DISPLAY was set before its socket existed, creating that same socket
    clears Indicator.failed; a failure on an unchanged live socket stays suppressed."""
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setattr(daemon.wayland, "manager_display", lambda: asyncio.sleep(0, None))

    class Overlay:
        failed = True
        lost = False

        def show(self, state, message=""):
            pass

    async def recording(*args, **kwargs):
        return {}

    app.indicator = Overlay()
    monkeypatch.setattr(daemon, "record", recording)

    # Recording 1: socket missing -> failed stays True.
    await app.command({"command": "start"})
    await app.active
    assert app.indicator.failed

    # Socket appears under the same WAYLAND_DISPLAY name -> Recording 2 clears failed.
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(runtime / "wayland-1"))
    listener.listen(1)
    try:
        await app.command({"command": "start"})
        await app.active
        assert not app.indicator.failed

        # If the overlay fails on this same live socket (e.g. no wlr-layer-shell),
        # Recording 3 keeps it suppressed instead of retrying every time.
        app.indicator.failed = True
        await app.command({"command": "start"})
        await app.active
        assert app.indicator.failed
    finally:
        listener.close()


@pytest.mark.asyncio
async def test_stale_wayland_socket_falls_over_to_live_manager_display(tmp_path, monkeypatch):
    """A crashed compositor's unlinked-less stale socket is rejected so refresh() adopts
    the live display exported by the systemd user manager."""
    from voxmasq import wayland

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    stale = socket.socket(socket.AF_UNIX)
    stale.bind(str(runtime / "wayland-1"))
    stale.close()  # pathname still exists as a socket, but nothing listens on it

    live = socket.socket(socket.AF_UNIX)
    live.bind(str(runtime / "wayland-2"))
    live.listen(1)

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setattr(wayland, "manager_display", lambda: asyncio.sleep(0, "wayland-2"))
    try:
        assert wayland.socket("wayland-1") is None
        report = await wayland.refresh()
        assert report == {"display": "wayland-2", "connected": True, "error": None}
        assert os.environ["WAYLAND_DISPLAY"] == "wayland-2"
    finally:
        live.close()


@pytest.mark.asyncio
async def test_timed_out_manager_display_reaps_systemctl(tmp_path, monkeypatch):
    """A stalled systemctl subprocess is terminated and reaped when MANAGER_SECONDS expires."""
    from voxmasq import wayland

    pid_file = tmp_path / "systemctl.pid"
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "systemctl").write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 30\n")
    (tools / "systemctl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setattr(wayland, "MANAGER_SECONDS", 0.15)

    assert await wayland.manager_display() is None
    assert pid_file.exists()
    pid = int(pid_file.read_text().strip())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.asyncio
async def test_idle_timeout_disabled_then_evicts_and_restarts(app, monkeypatch):
    app.idle_since -= 10
    await app.evict_idle_backend()
    assert app.backend.ready
    app.config.backends = {"qwen-local": {"idle_timeout_seconds": 5}}
    app.set_state("recording")
    await app.evict_idle_backend()
    assert app.backend.ready
    app.state = "idle"
    await app.evict_idle_backend()
    assert app.state == "idle" and not app.backend.ready and app.backend.closed

    async def recording(config, backend, stop, state, **kwargs):
        state("recording")
        await backend.prepare()
        await stop.wait()
        return {}

    monkeypatch.setattr(daemon, "record", recording)
    await app.command({"command": "start"})
    await recording_started(app)
    assert app.backend.ready
    await app.command({"command": "stop"})
    await app.active
    assert app.state == "idle"


@pytest.mark.asyncio
async def test_start_waits_for_eviction_to_finish(app, monkeypatch):
    app.config.backends = {"qwen-local": {"idle_timeout_seconds": 1}}
    app.idle_since -= 2
    closing = asyncio.Event()
    release = asyncio.Event()

    async def close():
        closing.set()
        await release.wait()
        app.backend.ready = False

    monkeypatch.setattr(app.backend, "close", close)
    eviction = asyncio.create_task(app.evict_idle_backend())
    await closing.wait()
    start = asyncio.create_task(app.command({"command": "start"}))
    await asyncio.sleep(0)
    assert not start.done()
    release.set()
    await eviction
    await start
    await app.command({"command": "cancel"})
    assert app.state == "idle"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, prepares, dictation",
    [
        ("qwen-local", 0, "qwen-local"),
        ("voxtral-api", 1, "voxtral-api, region global"),
        ("muse-api", 1, "muse-api"),
        ("inworld-api", 1, "inworld-api"),
    ],
)
async def test_service_startup_defers_local_inference(
    tmp_path, monkeypatch, capsys, name, prepares, dictation
):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    backend = FakeBackend()
    backend.ready = False
    calls = []

    async def prepare():
        calls.append("prepare")
        backend.ready = True

    monkeypatch.setattr(backend, "prepare", prepare)
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: backend)
    app = daemon.Daemon(
        Config(backend=name, notifications={"enabled": False}), tmp_path / "config.toml"
    )
    save(app.config, app.path)
    task = asyncio.create_task(app.run())
    try:
        async with asyncio.timeout(1):
            while app.state == "starting":
                await asyncio.sleep(0.01)
        assert app.state == "idle"
        assert len(calls) == prepares
        assert app.snapshot()["backend"]["status"] == ("ready" if prepares else "unloaded")
        assert f"Voxmasq: dictation {dictation}; correction pi," in capsys.readouterr().err
    finally:
        app.shutdown.set()
        await task


@pytest.mark.asyncio
async def test_selecting_local_backend_keeps_it_unloaded(app, monkeypatch):
    backend = FakeBackend()
    backend.ready = False

    async def prepare():
        pytest.fail("Selecting local backend must not load the model")

    monkeypatch.setattr(backend, "prepare", prepare)
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: backend)
    await app.command({"command": "backend", "backend": "qwen-local"})
    assert app.state == "idle" and not app.backend.ready


@pytest.mark.asyncio
async def test_configure_logs_the_new_providers(app, capsys):
    request = Config(
        backend="vercel-api",
        output="stdout",
        notifications={"enabled": False},
        correction={"engine": "claude", "reasoning": "medium"},
        overlay={"enabled": False},
    )
    await app.command({"command": "configure", "config": request.as_dict()})
    assert (
        "Voxmasq: dictation vercel-api, model microsoft/mai-transcribe-2-streaming; "
        "correction claude, model claude-sonnet-5-5, reasoning medium\n"
    ) in capsys.readouterr().err
    # pi requests the priority tier only from OpenAI providers.
    request.correction = {"model": "anthropic/claude-sonnet-5-5"}
    await app.command({"command": "configure", "config": request.as_dict()})
    assert "correction pi, model anthropic/claude-sonnet-5-5, reasoning low\n" in (
        capsys.readouterr().err
    )
    request.backend = "voxtral-api"
    request.backends = {"voxtral-api": {"region": "eu"}}
    await app.command({"command": "configure", "config": request.as_dict()})
    assert "Voxmasq: dictation voxtral-api, region eu; correction pi" in capsys.readouterr().err
    request.correction = {"engine": "codex", "speed": "ultrafast"}
    await app.command({"command": "configure", "config": request.as_dict()})
    assert "correction codex, model gpt-6.1-terra, reasoning low, ultrafast\n" in (
        capsys.readouterr().err
    )


@pytest.mark.asyncio
async def test_configure_keeps_instructions_from_their_files(app):
    (app.path.parent / "instructions.toml").write_text(
        '[guild]\nsay = ["guild chat"]\nbefore = "x"\n'
    )
    request = Config(output="stdout", notifications={"enabled": False}, overlay={"enabled": False})
    await app.command({"command": "configure", "config": request.as_dict()})
    assert list(app.config.corrector()["instructions"]) == ["guild"]


@pytest.mark.asyncio
async def test_a_change_that_leaves_the_backend_alone_keeps_it_loaded(app):
    backend = app.backend
    request = Config(
        output="stdout",
        microphone="mic.one",
        notifications={"enabled": False},
        correction={"engine": "claude"},
        overlay={"enabled": False},
    )
    await app.command({"command": "configure", "config": request.as_dict()})
    assert app.backend is backend and not backend.closed
    assert load(app.path).microphone == "mic.one"
    # Selecting the backend again reloads it, to recover a lost worker.
    await app.command({"command": "backend", "backend": app.config.backend})
    assert backend.closed and app.backend is not backend


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments, reloaded",
    [(["backend", "set", "qwen-local"], True), (["microphone", "set", "auto"], False)],
)
async def test_selecting_the_backend_again_reloads_it(app, monkeypatch, arguments, reloaded):
    from voxmasq import cli

    async def control(request, **kwargs):
        return await app.command(request)

    async def sources():
        return []

    monkeypatch.setattr(cli, "control", control)
    monkeypatch.setattr(cli, "microphones", sources)
    save(app.config, app.path)
    backend = app.backend
    assert await cli.dispatch(cli.parser().parse_args(["--config", str(app.path), *arguments])) == 0
    assert backend.closed == reloaded and (app.backend is not backend) == reloaded


@pytest.mark.asyncio
async def test_command_line_settings_hold_through_configuration_commands(app):
    app.overrides = {"output": "stdout"}
    backend = app.backend
    request = Config(notifications={"enabled": False}, correction={"engine": "claude"})
    await app.command({"command": "configure", "config": request.as_dict()})
    # The daemon keeps printing, and the file keeps what it was given.
    assert app.config.output == "stdout" and app.backend is backend
    assert load(app.path).output == "keymasq"
    # The save is then the configuration in use, so the watcher applies nothing.
    assert await app.reload() == [] and app.backend is backend


@pytest.fixture
def watching(tmp_path, monkeypatch, request):
    """A daemon over the files in tmp_path, the notifications it shows, and a wait for
    its watchers' first passes, which take what was saved during startup without a
    notification. The settings file is config.toml unless a test names another, as
    `voxmasq --config` can."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(BackendSpec, "create", lambda spec, config: FakeBackend())
    app = daemon.Daemon(
        Config(backend="voxtral-api", notifications={"enabled": False}, overlay={"enabled": False}),
        tmp_path / getattr(request, "param", "config.toml"),
    )
    save(app.config, app.path)
    shown = []
    monkeypatch.setattr(app.notifications, "show", lambda message, **_: shown.append(message))
    watch, started, starting = app.watch, [], set()

    async def watched(folder, suffix, label, apply, failed):
        async def applied():
            try:
                return await apply()
            finally:
                starting.discard(label)

        started.append(label)
        starting.add(label)
        try:
            await watch(folder, suffix, label, applied, failed)
        finally:
            starting.discard(label)

    monkeypatch.setattr(app, "watch", watched)

    async def settled():
        await until(lambda: started and not starting)

    return app, shown, settled


async def until(condition):
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_saved_instructions_apply_without_restart(tmp_path, watching):
    app, shown, settled = watching

    def instructions():
        return app.config.instructions

    file = tmp_path / "instructions.toml"
    # Saved after the configuration was read, before the watcher started.
    file.write_text('[guild]\nsay = ["guild chat"]\nbefore = "x"\n')
    task = asyncio.create_task(app.run())
    try:
        await until(lambda: "guild" in instructions())
        assert shown == []
        # Every watcher's first pass is over, so the next change is announced.
        await settled()
        # The file may be removed; it comes back with the shipped instructions.
        file.unlink()
        await until(lambda: "guild" not in instructions() and "translate" in instructions())
        # The notification follows the reload, so a loaded machine can see it later.
        await until(lambda: shown != [])
        assert shown == ["Instructions loaded"]
        file.write_text('[guild]\nsay = ["guild chat"]\nbefore = "x"\n')
        await until(lambda: "guild" in instructions())
        file.write_text("[guild]\nsay = [")
        await until(lambda: "not loaded" in shown[-1])
        assert instructions()["guild"]["say"] == ["guild chat"]
        # Status names the file that failed, for the settings app to show.
        assert app.snapshot()["reload"]["file"] == "instructions.toml"
        # A phrase another instruction already uses keeps the previous ones too.
        file.write_text(
            '[guild]\nsay = ["copy"]\nbefore = "x"\n[copy]\nsay = ["copy"]\ninsert = "clipboard"\n'
        )
        await until(lambda: "share the phrase" in shown[-1])
        file.write_text('[guild]\nsay = ["clan chat"]\nbefore = "x"\n')
        await until(lambda: instructions()["guild"]["say"] == ["clan chat"])
        # The outcome is noted after the instructions apply and the vocabulary is read.
        await until(lambda: app.snapshot()["reload"]["ok"])
        # Each recording reads the vocabulary, but a broken one is reported when saved.
        (tmp_path / "vocabulary.toml").write_text("terms = [")
        await until(lambda: shown[-1].startswith("Vocabulary not loaded"))
        assert app.snapshot()["reload"]["file"] == "vocabulary.toml"
    finally:
        app.shutdown.set()
        await task


@pytest.mark.asyncio
@pytest.mark.parametrize("watching", ["config.toml", "voxmasq.conf"], indirect=True)
async def test_saved_settings_apply_without_restart(tmp_path, watching):
    app, shown, settled = watching
    backend, text = app.backend, app.path.read_text()
    # Saved after the configuration was read, before the watcher started.
    app.path.write_text(text + '\n[correction]\nengine = "claude"\n')
    task = asyncio.create_task(app.run())
    try:
        await until(lambda: app.config.value("correction", "engine") == "claude")
        assert shown == []
        # Every watcher's first pass is over, so the next change is announced.
        await settled()
        # A correction change leaves the backend, and a model it loaded, alone.
        app.path.write_text(text + '\n[correction]\nengine = "claude"\ntimeout_seconds = 30\n')
        await until(lambda: app.config.value("correction", "timeout_seconds") == 30)
        # The notice follows once the vocabulary is read too.
        await until(lambda: shown)
        assert app.backend is backend and shown == ["Settings loaded"]
        # An invalid file keeps the settings in use.
        app.path.write_text("backend = [")
        await until(lambda: "Configuration not loaded" in shown[-1])
        assert app.snapshot()["reload"]["file"] == app.path.name
        assert app.config.value("correction", "engine") == "claude"
        app.path.write_text(text.replace("voxtral-api", "muse-api"))
        await until(lambda: app.config.backend == "muse-api")
        assert backend.closed and app.backend is not backend
    finally:
        app.shutdown.set()
        await task


@pytest.mark.asyncio
async def test_invalid_vocabulary_can_be_fixed_without_backend_reconfiguration(app, monkeypatch):
    file = app.path.parent / "vocabulary.toml"
    file.write_text("invalid TOML")
    app.backend.ready = False
    await app.command({"command": "start"})
    await app.active
    assert app.state == "idle" and app.error
    file.write_text('[replacements]\n"key mask" = "Keymasq"\n')
    terms = app.path.parent / "terms"
    terms.mkdir()
    (terms / "default.txt").write_text("Hyprland\n")
    seen = []

    async def recording(config, backend, stop, state, **kwargs):
        seen.append((kwargs["mappings"], kwargs["terms"]))
        return {}

    monkeypatch.setattr(daemon, "record", recording)
    await app.command({"command": "start"})
    await app.active
    assert app.state == "idle" and not app.error
    assert seen == [({"key mask": "Keymasq"}, ["Hyprland"])]


@pytest.mark.asyncio
async def test_start_merges_requested_and_instruction_term_lists(app, monkeypatch):
    terms = app.path.parent / "terms"
    terms.mkdir()
    (terms / "default.txt").write_text("Voxmasq\nPipeWire\n")
    (terms / "wow.txt").write_text("WeakAuras\nMythic+\n")
    (terms / "raid.txt").write_text("Orgrimmar\nweakauras\n")
    app.config.instructions = {
        "party": {"before": "/p ", "terms": ["wow"]},
    }
    seen = []

    async def recording(config, backend, stop, state, **kwargs):
        seen.append(kwargs["terms"])
        return {}

    monkeypatch.setattr(daemon, "record", recording)
    # Unknown list fails fast before starting a recording.
    with pytest.raises(ValueError, match="Unknown term list: missing"):
        await app.command({"command": "start", "terms": ["missing"]})
    assert app.state == "idle"

    # Explicit --terms come first, then instruction terms, then default list.
    await app.command({"command": "start", "with": ["party"], "terms": ["raid"]})
    await app.active
    assert seen == [["Orgrimmar", "weakauras", "Mythic+", "Voxmasq", "PipeWire"]]


@pytest.mark.asyncio
async def test_daemon_suggest_command(app, monkeypatch):
    from voxmasq import correction

    seen = []

    async def fake_suggest(config, topic, *, existing=(), count=40):
        seen.append((topic, list(existing), count))
        return ["WeakAuras", "Mythic+"]

    monkeypatch.setattr(correction, "suggest_terms", fake_suggest)
    response = await app.command(
        {
            "command": "suggest",
            "topic": "World of Warcraft",
            "existing": ["Keymasq"],
            "count": 15,
            "config_path": str(app.path.resolve()),
        }
    )
    assert response["status"] == "ok"
    assert response["terms"] == ["WeakAuras", "Mythic+"]
    assert seen == [("World of Warcraft", ["Keymasq"], 15)]


@pytest.mark.asyncio
async def test_terms_folder_watcher_reports_reloads_and_errors(tmp_path, watching):
    app, shown, _ = watching
    task = asyncio.create_task(app.run())
    try:
        await until(lambda: app.state == "idle" and app.snapshot()["reload"] is not None)
        first = app.snapshot()["reload"]["at"]
        terms = tmp_path / "terms"
        terms.mkdir()
        (terms / "wow.txt").write_text("WeakAuras\n")
        await until(
            lambda: app.snapshot()["reload"]["at"] > first and app.snapshot()["reload"]["ok"]
        )
        (terms / "wow.txt").write_text("bad\x1bterm\n")
        await until(lambda: shown and shown[-1].startswith("Vocabulary not loaded"))
        assert app.snapshot()["reload"]["file"] == "terms"
        (terms / "wow.txt").write_text("WeakAuras\nMythic+\n")
        await until(lambda: app.snapshot()["reload"]["ok"])
        (terms / "bad name.txt").write_text("Okay\n")
        await until(lambda: not app.snapshot()["reload"]["ok"])
        assert app.snapshot()["reload"]["file"] == "terms"
        (terms / "bad name.txt").unlink()
        await until(lambda: app.snapshot()["reload"]["ok"])
        (tmp_path / "instructions.toml").write_text('[wow]\nalways = true\nterms = ["missing"]\n')
        await until(
            lambda: (
                not app.snapshot()["reload"]["ok"]
                and app.snapshot()["reload"]["file"] == "instructions.toml"
            )
        )
        assert "missing" in app.snapshot()["reload"]["error"]
    finally:
        app.shutdown.set()
        await task


@pytest.mark.asyncio
async def test_daemon_suggest_busy_guard_and_disconnect_cancels(app, monkeypatch, tmp_path):
    import json

    from voxmasq import client, correction

    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_suggest(config, topic, *, existing=(), count=40):
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(correction, "suggest_terms", slow_suggest)
    sock = tmp_path / "control.sock"
    server = await asyncio.start_unix_server(app.client, path=str(sock))
    try:
        _r1, w1 = await asyncio.open_unix_connection(str(sock))
        w1.write(
            (
                json.dumps(
                    {
                        "command": "suggest",
                        "topic": "WoW",
                        "config_path": str(app.path.resolve()),
                        "protocol": client.PROTOCOL,
                    }
                )
                + "\n"
            ).encode()
        )
        await w1.drain()
        await asyncio.wait_for(started.wait(), 2)
        with pytest.raises(daemon.CommandError, match="Another term suggestion is running"):
            await app.command(
                {
                    "command": "suggest",
                    "topic": "Dev",
                    "config_path": str(app.path.resolve()),
                }
            )
        with pytest.raises(daemon.CommandError, match="A term suggestion is running"):
            await app.command(
                {
                    "command": "configure",
                    "config_path": str(app.path.resolve()),
                }
            )
        w1.close()
        await w1.wait_closed()
        await asyncio.wait_for(cancelled.wait(), 2)
        await until(lambda: not app.suggesting)
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_start_flags_apply_to_that_recording_only(app, monkeypatch):
    from voxmasq import cli

    # An instruction without phrases can only be chosen at start.
    app.config.instructions = {
        "clean-up": {"prompt": "Clean it up."},
        "type": {"say": ["type"], "insert": "type"},
    }
    started = []

    async def recording(config, backend, stop, state, chosen, **kwargs):
        started.append((config.corrector(), chosen))
        state("recording")
        await stop.wait()
        return {}

    async def control(request):
        return await app.command(request)

    monkeypatch.setattr(daemon, "record", recording)
    monkeypatch.setattr(cli, "control", control)

    async def start(*flags):
        return await cli.dispatch(cli.parser().parse_args(["start", *flags]))

    with pytest.raises(ValueError, match="needs correction on"):
        await start("--with", "clean-up")
    with pytest.raises(ValueError, match="Unknown instruction: nope"):
        await start("--correction", "--with", "nope")
    assert app.state == "idle" and app.active is None
    assert await start("--correction", "--with", "clean-up", "--with", "type") == 0
    await recording_started(app)
    await app.command({"command": "stop"})
    await app.active
    [(settings, chosen)] = started
    assert settings["instructions"]["clean-up"]["always"] is True
    assert list(chosen) == ["clean-up", "type"] and chosen["type"]["insert"] == "type"
    # The daemon's own configuration is unchanged for the next recording.
    assert app.config.corrector() is None
