#!/usr/bin/env python3
"""Programmatically capture dark documentation screenshots of `voxmasq gui`
on a hidden Hyprland workspace using hyprmasq.

Usage:
    nix develop -c python3 scripts/docshots.py
    nix develop -c python3 scripts/docshots.py --only home,transcription
    nix develop -c python3 scripts/docshots.py --mode light

Requires hyprmasq-launch, hyprctl (with the hyprmasq plugin), and jq.
Uses an isolated temporary config and fixture Store; never touches your real
~/.config/voxmasq, Keymasq profiles, PipeWire, or running voxmasq.service.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
IMAGES_DIR = REPO_ROOT / "docs" / "images"

FORWARDED_ENV = (
    "GI_TYPELIB_PATH",
    "XDG_DATA_DIRS",
    "GDK_PIXBUF_MODULE_FILE",
    "GSETTINGS_SCHEMA_DIR",
    "LD_LIBRARY_PATH",
    "PATH",
)

SHOTS = (
    {"name": "settings-home", "page": "home"},
    {"name": "settings-transcription", "page": "transcription"},
    {"name": "settings-correction", "page": "correction"},
    {"name": "settings-instructions", "page": "instructions"},
    {
        "name": "settings-instruction-editor",
        "page": "instructions",
        "dialog": "instruction",
        "instruction": "chat",
    },
    {"name": "settings-vocabulary", "page": "vocabulary"},
    {"name": "settings-output", "page": "output"},
)

WINDOW_WIDTH = 880
WINDOW_HEIGHT = 720


def _run(cmd: list[str], *, check: bool = True) -> str:
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"Command {cmd!r} failed ({result.returncode}): {detail}")
    return result.stdout.strip()


def _send_command(sock_path: Path, payload: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(15.0)
        conn.connect(str(sock_path))
        conn.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
    if not data:
        raise RuntimeError(f"docshots server closed connection on {payload}")
    reply = json.loads(data.decode("utf-8"))
    if not reply.get("ok"):
        raise RuntimeError(f"docshots server error: {reply.get('error')}")
    return reply


def _wait_for_socket(sock_path: Path, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if sock_path.exists():
            return
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for docshots control socket {sock_path}")


def _commits(addr: str) -> int:
    raw = _run(["hyprctl", "-j", "hyprmasq", "state", addr])
    data = json.loads(raw)
    return int(data.get("commits", 0))


def _find_dialog_window(workspace: str, main_addr: str, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        clients = json.loads(_run(["hyprctl", "-j", "clients"]))
        for client in clients:
            if (
                client.get("workspace", {}).get("name") == workspace
                and client.get("address") != main_addr
            ):
                return str(client["address"])
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for dialog window on workspace {workspace!r}")


def _capture_all(shots: list[dict], output_dir: Path, mode: str, workspace: str) -> None:
    import shlex

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="voxmasq-docshots-", dir="/tmp") as tmp:
        tmp_path = Path(tmp)
        sock_path = tmp_path / "control.sock"
        log_path = tmp_path / "serve.log"
        wrapper = tmp_path / "launch.sh"

        pythonpath = str(REPO_ROOT)
        if existing := os.environ.get("PYTHONPATH"):
            pythonpath = f"{pythonpath}:{existing}"

        lines = [
            "#!/usr/bin/env bash",
            "unset GTK_THEME GTK_APPLICATION_PREFER_DARK_THEME",
            f"export PYTHONPATH={shlex.quote(pythonpath)}",
        ]
        for key in FORWARDED_ENV:
            if value := os.environ.get(key):
                lines.append(f"export {key}={shlex.quote(value)}")
        serve_cmd = " ".join(
            shlex.quote(part)
            for part in (
                sys.executable,
                str(Path(__file__).resolve()),
                "--serve",
                str(sock_path),
                "--mode",
                mode,
            )
        )
        lines.append(f"exec {serve_cmd} >{shlex.quote(str(log_path))} 2>&1")
        wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
        wrapper.chmod(0o755)

        launch_cmd = [
            "hyprmasq-launch",
            "--workspace",
            workspace,
            "--timeout",
            "15",
            "--",
            str(wrapper),
        ]
        try:
            addr = _run(launch_cmd)
        except RuntimeError as error:
            log = log_path.read_text(encoding="utf-8").strip() if log_path.exists() else ""
            if log:
                raise RuntimeError(f"{error}\n--- serve.log ---\n{log}") from None
            raise
        if not addr.startswith("0x"):
            raise RuntimeError(f"Unexpected hyprmasq-launch output: {addr!r}")
        print(f"Launched fixture window {addr} on hidden workspace {workspace!r}")

        try:
            _wait_for_socket(sock_path)
            # Open an EIS socket + lease so Hyprland ticks Wayland frame callbacks on the hidden workspace.
            _run(["hyprctl", "hyprmasq", "eis", "open", addr])
            _run(["hyprctl", "hyprmasq", "lease", addr, "30000", "docshots"])
            _run(["hyprctl", "hyprmasq", "wait", addr, "200", "4000"])

            for shot in shots:
                before = _commits(addr)
                _send_command(sock_path, shot)
                if shot.get("dialog"):
                    target_addr = _find_dialog_window(workspace, addr)
                    _run(["hyprctl", "hyprmasq", "eis", "open", target_addr])
                    _run(["hyprctl", "hyprmasq", "lease", target_addr, "10000", "docshots"])
                    try:
                        _run(["hyprctl", "hyprmasq", "wait", target_addr, "250", "4000"])
                        out_path = (output_dir / f"{shot['name']}.png").resolve()
                        _run(["hyprctl", "hyprmasq", "screenshot", target_addr, str(out_path)])
                    finally:
                        subprocess.run(
                            ["hyprctl", "hyprmasq", "lease", target_addr, "release", "docshots"],
                            check=False,
                            capture_output=True,
                        )
                        subprocess.run(
                            ["hyprctl", "hyprmasq", "eis", "close", target_addr],
                            check=False,
                            capture_output=True,
                        )
                else:
                    # Wait for at least one new Wayland commit after the page switch, then quiet settle.
                    _run(
                        [
                            "hyprctl",
                            "hyprmasq",
                            "wait",
                            addr,
                            "since",
                            str(before),
                            "expect",
                            "2000",
                            "quiet",
                            "200",
                            "deadline",
                            "5000",
                        ]
                    )
                    out_path = (output_dir / f"{shot['name']}.png").resolve()
                    _run(["hyprctl", "hyprmasq", "screenshot", addr, str(out_path)])
                print(f"  captured {out_path.relative_to(REPO_ROOT)}")
        finally:
            subprocess.run(
                ["hyprctl", "hyprmasq", "lease", addr, "release", "docshots"],
                check=False,
                capture_output=True,
            )
            subprocess.run(
                ["hyprctl", "hyprmasq", "eis", "close", addr],
                check=False,
                capture_output=True,
            )
            try:
                _send_command(sock_path, {"quit": True})
            except OSError:
                pass
            time.sleep(0.15)


# ---------------------------------------------------------------------------
# In-process fixture GTK server (--serve)
# ---------------------------------------------------------------------------


def _seed_fixture_files(config_dir: Path) -> Path:
    config_path = config_dir / "config.toml"
    config_path.write_text(
        """backend = "qwen-local"
