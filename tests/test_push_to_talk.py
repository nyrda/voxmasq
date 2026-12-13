"""Push-to-talk through Keymasq: the profile Voxmasq writes, and pressing the input
through the Keymasq session's capture."""

import asyncio
import json
import shlex
import tomllib

import pytest
import tomlkit

from voxmasq import cli, keymasq

# A hardware file as Keymasq writes it for a mouse with a keyboard interface.
MOUSE = """\
[hardware]
name = "Razer Naga V2 HyperSpeed"
vendor_id = "1532"
product_id = "00b4"

[[hardware.evdev.devices]]
path = "/dev/input/by-id/usb-Razer-event-mouse"
type = "mouse"
id = "mouse"

[[hardware.evdev.devices]]
path = "/dev/input/by-id/usb-Razer-if02-event-kbd"
type = "other"
id = "if02"

[hardware.layout]
type = "mouse"

[[hardware.layout.buttons]]
id = "btn_side"
label = "Back"
evdev = "btn_side"
source = "mouse"

[[hardware.layout.buttons]]
id = "extra_1"
label = "Thumb 1"
evdev = "key_f5"
source = "if02"

[[hardware.layout.buttons]]
id = "extra_1_kbd"
label = "Thumb 1 (other interface)"
evdev = "key_f5"
source = "mouse"

[[hardware.layout.buttons]]
id = "wheel_up"
label = "Scroll Up"
evdev = "rel_wheel"
evdev_value = 1
type = "wheel"
"""

PAD = """\
[hardware]
name = "8BitDo Ultimate 2"
vendor_id = "2dc8"
product_id = "6012"

[[hardware.layout.buttons]]
id = "a"
label = "A"
evdev = "btn_south"
"""


