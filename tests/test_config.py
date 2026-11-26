import os
import shutil
import tomllib
from unittest.mock import AsyncMock

import pytest

from voxmasq import config as settings
from voxmasq.config import Config, api_key, atomic_write, load, restore_instructions, save


def test_generic_backend_config_roundtrip(tmp_path):
    config = Config(
        backend="voxtral-api",
        backends={
            "qwen-local": {"chunk_ms": 320, "idle_timeout_seconds": 0},
            "voxtral-api": {"api_key_file": "/private/key"},
            "muse-api": {"api_key_file": "/private/meta-key", "sample_rate": 24000},
        },
        keymasq={"ordered": False, "insert": "clipboard", "paste_shortcut": "ctrl+shift+v"},
        notifications={"enabled": False},
        correction={"engine": "claude", "reasoning": "medium"},
        overlay={"style": "wave", "position": "top", "margin": 24},
        instructions={
            "guild": {"say": ["guild chat"], "at": "start", "before": "<macro:G>", "insert": "type"}
        },
    )
    (tmp_path / "instructions.toml").write_text(
        '[guild]\nsay = ["guild chat"]\nat = "start"\nbefore = "<macro:G>"\ninsert = "type"\n'
    )
    path = tmp_path / "config.toml"
    save(config, path)
    assert load(path) == config
    assert path.stat().st_mode & 0o777 == 0o600
    # Instructions live only in their own file.
    assert "instructions" not in tomllib.loads(path.read_text())


SHIPPED = {"send", "type", "copy", "paste", "translate", "clean-up", "path", "address"}


def test_absent_instructions_file_starts_with_the_shipped_ones(tmp_path, monkeypatch):
    # Packaged files are read-only, as in the Nix store.
    packaged = tmp_path / "packaged"
    shutil.copytree(settings.DEFAULT_INSTRUCTIONS, packaged)
    for file in packaged.iterdir():
        file.chmod(0o444)
    monkeypatch.setattr(settings, "DEFAULT_INSTRUCTIONS", packaged)
    path = tmp_path / "home" / "config.toml"
    file = path.parent / "instructions.toml"
    assert set(load(path).instructions) == SHIPPED
    # The copy belongs to the user, and those that wrap the text come first.
    assert file.stat().st_mode & 0o777 == 0o600
    assert list(load(path).instructions)[:2] == ["send", "type"]
    assert file.read_text().startswith(settings.INSTRUCTIONS_HEADER)
    # Deleted tables stay deleted, until restored.
    text = file.read_text()
    text = text.replace(settings.shipped_block("path"), "").replace(
        'say = ["send"]', 'say = ["over"]'
    )
    file.write_text(text)
    assert set(load(path).instructions) == SHIPPED - {"path"}
    assert restore_instructions(file) == ["path"]
    assert load(path).instructions["send"]["say"] == ["over"]
    # Naming one replaces its edited table.
    assert restore_instructions(file, ["send"]) == ["send"]
    assert load(path).instructions["send"]["say"] == ["send"]
    file.write_text("# Nothing yet.\n")
    assert load(path).instructions == {}
    # A configuration folder that cannot be written still gets the shipped ones.
    file.unlink()
    path.parent.chmod(0o500)
    try:
        assert set(load(path).instructions) == SHIPPED
    finally:
        path.parent.chmod(0o700)
    assert not file.exists()


def test_restoring_keeps_the_rest_of_the_file(tmp_path):
    file = tmp_path / "instructions.toml"
    text = (
        '# My instructions.\n\n# Sends it.\n[send]\nsay = ["send it"]\nat = "end"\n'
        'after = "<enter>"\n\n# Party chat.\n[to_party]\nbefore = "/p "\n'
    )
    file.write_text(text)
    assert restore_instructions(file, ["send"]) == ["send"]
    assert file.read_text() == text.replace("send it", "send")
    # Missing ones are added at the end, each with its comment.
    assert "copy" in restore_instructions(file)
    assert file.read_text().startswith(text.replace("send it", "send"))
    assert '\n\n# "Copy, good morning"' in file.read_text()