microphone = "auto"
output = "keymasq"

[backends.qwen-local]
model = "1.7b"
device = "gpu"

[correction]
enabled = true
engine = "pi"
speed = "fast"

[keymasq]
insert = "paste"
paste_shortcut = "shift+insert"
trailing_space = true

[overlay]
enabled = true
position = "bottom"

[notifications]
enabled = true
""",
        encoding="utf-8",
    )

    from voxmasq.config import DEFAULT_INSTRUCTIONS, load_files

    shipped = load_files(DEFAULT_INSTRUCTIONS)
    lines: list[str] = []
    for name, entry in shipped.items():
        lines.append(f"[{name}]")
        for key, value in entry.items():
            lines.append(f"{key} = {json.dumps(value)}")
        lines.append("")
    # Add a clean custom recipe so the list and editor show a real user rule.
    lines.extend(
        [
            "[chat]",
            'say = ["chat", "casual"]',
            'at = "start"',
            'prompt = "Write the text as a casual chat message. Start it with a lowercase letter, unless the first word is a name, leave out the period at the end. Keep question marks. Avoid dashes or commas in short sentences."',
            'after = "<enter>"',
            "",
        ]
    )
    (config_dir / "instructions.toml").write_text("\n".join(lines), encoding="utf-8")

    (config_dir / "vocabulary.toml").write_text(
        """default = "dev"