@pytest.fixture
def keymasq_config(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("VOXMASQ_EXECUTABLE", "/usr/bin/voxmasq")
    folder = tmp_path / "config/keymasq"
    (folder / "hardware").mkdir(parents=True)
    (folder / "hardware/1532_00b4.toml").write_text(MOUSE)
    (folder / "hardware/2dc8_6012.toml").write_text(PAD)
    (folder / "profiles").mkdir()
    (folder / "profiles/Desktop.toml").write_text(
        '[profile]\nname = "Desktop"\nenabled = true\nis_permanent = true\n'
        'created_at = "2026-01-01T00:00:00"\n'
    )
    return folder


def test_the_profile_binds_the_pressed_button_to_the_superkey(keymasq_config):
    target = keymasq.resolve({"hardware_id": "1532:00b4", "source": "if02", "evdev": "key_f5"})
    path = keymasq.set_push_to_talk(target)
    assert path == keymasq_config / "profiles/Voxmasq.toml"
    profile = tomllib.loads(path.read_text())
    # The fields Keymasq's profile codec reads: a permanent profile below the
    # user's own, binding the hardware file's button id, not the evdev name.
    meta = profile["profile"]
    assert meta["name"] == "Voxmasq" and meta["enabled"] and meta["is_permanent"]
    assert meta["priority"] < 0 and "window_rules" not in meta
    assert isinstance(meta["created_at"], str)
    assert profile["devices"] == {
        "1532:00b4": {
            "always_grab_all": False,
            "mapping": {"extra_1": {"action": "superkey", "superkey_name": "Voxmasq"}},
        }
    }
    superkey = tomllib.loads((keymasq_config / "superkeys/voxmasq.toml").read_text())
    assert superkey["name"] == "Voxmasq" and superkey["mode"] == "overload"
    (shown,) = keymasq.bindings()
    assert shown.ours and shown.enabled and shown.permanent
    assert shown.input.title == "Thumb 1 on Razer Naga V2 HyperSpeed"


def test_another_press_replaces_only_a_profile_voxmasq_wrote(keymasq_config):
    path = keymasq.set_push_to_talk(
        keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"})
    )
    created = tomllib.loads(path.read_text())["profile"]["created_at"]
    # Keymasq's GUI saves the same profile in its own layout: still Voxmasq's.
    text = path.read_text().replace(" = ", "=")
    path.write_text(text)
    keymasq.set_push_to_talk(keymasq.resolve({"hardware_id": "2dc8:6012", "evdev": "btn_a"}))
    profile = tomllib.loads(path.read_text())
    assert profile["profile"]["created_at"] == created
    assert list(profile["devices"]) == ["2dc8:6012"]
    assert list(profile["devices"]["2dc8:6012"]["mapping"]) == ["a"]

    # Changed in Keymasq, such as its priority, so the file is never replaced.
    changed = path.read_text().replace("priority = -1", "priority = 10")
    assert changed != path.read_text()
    path.write_text(changed)
    with pytest.raises(keymasq.ProfileChanged):
        keymasq.set_push_to_talk(keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"}))
    assert path.read_text() == changed
    assert not keymasq.bindings()[0].ours


def test_a_renamed_superkey_is_bound_by_its_new_name(keymasq_config):
    superkeys = keymasq_config / "superkeys"
    superkeys.mkdir()
    (superkeys / "voxmasq.toml").write_text(
        'name = "Dictate"\nmode = "overload"\n[actions]\n'
        'overload_down = [{action = "exec", cmd = "voxmasq start"}]\n'
    )
    path = keymasq.set_push_to_talk(
        keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"})
    )
    mapping = tomllib.loads(path.read_text())["devices"]["1532:00b4"]["mapping"]["btn_side"]
    # Keymasq binds superkeys by the name inside their file.
    assert mapping["superkey_name"] == "Dictate"
    assert [b.profile for b in keymasq.bindings()] == ["Voxmasq"]


def superkey_commands(path):
    actions = tomllib.loads(path.read_text())["actions"]
    return [shlex.split(actions[key][0]["cmd"]) for key in ("overload_down", "overload_up")]


def test_an_instruction_key_dictates_with_it_from_the_same_profile(keymasq_config):
    back = keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"})
    thumb = keymasq.resolve({"hardware_id": "1532:00b4", "source": "if02", "evdev": "key_f5"})
    profile = keymasq.set_push_to_talk(back)
    path = keymasq.set_instruction_key("translate", {"language": "Brazilian Portuguese"}, thumb)
    assert path == keymasq_config / "superkeys/voxmasq_translate.toml"
    assert tomllib.loads(path.read_text())["name"] == "Voxmasq translate"
    assert superkey_commands(path) == [
        ["/usr/bin/voxmasq", "start", "--with", "translate:language=Brazilian Portuguese"],
        ["/usr/bin/voxmasq", "stop", "--wait"],
    ]
    mapping = tomllib.loads(profile.read_text())["devices"]["1532:00b4"]["mapping"]
    assert {button: action["superkey_name"] for button, action in mapping.items()} == {
        "btn_side": "Voxmasq",
        "extra_1": "Voxmasq translate",
    }
    ((key,),) = keymasq.instruction_keys().values()
    assert key.ours and key.slots == {"language": "Brazilian Portuguese"}
    assert [b.input.title for b in key.bindings] == ["Thumb 1 on Razer Naga V2 HyperSpeed"]
    # The profile with both bindings is still Voxmasq's, so push-to-talk can move.
    assert keymasq.bindings()[0].ours
    # Push-to-talk on the instruction's button takes it over: one input, one action.
    keymasq.set_push_to_talk(thumb)
    assert keymasq.instruction_keys()["translate"][0].bindings == ()
    assert [b.input.button for b in keymasq.bindings()] == ["extra_1"]


def test_an_instruction_key_follows_a_rename_and_goes_with_its_binding(keymasq_config):
    thumb = keymasq.resolve({"hardware_id": "1532:00b4", "source": "if02", "evdev": "key_f5"})
    keymasq.set_push_to_talk(keymasq.resolve({"hardware_id": "2dc8:6012", "evdev": "btn_a"}))
    keymasq.set_instruction_key("send", target=thumb)
    keymasq.rename_instruction_key("send", "post")
    assert not (keymasq_config / "superkeys/voxmasq_send.toml").exists()
    (key,) = keymasq.instruction_keys()["post"]
    assert key.ours and key.superkey == "Voxmasq post"
    assert [b.input.button for b in key.bindings] == ["extra_1"]
    assert keymasq.remove_instruction_key("post")
    assert keymasq.instruction_keys() == {}
    # Push-to-talk stays bound.
    assert [b.input.button for b in keymasq.bindings()] == ["a"]
    assert not keymasq.remove_instruction_key("post")


def test_instruction_keys_the_user_changed_or_uses_are_left_alone(keymasq_config):
    path = keymasq.set_instruction_key("send")
    changed = path.read_text().replace("stop --wait", "stop")
    path.write_text(changed)
    with pytest.raises(keymasq.SuperkeyChanged):
        keymasq.set_instruction_key("send")
    with pytest.raises(keymasq.SuperkeyChanged):
        keymasq.remove_instruction_key("send")
    assert path.read_text() == changed
    # Still listed, as the user's own.
    assert not keymasq.instruction_keys()["send"][0].ours

    path = keymasq.set_instruction_key("copy")
    # Bound in a profile of the user's: removing it would leave that button blocked.
    desktop = keymasq_config / "profiles/Desktop.toml"
    desktop.write_text(
        desktop.read_text()
        + '[devices."2dc8:6012".mapping.a]\naction = "superkey"\nsuperkey_name = "Voxmasq copy"\n'
    )
    with pytest.raises(keymasq.ProfileChanged, match="Desktop"):
        keymasq.remove_instruction_key("copy")
    assert path.exists()
    # A rename keeps the name the user binds and runs the new instruction.
    keymasq.rename_instruction_key("copy", "clip")
    assert tomllib.loads(path.read_text())["name"] == "Voxmasq copy"
    assert superkey_commands(path)[0][-1] == "clip"


def test_instruction_keys_follow_every_rename_and_any_launcher(keymasq_config, monkeypatch):
    # An AppImage is voxmasq by another name.
    monkeypatch.setenv("VOXMASQ_EXECUTABLE", "/opt/Voxmasq-x86_64.AppImage")
    path = keymasq.set_instruction_key("translate", {"language": "German"}, correction=True)
    assert superkey_commands(path)[0][:3] == [
        "/opt/Voxmasq-x86_64.AppImage",
        "start",
        "--correction",
    ]
    (key,) = keymasq.instruction_keys()["translate"]
    assert key.ours
    # Names that differ only in case share a file.
    assert keymasq.rename_instruction_key("translate", "Translate") == path
    assert superkey_commands(path)[0][-1] == "Translate:language=German"
    # A profile of the user's runs it through a combo: it keeps its name, and later
    # renames still find it.
    desktop = keymasq_config / "profiles/Desktop.toml"
    desktop.write_text(
        desktop.read_text()
        + '[devices."2dc8:6012".combos.chord]\naction = "superkey"\n'
        + 'superkey_name = "Voxmasq Translate"\n'
    )
    keymasq.rename_instruction_key("Translate", "dolmetsch")
    keymasq.rename_instruction_key("dolmetsch", "uebersetzen")
    (key,) = keymasq.instruction_keys()["uebersetzen"]
    assert key.ours and key.superkey == "Voxmasq Translate" and key.path == str(path)
    assert "--correction" in superkey_commands(path)[0]
    with pytest.raises(keymasq.ProfileChanged, match="Desktop"):
        keymasq.remove_instruction_key("uebersetzen")


def test_a_second_input_added_in_keymasq_makes_the_profile_the_users(keymasq_config):
    path = keymasq.set_push_to_talk(
        keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"})
    )
    text = path.read_text() + (
        '\n[devices."2dc8:6012"]\nalways_grab_all = false\n\n'
        '[devices."2dc8:6012".mapping.a]\naction = "superkey"\nsuperkey_name = "Voxmasq"\n'
    )
    path.write_text(text)
    with pytest.raises(keymasq.ProfileChanged):
        keymasq.set_push_to_talk(keymasq.resolve({"hardware_id": "2dc8:6012", "evdev": "btn_a"}))
    assert path.read_text() == text


def test_an_instruction_whose_key_the_user_binds_is_not_removed(keymasq_config):
    from voxmasq import configure

    instructions = keymasq_config.parent / "voxmasq/instructions.toml"
    configure.save_instruction(
        instructions, "post", {"say": ["post it"], "at": "end", "after": "x"}
    )
    keymasq.set_instruction_key("post")
    desktop = keymasq_config / "profiles/Desktop.toml"
    desktop.write_text(
        desktop.read_text()
        + '[devices."2dc8:6012".mapping.a]\naction = "superkey"\nsuperkey_name = "Voxmasq post"\n'
    )
    before = instructions.read_text()
    with pytest.raises(keymasq.ProfileChanged, match="Desktop"):
        configure.remove_instruction(instructions, "post")
    assert instructions.read_text() == before


@pytest.mark.asyncio
async def test_instruction_key_command_checks_the_values_before_writing(keymasq_config):
    config = keymasq_config.parent / "voxmasq/config.toml"

    async def run(*arguments):
        return await cli.dispatch(cli.parser().parse_args(["--config", str(config), *arguments]))

    for values, error in (
        ([], "needs a value"),
        (["--value", "lang=German"], "has no slot"),
    ):
        with pytest.raises(ValueError, match=error):
            await run("instructions", "key", "translate", *values)
    await run("instructions", "set", "scratch", "--say", "scratch that", "--discard")
    with pytest.raises(ValueError, match="only said"):
        await run("instructions", "key", "scratch")
    assert not (keymasq_config / "superkeys").exists()
    assert await run("instructions", "key", "translate", "--value", "language=German") == 0
    assert keymasq.instruction_keys()["translate"][0].slots == {"language": "German"}


@pytest.mark.asyncio
async def test_own_keys_that_paste_or_only_copy_turn_correction_on(keymasq_config):
    # Typed live, a dictation can neither paste nor only copy.
    config = keymasq_config.parent / "voxmasq/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[correction]\nenabled = false\n")
    for name in ("copy", "paste", "send"):
        await cli.dispatch(cli.parser().parse_args(["instructions", "key", name]))
    superkeys = keymasq_config / "superkeys"
    for name, needed in (("copy", True), ("paste", True), ("send", False)):
        (path,) = [p for p in superkeys.iterdir() if name in p.read_text()]
        assert ("--correction" in path.read_text()) is needed, name


@pytest.mark.asyncio
async def test_own_keys_are_not_written_from_another_configuration(keymasq_config, tmp_path):
    # Own keys run `voxmasq start` with the default configuration.
    other = tmp_path / "elsewhere/config.toml"
    with pytest.raises(ValueError, match="default configuration"):
        await cli.dispatch(
            cli.parser().parse_args(["--config", str(other), "instructions", "key", "send"])
        )
    assert not (keymasq_config / "superkeys").exists()


@pytest.mark.parametrize(
    ("event", "error"),
    [
        ({"hardware_id": "046d:c08b", "evdev": "btn_side"}, "not set up in Keymasq"),
        ({"hardware_id": "1532:00b4", "evdev": "btn_extra"}, "not a button of Razer"),
        ({"hardware_id": "1532:00b4", "evdev": "rel_wheel"}, "not a button of Razer"),
    ],
)
def test_inputs_no_profile_can_bind_are_refused(keymasq_config, event, error):
    with pytest.raises(keymasq.NotConfigured, match=error):
        keymasq.resolve(event)


class Session:
    """A Keymasq session socket that answers capture_combo from a script."""

    def __init__(self, path, replies):
        self.path, self.replies, self.requests = path, list(replies), []

    async def __aenter__(self):
        self.server = await asyncio.start_unix_server(self.handle, str(self.path))
        return self

    async def __aexit__(self, *_):
        self.server.close()
        await self.server.wait_closed()

    async def handle(self, reader, writer):
        request = json.loads(await reader.readline())
        self.requests.append(request)
        delay, reply = self.replies.pop(0)
        # Broadcasts share the connection and come before the answer.
        writer.write(b'{"event": "keymasqd_status", "connected": true}\n')
        await asyncio.sleep(delay)
        writer.write((json.dumps(reply) + "\n").encode())
        await writer.drain()
        writer.close()


@pytest.mark.asyncio
async def test_capture_asks_again_until_an_input_is_pressed(keymasq_config, tmp_path, monkeypatch):
    monkeypatch.setattr(keymasq, "CAPTURE_SECONDS", 0.6)
    pressed = {"evdev": "btn_side", "hardware_id": "1532:00b4", "source": "mouse"}
    replies = [
        # A capture that ran out reports only an error message.
        (0.6, {"status": "error", "message": "Combo capture failed"}),
        (0, {"status": "ok", "events": [pressed], "warnings": []}),
    ]
    async with Session(tmp_path / "session.sock", replies) as session:
        target = await keymasq.capture(tmp_path / "session.sock")
    assert (target.hardware_id, target.button, target.label) == ("1532:00b4", "btn_side", "Back")
    assert [r["command"] for r in session.requests] == ["capture_combo", "capture_combo"]
    # Keymasq needs one of the user's profiles to listen with, and changes none.
    assert session.requests[0]["profile_name"] == "Desktop"
    assert session.requests[0]["timeout_s"] <= 9


@pytest.mark.asyncio
async def test_capture_uses_session_default_before_a_profile_file_is_visible(
    keymasq_config, tmp_path
):
    (keymasq_config / "profiles/Desktop.toml").unlink()
    pressed = {"evdev": "btn_side", "hardware_id": "1532:00b4", "source": "mouse"}
    replies = [(0, {"status": "ok", "events": [pressed]})]
    async with Session(tmp_path / "session.sock", replies) as session:
        target = await keymasq.capture(tmp_path / "session.sock")
    assert session.requests[0]["profile_name"] == "Default"
    assert keymasq.set_push_to_talk(target) == keymasq_config / "profiles/Voxmasq.toml"


@pytest.mark.asyncio
async def test_capture_reports_refusals_and_combinations(keymasq_config, tmp_path):
    chord = [
        {"evdev": "key_leftctrl", "hardware_id": "1532:00b4", "source": "if02"},
        {"evdev": "key_f5", "hardware_id": "1532:00b4", "source": "if02"},
    ]
    replies = [
        (0, {"status": "error", "message": "Unknown profile 'Desktop'"}),
        (0, {"status": "ok", "events": chord}),
    ]
    async with Session(tmp_path / "session.sock", replies):
        with pytest.raises(keymasq.Error, match="Unknown profile"):
            await keymasq.capture(tmp_path / "session.sock")
        with pytest.raises(keymasq.NotConfigured, match="combination"):
            await keymasq.capture(tmp_path / "session.sock")
    with pytest.raises(keymasq.Unavailable):
        await keymasq.capture(tmp_path / "session.sock")


@pytest.mark.asyncio
async def test_push_to_talk_set_binds_the_pressed_input(keymasq_config, tmp_path, monkeypatch):
    socket = tmp_path / "session.sock"
    config = tmp_path / "config/voxmasq/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f'[keymasq]\nsession_socket = "{socket}"\n')
    pressed = {"evdev": "btn_a", "hardware_id": "2dc8:6012", "source": "joystick"}
    async with Session(socket, [(0, {"status": "ok", "events": [pressed]})]):
        args = cli.parser().parse_args(["--config", str(config), "push-to-talk", "set"])
        assert await cli.dispatch(args) == 0
    profile = tomllib.loads((keymasq_config / "profiles/Voxmasq.toml").read_text())
    assert profile["devices"]["2dc8:6012"]["mapping"] == {
        "a": {"action": "superkey", "superkey_name": "Voxmasq"}
    }


def test_moving_installations_points_only_voxmasqs_own_superkeys_at_the_new_one(
    keymasq_config, monkeypatch
):
    # Set up from a loose AppImage, then installed: every key moves to the wrapper.
    monkeypatch.setenv("VOXMASQ_EXECUTABLE", "/home/user/Downloads/Voxmasq-0.4.0-x86_64.AppImage")
    back = keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"})
    profile = keymasq.set_push_to_talk(back)
    translate = keymasq.set_instruction_key("translate", {"language": "German"}, correction=True)
    changed = keymasq.set_instruction_key("send")
    changed.write_text(changed.read_text().replace("stop --wait", "stop"))
    # Runs the user's own program: theirs, though it looks like Voxmasq's.
    own = keymasq_config / "superkeys/voxmasq_mine.toml"
    own.write_text(
        tomlkit.dumps(keymasq.instruction_superkey("mine", program="/home/user/bin/dictate"))
    )
    before = {path: path.read_text() for path in (profile, changed, own)}

    monkeypatch.setenv("VOXMASQ_EXECUTABLE", "/home/user/.local/bin/voxmasq")
    states = dict(keymasq.refresh_superkeys())
    push_to_talk = keymasq.superkey_path()
    assert states == {push_to_talk: "updated", translate: "updated", changed: "kept"}
    assert superkey_commands(push_to_talk) == [
        ["/home/user/.local/bin/voxmasq", "start"],
        ["/home/user/.local/bin/voxmasq", "stop", "--wait"],
    ]
    assert superkey_commands(translate)[0] == [
        "/home/user/.local/bin/voxmasq",
        "start",
        "--correction",
        "--with",
        "translate:language=German",
    ]
    # Names stay, so the profile still binds them, and it is not rewritten.
    assert {path: path.read_text() for path in before} == before
    assert keymasq.superkey_state() == "current"
    assert set(dict(keymasq.refresh_superkeys()).values()) == {"current", "kept"}


def test_removing_everything_keeps_what_the_user_changed_or_uses(keymasq_config):
    back = keymasq.resolve({"hardware_id": "1532:00b4", "evdev": "btn_side"})
    profile = keymasq.set_push_to_talk(back)
    translate = keymasq.set_instruction_key("translate", {"language": "German"})
    send = keymasq.set_instruction_key("send")
    # A profile of the user's runs the send key, which goes only with it.
    desktop = keymasq_config / "profiles/Desktop.toml"
    desktop.write_text(
        desktop.read_text()
        + '[devices."2dc8:6012".mapping.a]\naction = "superkey"\nsuperkey_name = "Voxmasq send"\n'
    )
    removed, kept = keymasq.remove_all()
    assert set(removed) == {profile, keymasq.superkey_path(), translate}
    assert kept == [send]
    assert send.exists() and desktop.exists()
    # A profile changed in Keymasq stays, with every superkey it binds.
    keymasq.set_push_to_talk(back)
    profile.write_text(profile.read_text().replace("priority = -1", "priority = 5"))
    removed, kept = keymasq.remove_all()
    assert removed == [] and set(kept) == {profile, keymasq.superkey_path(), send}