def test_restoring_never_breaks_a_working_file(tmp_path):
    file = tmp_path / "instructions.toml"
    file.write_text('[web]\nsay = ["address"]\nbefore = "x"\n')
    # The shipped address instruction is said with the same phrase.
    with pytest.raises(ValueError, match="share the phrase"):
        restore_instructions(file)
    assert file.read_text() == '[web]\nsay = ["address"]\nbefore = "x"\n'
    with pytest.raises(ValueError, match="ships no instruction named web"):
        restore_instructions(file, ["web"])
    # A file that is not TOML cannot be edited table by table.
    file.write_text("[send\n")
    with pytest.raises(ValueError, match="nothing was restored"):
        restore_instructions(file, ["send"])
    assert file.read_text() == "[send\n"


@pytest.mark.parametrize(
    ("name", "text", "error"),
    [
        ("config.toml", '[instructions.send]\nsay = ["over"]\n', "Unknown top-level"),
        ("instructions.toml", "[guild]\nsay = [", "instructions.toml"),
        # Every instruction is a table.
        ("instructions.toml", 'say = ["guild chat"]\n', "say is not an instruction"),
    ],
)
def test_misplaced_or_invalid_instructions_are_rejected(tmp_path, name, text, error):
    path = tmp_path / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    with pytest.raises(ValueError, match=error):
        load(tmp_path / "config.toml")


@pytest.mark.parametrize(
    "config",
    [
        Config(backend="unknown"),
        Config(backends={"qwen-local": {"idle_timeout_seconds": -1}}),
        Config(notifications={"enabled": "yes"}),
        Config(notifications={"unknown": True}),
        Config(notifications=False),
        Config(backends={"voxtral-api": {"api_key": "never-store-inline"}}),
        Config(keymasq={"ordered": "yes"}),
        Config(backends={"qwen-local": {"chunk_ms": 17}}),
        Config(keymasq={"insert": "stream"}),
        Config(keymasq={"paste_shortcut": "<shortcut:ctrl+v>"}),
        Config(correction={"engine": "openai"}),
        Config(correction={"reasoning": "max"}),
        Config(correction={"engine": "claude", "reasoning": "off"}),
        Config(correction={"engine": "codex", "reasoning": "minimal"}),
        Config(correction={"speed": "ludicrous"}),
        Config(correction={"timeout_seconds": 0}),
        Config(correction={"batch_seconds": -1}),
        Config(overlay={"position": "left"}),
        # An instruction does something, at the start or the end.
        Config(instructions={"guild": {"say": ["guild chat"], "at": "start"}}),
        Config(instructions={"guild": {"say": ["guild chat"], "at": "middle", "before": "x"}}),
        Config(instructions={"guild": {"say": ["guild chat"], "at": "start", "after": "a\nb"}}),
        Config(instructions={"guild chat": {"say": ["guild"], "at": "start", "before": "x"}}),
        Config(instructions={"send": {"keys": "<enter>"}}),
        Config(instructions={"send": {"insert": "print"}}),
        Config(instructions={"send": {"say": ["!"], "after": "<enter>"}}),
        # Controls must not combine with the dictated text or the next control.
        Config(instructions={"guild": {"say": ["guild chat"], "at": "start", "before": "<"}}),
        Config(instructions={"send": {"after": "x\\"}}),
        Config(instructions={"send": {"paste_shortcut": "<ctrl+v>"}}),
        Config(instructions={"send": {"paste_shortcut": "ctrl+"}}),
        Config(keymasq={"paste_shortcut": "v"}),
        # Keymasq knows no such modifier, and a shortcut ends with a key that is not one.
        Config(keymasq={"paste_shortcut": "vctrl+a"}),
        Config(keymasq={"paste_shortcut": "ctrl+shift"}),
        Config(instructions={"send": {"paste_settle_ms": -1}}),
        Config(instructions={"party": {"before": "/p ", "down_ms": 5000}}),
        # Instructions without phrases can still be chosen at start, so they are checked.
        Config(instructions={"guild": {"before": "<"}}),
        # A discard is only said, and leaves nothing to wrap or change.
        Config(instructions={"scratch": {"discard": True}}),
        Config(instructions={"scratch": {"say": ["scratch that"], "discard": True, "always": True}}),
        Config(instructions={"scratch": {"say": ["scratch that"], "discard": True, "after": "x"}}),
        Config(instructions={"scratch": {"say": ["scratch that"], "discard": False}}),
        # Phrases must identify one instruction at their edge.
        Config(
            instructions={
                "send": {"say": ["send"], "at": "end", "after": "<enter>"},
                "over": {"say": ["Send"], "at": "end", "after": "<enter>"},
            }
        ),
        # A prompt needs text, changes the whole dictation from its start, and is
        # what streaming is about.
        Config(instructions={"polish": {"say": ["polish"], "prompt": " "}}),
        Config(instructions={"polish": {"say": ["polish"], "prompt": "Polish it.", "at": "end"}}),
        Config(instructions={"polish": {"say": ["polish"], "before": "x", "stream": False}}),
        # A slot matches any word, so these two phrases match the same words.
        Config(
            instructions={
                "en": {"say": ["translate to English"], "before": "x"},
                "translate": {"say": ["translate to {language}"], "prompt": "Translate."},
            }
        ),
    ],
)
def test_invalid_settings_are_rejected(config):
    with pytest.raises(ValueError):
        config.validate()