[replacements]
"pipe wire" = "PipeWire"
"nix flag" = "nix flake"
"pie test" = "pytest"
""",
        encoding="utf-8",
    )
    terms_folder = config_dir / "terms"
    terms_folder.mkdir(parents=True, exist_ok=True)
    (terms_folder / "dev.txt").write_text(
        "Voxmasq\nKeymasq\nPipeWire\nHyprland\nNixOS\npyproject.toml\nwl-copy\n",
        encoding="utf-8",
    )
    (terms_folder / "wow.txt").write_text(
        "WeakAuras\nMythic+\nRaider.IO\nOrgrimmar\n",
        encoding="utf-8",
    )
    return config_path


def _serve(sock_path: Path, mode: str) -> int:
    os.environ.pop("GTK_THEME", None)
    sys.path.insert(0, str(REPO_ROOT))

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk

    from voxmasq import engines, firstrun, keymasq, locations, models, vocabulary
    from voxmasq.config import load
    from voxmasq.gui import aio, strings
    from voxmasq.gui import transcription as transcription_mod
    from voxmasq.gui.app import DATA
    from voxmasq.gui.editor import InstructionEditor
    from voxmasq.gui.state import Store
    from voxmasq.gui.window import Window

    aio.install()

    # Stub external probes so the fixture window never touches PipeWire, pi, or worker binaries.
    fixture_mics = [
        {
            "name": "alsa_input.usb-Blue_Microphones_Yeti_Stereo-00.analog-stereo",
            "description": "Blue Yeti Stereo Microphone",
            "detail": "USB",
            "default": True,
        }
    ]

    async def _fake_microphones():
        return fixture_mics

    transcription_mod.microphones = _fake_microphones
    transcription_mod.qwen_worker = lambda: Path("/usr/lib/voxmasq/qwen-live-worker")
    locations.qwen_worker = lambda: Path("/usr/lib/voxmasq/qwen-live-worker")
    firstrun.qwen_worker = lambda: None

    async def _fake_levels(_mic):
        yield 0.42
        await asyncio.sleep(3600)

    transcription_mod.levels = _fake_levels

    fixture_listing = {
        "engine": "pi",
        "default": "openai-codex/gpt-6.1-terra",
        "models": [
            {
                "id": "openai-codex/gpt-6.1-terra",
                "name": "GPT-6.1 Terra",
                "provider": "openai-codex",
                "detail": "Fast · ChatGPT",
                "speeds": ["standard", "fast"],
            },
            {
                "id": "openai-codex/gpt-6.2-sol",
                "name": "GPT-6.2 Sol",
                "provider": "openai-codex",
                "detail": "Fast · ChatGPT",
                "speeds": ["standard", "fast"],
            },
        ],
    }

    async def _fake_offered(engine, command=None, current=None):
        return fixture_listing

    engines.offered = _fake_offered

    tmp_dir = tempfile.TemporaryDirectory(prefix="voxmasq-docshots-cfg-")
    config_dir = Path(tmp_dir.name)
    config_path = _seed_fixture_files(config_dir)

    config = load(config_path)
    store = Store(config_path)
    store.appimage = None
    store.config = config
    store.daemon = "running"
    store.service = firstrun.Service("running", None)
    store.keymasq = {"reachable": True, "connected": True, "version": "0.21.0"}
    store.keymasq_setup = firstrun.KeymasqSetup(installed=True, device=True)
    store.recognition = firstrun.Recognition("qwen-local", models.CHOICES[0], True, None)
    store.health = {"backend": {"name": "qwen-local", "status": "loaded"}}
    store.correction = {
        "enabled": True,
        "engine": "pi",
        "model": fixture_listing["default"],
        "found": True,
        "engines": {
            "pi": {"found": True},
            "claude": {"found": True},
            "codex": {"found": True},
        },
    }
    ptt_input = keymasq.Input(
        hardware_id="1532:00b4",
        button="btn_side",
        label="Back",
        device="Razer Naga V2 HyperSpeed",
    )
    own_input = keymasq.Input(
        hardware_id="1532:00b4",
        button="btn_extra",
        label="Forward",
        device="Razer Naga V2 HyperSpeed",
    )
    store.bindings = [
        keymasq.Binding(
            profile="Voxmasq",
            path=str(config_dir / "Voxmasq.toml"),
            input=ptt_input,
            enabled=True,
            permanent=True,
            ours=True,
        )
    ]
    store.instruction_keys = {
        "translate": [
            keymasq.Binding(
                profile="Voxmasq",
                path=str(config_dir / "Voxmasq.toml"),
                input=own_input,
                enabled=True,
                permanent=True,
                ours=True,
            )
        ]
    }
    store.models = {
        "1.7b": {"installed": True, "downloaded": 0},
        "0.6b": {"installed": False, "downloaded": 0},
    }
    store.keys = {
        "vercel-api": True,
        "openai-api": False,
        "gemini-api": False,
        "muse-api": False,
        "inworld-api": False,
        "voxtral-api": True,
    }
    store.vercel_names = {"microsoft/mai-transcribe-2-streaming": "MAI-Transcribe-2 Streaming"}
    store.vocabulary = vocabulary.Vocabulary(
        replacements={"pipe wire": "PipeWire", "nix flag": "nix flake", "pie test": "pytest"},
        lists={
            "dev": [
                "Voxmasq",
                "Keymasq",
                "PipeWire",
                "Hyprland",
                "NixOS",
                "pyproject.toml",
                "wl-copy",
            ],
            "wow": ["WeakAuras", "Mythic+", "Raider.IO", "Orgrimmar"],
        },
        default="dev",
        configured_default="dev",
    )
    store.capture_armed = True
    store.want_capture = lambda _wanted: None

    active_dialog: list[Adw.Dialog | None] = [None]

    class DocshotsApp(Adw.Application):
        def __init__(self):
            super().__init__(
                application_id="tools.keymasq.Voxmasq.Docshots",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            self.window = None
            self.server_task = None

        def do_startup(self):
            Adw.Application.do_startup(self)
            GLib.set_application_name(strings.APP_NAME)
            Gtk.Settings.get_default().set_property("gtk-enable-animations", False)
            scheme = Adw.ColorScheme.FORCE_LIGHT if mode == "light" else Adw.ColorScheme.FORCE_DARK
            Adw.StyleManager.get_default().set_color_scheme(scheme)
            display = Gdk.Display.get_default()
            Gtk.IconTheme.get_for_display(display).add_search_path(str(DATA / "icons"))
            css = Gtk.CssProvider()
            css.load_from_path(str(DATA / "style.css"))
            Gtk.StyleContext.add_provider_for_display(
                display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        def do_activate(self):
            if self.window is None:
                self.window = Window(self, store)
                self.window.stack.set_visible_child_name("main")
                self.window.pages.set_transition_duration(0)
                self.window.set_resizable(False)
                self.window.set_size_request(WINDOW_WIDTH, WINDOW_HEIGHT)
                self.window.set_default_size(WINDOW_WIDTH, WINDOW_HEIGHT)
                store.changed()
                self._decorate_pages()
                self.window.present()
                self.server_task = aio.spawn(self._serve_socket())

        def _decorate_pages(self):
            # Home: show a realistic completed dictation in "Try it".
            store._call(
                store._event_listeners,
                {
                    "event": "result",
                    "captured": True,
                    "status": "completed",
                    "text": "Good morning",
                    "delivery": {"mode": "paste", "after": "<enter>"},
                    "metrics": {},
                },
            )
            # Transcription: pre-seed microphone list and active level bar.
            tpage = self.window.pages.get_child_by_name("transcription")
            tpage.sources = fixture_mics
            tpage.update(store)
            tpage.microphone.level(0.42)

            # Correction: pre-seed model listing and a green checked status.
            cpage = self.window.pages.get_child_by_name("correction")
            cpage.listing = fixture_listing
            cpage.listing_key = ("pi", "pi", None)
            cpage.update(store)
            cpage._show_check(
                "ok",
                strings.CORRECTION_WORKS,
                strings.CORRECTION_WORKS_DETAIL.format(
                    model="GPT-6.1 Terra · openai-codex",
                    seconds=0.9,
                    text="Can you send me the train tickets?",
                ),
            )

        async def _apply(self, cmd: dict) -> None:
            if active_dialog[0] is not None:
                active_dialog[0].force_close()
                active_dialog[0] = None

            if page := cmd.get("page"):
                self.window.show_page(page)
                if page == "transcription":
                    tpage = self.window.pages.get_child_by_name("transcription")
                    tpage.microphone.level(0.42)

            if cmd.get("dialog") == "instruction":
                dlg = InstructionEditor(self.window, store, cmd.get("instruction"))
                dlg.set_content_height(680)
                dlg.present(self.window)
                # Clear initial text selection in Name so the dialog looks calm.
                dlg.name.select_region(0, 0)
                active_dialog[0] = dlg

            # Force a Wayland surface redraw commit even when returning to the same page.
            self.window.queue_draw()
            await asyncio.sleep(0.05)

        async def _serve_socket(self):
            async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
                try:
                    raw = await reader.readline()
                    if not raw:
                        return
                    cmd = json.loads(raw.decode("utf-8"))
                    if cmd.get("quit"):
                        writer.write(b'{"ok":true}\n')
                        await writer.drain()
                        GLib.idle_add(self.quit)
                        return
                    await self._apply(cmd)
                    writer.write(b'{"ok":true}\n')
                    await writer.drain()
                except Exception as error:
                    writer.write((json.dumps({"ok": False, "error": str(error)}) + "\n").encode())
                    await writer.drain()
                finally:
                    writer.close()

            server = await asyncio.start_unix_server(handle, path=str(sock_path))
            async with server:
                await server.serve_forever()

    try:
        return DocshotsApp().run([])
    finally:
        tmp_dir.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture Voxmasq GUI documentation screenshots.")
    parser.add_argument("--serve", type=Path, help=argparse.SUPPRESS)
    parser.add_argument(
        "--only",
        help="Comma-separated shot names (with or without 'settings-' prefix)",
    )
    parser.add_argument("--mode", choices=("dark", "light"), default="dark")
    parser.add_argument("--workspace", default="voxmasq-docshots")
    parser.add_argument("--output-dir", type=Path, default=IMAGES_DIR)
    args = parser.parse_args()

    if args.serve is not None:
        return _serve(args.serve, args.mode)

    selected = list(SHOTS)
    if args.only:
        wanted = {
            item if item.startswith("settings-") else f"settings-{item}"
            for item in (part.strip() for part in args.only.split(","))
            if item
        }
        selected = [s for s in SHOTS if s["name"] in wanted]
        if not selected:
            raise SystemExit(f"No matching shots for --only={args.only!r}")

    _capture_all(selected, args.output_dir, args.mode, args.workspace)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
