# Contributing

Bug reports, GPU reports, and pull requests are welcome. Open an issue first
for larger changes.

## Automated checks

The checks run through Nix with flakes and need no GPU, microphone, Keymasq
session, correction engine, or API key:

```sh
nix develop
nix flake check                                   # Ruff, pytest, and Rust overlay checks
nix build . .#api .#qwen-cuda                     # Nix packages
scripts/check-arch.sh                             # source build and pytest in an Arch container
packaging/appimage/build-in-container.sh          # AppImage build and verification
```

Run Python and Rust tools through `nix develop -c`. For AUR changes, build both
packages in an Arch container as documented in
[packaging/aur/README.md](packaging/aur/README.md).
For DEB and RPM builds, clean-container checks and release integration,
see [packaging/linux/README.md](packaging/linux/README.md).

## Host and desktop checks

**Local sample replay** exercises the same pipeline as the daemon without a
microphone:

```sh
nix build .#sample --out-link result-sample
nix run . -- demo --sample ./result-sample
```

**Generated speech samples** use local Qwen3-TTS (`--lang de` switches
language, and `~/.local/share/voxmasq/tts-speaker[-LANG].wav` clones your voice
when present):

```sh
nix run .#tts -- "Open docs/architecture.md and run pytest." -o /tmp/sample.wav
```

**Settings app in isolation** (never touch your real settings, service, or
Keymasq profiles):

```sh
scratch=$(mktemp -d)
export XDG_CONFIG_HOME=$scratch/config XDG_DATA_HOME=$scratch/data
export XDG_STATE_HOME=$scratch/state XDG_RUNTIME_DIR=$scratch/run
export WAYLAND_DISPLAY=/run/user/$UID/wayland-1 PIPEWIRE_RUNTIME_DIR=/run/user/$UID
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME/voxmasq" && chmod 700 "$XDG_RUNTIME_DIR"
printf '[keymasq]\nsession_socket = "/run/user/%s/keymasq/session.sock"\n' "$UID" \
  > "$XDG_CONFIG_HOME/voxmasq/config.toml"
nix run . -- daemon &
dbus-run-session -- nix run . -- gui --setup
```

Test the AppImage on a desktop the same way: temporary `HOME` and XDG folders,
`VOXMASQ_APPIMAGE_BIN_DIR` inside that home, and a no-op `systemctl` wrapper
first on `PATH`.

**NVIDIA** needs a card this project has no machine for:
[lab/nvidia](lab/nvidia/README.md) installs a NixOS test VM on a card rented
from Vast.ai and runs both packages, the overlay, and `voxmasq doctor` on it.
Build everything before renting, and destroy the instance afterwards.

**Documentation screenshots** render on a hidden Hyprland workspace via
`hyprmasq` with a deterministic fixture store (never touching your real config
or service):

```sh
nix develop -c python3 scripts/docshots.py
```

## Guidelines

- Match surrounding code patterns and keep daemon operations async-friendly.
- Update docs and `examples/config.toml` when user-visible behavior changes,
  and add an entry to `CHANGELOG.md`.
- New speech backends implement the interface in
  [architecture](docs/architecture.md#backend-interface) and get a section in
  [backends](docs/backends.md) with access, pricing, and privacy notes.
- Never commit API keys, audio, or transcripts of private speech.

[AGENTS.md](AGENTS.md) summarizes the codebase layout and work rules.

## Security

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