def test_the_model_hears_spoken_instructions_and_prompts_that_always_apply():
    config = Config(
        instructions={
            "send": {"say": ["send"], "at": "end", "after": "<enter>"},
            # Without phrases: chosen with --with, or always on.
            "party": {"before": "/p ", "after": "<enter>"},
            "formal": {"prompt": "Make it formal."},
            "tidy": {"prompt": "Tidy it.", "always": True},
            "space": {"paste_settle_ms": 0, "always": True},
        }
    ).validate()
    assert list(config.corrector()["instructions"]) == ["send", "tidy"]
    # Always-on instructions apply to every dictation, before the chosen ones.
    _, applied = config.choose(["party"])
    assert list(applied) == ["tidy", "space", "party"]
    # One that is also chosen counts as chosen, so its settings win.
    _, applied = config.choose(["tidy"])
    assert list(applied) == ["space", "tidy"]


def test_private_credentials_and_environment_override(tmp_path, monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    path = tmp_path / "key"
    atomic_write(path, "test-file-value\n")
    opts = {"api_key_file": str(path)}
    assert api_key(opts) == "test-file-value"
    os.chmod(path, 0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        api_key(opts)
    monkeypatch.setenv("MISTRAL_API_KEY", "test-env-value")
    assert api_key(opts) == "test-env-value"


def test_muse_credentials_are_separate_from_mistral(tmp_path, monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", "mistral-only")
    monkeypatch.delenv("META_API_KEY", raising=False)
    options = {"api_key_file": str(tmp_path / "meta-key")}
    with pytest.raises(ValueError, match="configure muse-api"):
        api_key(options, "muse-api")
    atomic_write(options["api_key_file"], "meta-file-key\n")
    assert api_key(options, "muse-api") == "meta-file-key"
    monkeypatch.setenv("META_API_KEY", "meta-env-key")
    assert api_key(options, "muse-api") == "meta-env-key"
    assert api_key(options) == "mistral-only"


def test_muse_configuration_fields():
    from voxmasq.cli import configure_fields

    config = Config(backend="muse-api")
    assert config.options()["sample_rate"] == 24000
    assert config.options()["chunk_ms"] == 80
    assert config.options()["api_key_file"].endswith("/credentials/muse-api")
    configure_fields(config, "muse-api", [("sample_rate", "16000"), ("chunk_ms", "160")])
    assert config.options()["sample_rate"] == 16000
    assert config.options()["chunk_ms"] == 160


@pytest.mark.parametrize("field, value", [("sample_rate", 44100), ("chunk_ms", 40)])
def test_invalid_muse_audio_settings(field, value):
    with pytest.raises(ValueError):
        Config(backends={"muse-api": {field: value}}).validate()


@pytest.mark.asyncio
async def test_doctor_reads_actual_keymasq_connection_field(tmp_path, monkeypatch, capsys):
    import asyncio
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.setenv("MISTRAL_API_KEY", "test-only")
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    socket = tmp_path / "session.sock"
    requests = []

    async def session(reader, writer):
        requests.append(json.loads(await reader.readline()))
        writer.write(b'{"status":"ok","keymasqd_connected":true}\n')
        await writer.drain()
        await reader.read()
        writer.close()

    config = Config(backend="voxtral-api", keymasq={"session_socket": str(socket)})
    path = tmp_path / "config.toml"
    save(config, path)
    server = await asyncio.start_unix_server(session, path=socket)
    async with server:
        assert await dispatch(Namespace(command="doctor", config=path)) == 0
    assert requests == [{"command": "get_status"}]
    assert json.loads(capsys.readouterr().out)["checks"]["keymasq"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gpu, installed, options, code, report",
    [
        # auto: 1.7B on a GPU, 0.6B on the CPU.
        (True, ["1.7b"], {}, 0, {"device": "gpu", "model": "1.7b"}),
        (False, ["1.7b", "0.6b"], {}, 0, {"device": "cpu", "model": "0.6b"}),
        # Only 1.7B and no GPU: 1.7B lags on the CPU, so auto does not pick it.
        (False, ["1.7b"], {}, 1, {"error": "the CPU needs Qwen3-ASR 0.6B"}),
        (False, ["1.7b"], {"device": "gpu"}, 1, {"error": "No supported GPU available"}),
        # Explicit settings win over what the GPU check finds.
        (True, ["1.7b"], {"device": "cpu", "model": "1.7b"}, 0, {"device": "cpu"}),
        (True, ["1.7b"], {"model": "0.6b"}, 1, {"error": "Qwen3-ASR 0.6B is not installed"}),
    ],
)
async def test_doctor_reports_the_local_device_and_model(
    gpu, installed, options, code, report, monkeypatch, tmp_path, capsys
):
    import json
    import sys
    from argparse import Namespace

    from voxmasq.cli import dispatch

    worker = tmp_path / "bin" / "qwen-live-worker"
    worker.parent.mkdir()
    worker.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"assert sys.argv[1:] == ['--check-gpu']\n"
        f"sys.stderr.write('No supported GPU available\\n')\nsys.exit({0 if gpu else 1})\n"
    )
    worker.chmod(0o755)
    for model in installed:
        (tmp_path / "models" / model).mkdir(parents=True)
    monkeypatch.setenv("VOXMASQ_QWEN_WORKER", str(worker))
    monkeypatch.setenv("VOXMASQ_QWEN_MODELS", str(tmp_path / "models"))
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    path = tmp_path / "config.toml"
    save(Config(backend="qwen-local", output="stdout", backends={"qwen-local": options}), path)
    assert await dispatch(Namespace(command="doctor", config=path)) == code
    printed = json.loads(capsys.readouterr().out)
    for key, value in report.items():
        assert value in printed[key]


@pytest.mark.asyncio
async def test_doctor_reports_configuration_failure(monkeypatch, tmp_path, capsys):
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    path = tmp_path / "config.toml"
    save(Config(backend="voxtral-api", output="stdout"), path)
    assert await dispatch(Namespace(command="doctor", config=path)) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["backend"] == "voxtral-api"
    assert report["checks"]["configuration"] is False
    assert report["error"]


@pytest.mark.asyncio
async def test_doctor_reports_keymasq_unavailable(monkeypatch, tmp_path, capsys):
    import json
    from argparse import Namespace

    from voxmasq.cli import dispatch

    monkeypatch.setenv("MISTRAL_API_KEY", "test-only")
    monkeypatch.setattr("shutil.which", lambda name: "/tool/" + name)
    path = tmp_path / "config.toml"
    save(
        Config(
            backend="voxtral-api",
            keymasq={"session_socket": str(tmp_path / "missing.sock")},
        ),
        path,
    )
    assert await dispatch(Namespace(command="doctor", config=path)) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["checks"]["keymasq"] is False
    assert report["checks"]["configuration"] is True
    assert report["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name, valid", [("mic.one", True), ("auto", True), ("missing", False)])
async def test_microphone_set_validates_against_pw_dump(name, valid, monkeypatch, tmp_path):
    from argparse import Namespace
    from unittest.mock import AsyncMock

    from voxmasq.cli import dispatch

    async def sources():
        return [{"name": "mic.one", "description": "Mic One"}]

    monkeypatch.setattr("voxmasq.cli.microphones", sources)
    applied = AsyncMock(return_value=0)
    monkeypatch.setattr("voxmasq.cli.apply_config", applied)
    args = Namespace(command="microphone", action="set", name=name, config=tmp_path / "c.toml")
    if valid:
        assert await dispatch(args) == 0
        applied.assert_awaited_once()
    else:
        with pytest.raises(ValueError, match="Unknown PipeWire source"):
            await dispatch(args)


@pytest.mark.asyncio
async def test_microphone_prompt_is_also_validated(monkeypatch, tmp_path):
    from argparse import Namespace
    from unittest.mock import AsyncMock

    from voxmasq.cli import dispatch

    monkeypatch.setattr(
        "voxmasq.cli.choose_microphone",
        AsyncMock(return_value=[{"name": "mic.two", "description": "Mic Two"}]),
    )
    monkeypatch.setattr("voxmasq.cli.prompt", lambda label, default: "mic.two")
    monkeypatch.setattr("voxmasq.cli.apply_config", AsyncMock(return_value=0))
    args = Namespace(command="microphone", action="set", name=None, config=tmp_path / "c.toml")
    assert await dispatch(args) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("running", [False, True])
async def test_configure_inactive_backend_without_selected_credentials(
    tmp_path, monkeypatch, running
):
    from voxmasq import cli
    from voxmasq.daemon import Daemon

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("VOXMASQ_DEFAULT_BACKEND", "voxtral-api")
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    monkeypatch.delenv("META_API_KEY", raising=False)
    path = tmp_path / "config.toml"
    key = tmp_path / "meta-key"
    atomic_write(key, "test-meta-key\n")
    app = Daemon(Config(backend="voxtral-api"), path)
    app.state = "error"
    app.error = "Missing Mistral credentials"
    original = app.backend

    async def control(request, **kwargs):
        return await app.command(request) if running else None

    monkeypatch.setattr(cli, "control", control)
    args = cli.parser().parse_args(
        [
            "--config",
            str(path),
            "backend",
            "configure",
            "muse-api",
            "--set",
            "api_key_file",
            str(key),
            "--set",
            "sample_rate",
            "16000",
        ]
    )
    assert await cli.dispatch(args) == 0
    saved = load(path)
    assert saved.backend == "voxtral-api"
    assert saved.options("muse-api")["sample_rate"] == 16000
    assert api_key(saved.options("muse-api"), "muse-api") == "test-meta-key"
    assert app.backend is original
    assert app.state == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["busy", "saved", "lost_reply", "invalid", "save_failed"])
async def test_credentials_change_only_with_saved_configuration(tmp_path, monkeypatch, outcome):
    from voxmasq import cli
    from voxmasq.config import credential_path
    from voxmasq.daemon import Daemon

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("META_API_KEY", raising=False)
    path = tmp_path / "config.toml"
    old_key = credential_path("muse-api")
    atomic_write(old_key, "old-test-key\n")
    config = Config(backend="muse-api", notifications={"enabled": False})
    save(config, path)
    app = Daemon(config, path)
    app.state = "idle"
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda label: "new-test-key")
    # The provider accepts the key; this test is about what is saved afterwards.
    monkeypatch.setattr("voxmasq.configure.check_key", AsyncMock(return_value="new-test-key"))
    monkeypatch.setattr(
        cli, "prompt", lambda label, default: "999" if outcome == "invalid" else str(default)
    )

    async def control(request, **kwargs):
        assert old_key.read_text() == "old-test-key\n"
        if outcome == "busy":
            return {
                "status": "error",
                "message": "Stop the recording before changing configuration",
            }
        try:
            response = await app.command(request)
        except OSError as error:
            return {"status": "error", "message": str(error)}
        if outcome == "lost_reply":
            raise ConnectionError("Reply lost")
        return response

    monkeypatch.setattr(cli, "control", control)
    if outcome == "save_failed":

        def fail_save(*args):
            raise OSError("Cannot save configuration")

        monkeypatch.setattr("voxmasq.daemon.save", fail_save)
    args = cli.parser().parse_args(["--config", str(path), "backend", "configure", "muse-api"])
    if outcome in {"invalid", "lost_reply"}:
        with pytest.raises((ValueError, ConnectionError, OSError)):
            await cli.dispatch(args)
    else:
        assert await cli.dispatch(args) == (1 if outcome in {"busy", "save_failed"} else 0)
    saved = load(path)
    assert old_key.read_text() == "old-test-key\n"
    committed = outcome in {"saved", "lost_reply"}
    assert api_key(saved.options(), "muse-api") == ("new-test-key" if committed else "old-test-key")
    files = list(old_key.parent.iterdir())
    assert len(files) == (2 if committed else 1)
    assert all(file.stat().st_mode & 0o777 == 0o600 for file in files)


