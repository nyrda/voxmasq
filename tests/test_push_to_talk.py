"""Push-to-talk through Keymasq: the profile Voxmasq writes, and pressing the input
through the Keymasq session's capture."""

import asyncio
import json
import tomllib

import pytest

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