@pytest.mark.asyncio
@pytest.mark.parametrize("contents", ['backend = "typo"\n', "backend = [", "unknown = true\n"])
async def test_doctor_reports_invalid_config_as_json(tmp_path, capsys, contents):
    import json

    from voxmasq.cli import dispatch, parser

    path = tmp_path / "config.toml"
    path.write_text(contents)
    assert await dispatch(parser().parse_args(["--config", str(path), "doctor"])) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["backend"] is None
    assert report["checks"]["configuration"] is False
    assert report["error"]


TRANSLATE = {"say": ["translate to {language}"], "prompt": "Translate into {language}."}


def test_chosen_slots_are_filled_from_the_command_line():
    config, _ = Config(instructions={"translate": TRANSLATE}).choose(
        ["translate:language=Brazilian Portuguese"]
    )
    entry = config.corrector()["instructions"]["translate"]
    assert entry["prompt"] == "Translate into Brazilian Portuguese."
    assert entry["always"] is True


@pytest.mark.parametrize(
    "choice, error",
    [
        ("translate", "needs a value for each slot: --with translate:language=VALUE"),
        ("translate:tone=formal", "has no slot tone"),
        ("translate:language", "NAME:SLOT=VALUE"),
        ("translate:language=a\nb", "one short line"),
        ("send:language=English", "send has no slot language"),
    ],
)
def test_chosen_slots_are_checked(choice, error):
    with pytest.raises(ValueError, match=error):
        Config(instructions={"translate": TRANSLATE, "send": {"after": "<enter>"}}).choose([choice])


COMMENTED = """\
# My settings.
backend = "voxtral-api" # the EU one
output = "stdout"

[backends.voxtral-api]
region = "eu"

[correction]
engine = "codex" # on my plan
model = "gpt-6.1-terra"
# reasoning = "medium"

# How the overlay looks.
[overlay]
position = "top"
"""


def test_saving_keeps_the_comments_and_layout_of_what_did_not_change(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(COMMENTED)
    config = load(path)
    config.correction = {"engine": "claude", "timeout_seconds": 30}
    config.backends["muse-api"] = {"sample_rate": 16000}
    save(config, path)
    assert (
        path.read_text()
        == """\
# My settings.
backend = "voxtral-api" # the EU one
output = "stdout"

[backends.voxtral-api]
region = "eu"

[backends.muse-api]
sample_rate = 16000

[correction]
engine = "claude" # on my plan
# reasoning = "medium"
timeout_seconds = 30

# How the overlay looks.
[overlay]
position = "top"
"""
    )


@pytest.mark.parametrize(
    "text, values",
    [
        # A line of a multi-line string can look like a table.
        ('command = """first\n[section]\nlast"""\n', {"command": "first\n[section]\nlast"}),
        # Tables of one parent may be written apart from each other.
        (
            (
                '[backends.voxtral-api]\nregion = "eu"\n\n[overlay]\nposition = "top"\n\n'
                "[backends.muse-api]\nchunk_ms = 160\n"
            ),
            {
                "backends": {
                    "voxtral-api": {"region": "eu"},
                    "muse-api": {"chunk_ms": 160},
                    "vercel-api": {"chunk_ms": 160},
                },
                "overlay": {"position": "top"},
            },
        ),
        # Comments that head the file stay above what is added.
        ("# My settings.\n", {"backend": "muse-api"}),
        ("# My settings.\n", {}),
    ],
)
def test_any_valid_file_reads_back_as_what_was_saved(tmp_path, text, values):
    path = tmp_path / "config.toml"
    path.write_text(text)
    settings.write_toml(path, {**values, "correction": {"engine": "claude"}})
    assert tomllib.loads(path.read_text()) == {**values, "correction": {"engine": "claude"}}
    assert path.read_text().startswith(text.splitlines()[0])


def test_a_file_that_cannot_be_read_is_never_replaced(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("# My settings.\nbackend = [\n")
    with pytest.raises(ValueError, match="left unchanged"):
        settings.write_toml(path, {"backend": "muse-api"})
    assert path.read_text() == "# My settings.\nbackend = [\n"


def test_a_new_file_holds_only_what_was_chosen(tmp_path):
    path = tmp_path / "config.toml"
    save(Config(backend="muse-api", correction={"engine": "claude"}), path)
    assert path.read_text() == 'backend = "muse-api"\n\n[correction]\nengine = "claude"\n'
    # Configuring a backend adds what differs from its defaults.
    from voxmasq.cli import configure_fields

    config = load(path)
    configure_fields(config, "muse-api", [("sample_rate", "16000"), ("chunk_ms", "80")])
    assert config.backends == {"muse-api": {"sample_rate": 16000}}


async def run(path, *arguments):
    from voxmasq import cli

    return await cli.dispatch(cli.parser().parse_args(["--config", str(path), *arguments]))


@pytest.mark.asyncio
async def test_correction_command_changes_the_engine_and_its_settings(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text(COMMENTED)
    # A model and reasoning level belong to their engine, so a new engine starts with its own.
    assert await run(path, "correction", "set", "--engine", "claude", "--speed", "standard") == 0
    assert load(path).correction == {"engine": "claude", "speed": "standard"}
    assert 'model = "claude-sonnet-5-5" # default' in capsys.readouterr().out
    assert (
        await run(path, "correction", "set", "--model", "claude-opus-5-5", "--timeout", "30") == 0
    )
    assert await run(path, "correction", "set", "--speed", "default") == 0
    assert await run(path, "correction", "off") == 0
    assert load(path).correction == {
        "engine": "claude",
        "model": "claude-opus-5-5",
        "timeout_seconds": 30,
        "enabled": False,
    }
    assert load(path).corrector() is None
    with pytest.raises(ValueError, match="reasoning for claude"):
        await run(path, "correction", "set", "--reasoning", "minimal")
    # The comments are still there.
    assert "# How the overlay looks." in path.read_text()


@pytest.mark.asyncio
async def test_output_command_writes_only_what_was_chosen(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text(COMMENTED)
    assert (
        await run(
            path,
            "output",
            "set",
            "--insert",
            "type",
            "--overlay-position",
            "top",
            "--no-notifications",
            # The default, not in the file: nothing to write.
            "--trailing-space",
        )
        == 0
    )
    config = load(path)
    assert config.keymasq == {"insert": "type"}
    assert config.overlay == {"style": "wave", "position": "top"}
    assert config.notifications == {"enabled": False}
    assert 'position = "top" # default' not in capsys.readouterr().out
    # Keymasq reads a shortcut in any case.
    assert (
        await run(path, "output", "set", "--insert", "default", "--paste-shortcut", "Ctrl+V") == 0
    )
    assert load(path).keymasq == {"paste_shortcut": "Ctrl+V"}
    with pytest.raises(ValueError, match="paste_shortcut"):
        await run(path, "output", "set", "--paste-shortcut", "v")
    assert "# How the overlay looks.\n[overlay]" in path.read_text()


@pytest.mark.asyncio
async def test_settings_command_prints_every_setting_in_use(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text(COMMENTED)
    assert await run(path, "settings") == 0
    out = capsys.readouterr().out
    # The output is TOML: what is in use, with what was left alone marked.
    printed = tomllib.loads(out)
    assert printed["correction"]["model"] == "gpt-6.1-terra"
    assert printed["backends"] == {
        "voxtral-api": {
            "api_key_file": printed["backends"]["voxtral-api"]["api_key_file"],
            "region": "eu",
        }
    }
    assert 'paste_shortcut = "shift+insert" # default' in out
    assert 'engine = "codex"\n' in out


@pytest.mark.asyncio
async def test_instructions_command_lists_what_to_say_and_what_it_does(tmp_path, capsys):
    path = tmp_path / "config.toml"
    file = tmp_path / "instructions.toml"
    file.write_text(
        '[send]\nsay = ["send"]\nat = "end"\nafter = "<enter>"\n\n'
        '[party]\nbefore = "/p "\npaste_shortcut = "ctrl+v"\nprompt = "Translate into English."\n'
        "always = true\n"
    )
    assert await run(path, "instructions", "list") == 0
    lines = [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]
    assert 'send "send" at the end after: "<enter>"' in lines
    assert (
        'party always before: "/p ", pastes with ctrl+v, prompt: Translate into English.' in lines
    )
    assert any("Shipped but not in your file: " in line and "translate" in line for line in lines)
    assert await run(path, "instructions", "restore", "translate") == 0
    assert "translate" in load(path).instructions
    # An instruction edited into something invalid is what restoring is for.
    file.write_text(file.read_text().replace('say = ["send"]', 'say = "send"'))
    with pytest.raises(ValueError, match=r"\[send\]"):
        await run(path, "instructions", "list")
    assert await run(path, "instructions", "restore", "send") == 0
    assert load(path).instructions["send"]["after"] == "<enter>"
