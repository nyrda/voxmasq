# Voxmasq AppImage

This is for maintainers building and publishing the AppImage. Installing,
updating, and removing it are in the main README and `docs/cli.md`.

The AppImage is one x86_64 AnyLinux AppImage, built the way Keymasq builds
its own, with the scripts copied here rather than shared. It bundles Python
with websockets and tomlkit, PyGObject, GTK 4, and libadwaita for the settings
app, the native overlay with Inter's font, the Qwen worker with its llama.cpp
libraries, fontconfig, and `pw-record`, `pw-dump`, `wl-copy`, and
`notify-send`, all running on the bundled glibc. It
installs per user and needs no root at any point. Model weights are never
bundled: Voxmasq downloads them itself. pi, Claude Code, and Codex are the
user's own, found on the host `PATH`.

## Build

The scripts run in Arch Linux. `build-in-container.sh` runs the whole build
and its verification in a fresh `archlinux:base-devel` container, pinned by
digest, with podman or docker, as the workflow does:

```sh
packaging/appimage/build-in-container.sh
```

Inside an Arch environment the steps are:

```sh
bash packaging/appimage/get-dependencies.sh
bash packaging/appimage/make-appimage.sh
bash packaging/appimage/verify-appimage.sh dist/appimage/Voxmasq-VERSION-x86_64.AppImage
```

The AppImage lands in `dist/appimage/`. `make-appimage.sh` builds the worker
and the overlay with `scripts/build-native.sh`, the same script
`scripts/check-arch.sh` builds them with, unless `VOXMASQ_APPIMAGE_NATIVE_DIR`
names a prefix built earlier. It keeps the CMake and Cargo trees in
`build/appimage-native/` for incremental rebuilds:

```sh
bash scripts/build-native.sh build/native
VOXMASQ_APPIMAGE_NATIVE_DIR=build/native bash packaging/appimage/make-appimage.sh
```

The worker uses the Vulkan backend with the baseline and AVX2 CPU backends
from the pin in `native/llama.cpp/source.json`, and no CUDA. The overlay is
built with `cargo build --release --frozen` after `cargo fetch --locked`. The
wheel comes from `python -m build`, with the settings app's desktop entry,
AppStream data, and icons.

### Pinned inputs

Every download is checked against a SHA-256 before use: llama.cpp through
CMake's pin, the overlay's crates through `native/overlay/Cargo.lock`, and
the AnyLinux helpers and Inter's font in `make-appimage.sh`:

- `ANYLINUX_REV`, with `QUICK_SHARUN_SHA256`, `ANYLINUX_SOURCE_SHA256`, and
  `GTK_CLASS_FIX_SHA256` for the files taken from that revision
- `SHARUN_VERSION` and `SHARUN_SHA256`
- `APPIMAGETOOL_VERSION` and `APPIMAGETOOL_SHA256`
- `URUNTIME_VERSION` and `URUNTIME_SHA256`
- `DWARFS_VERSION` and `DWARFS_SHA256`
- `INTER_VERSION` and `INTER_SHA256`, the release archive of Inter, which
  `THIRD_PARTY.md` names

Update a version and its checksum together, from the downloaded bytes of an
exact release or commit, never a moving `latest` or `main` URL:

```sh
curl -fsSL <exact-url> | sha256sum
```

Review quick-sharun's diff for new downloads whenever `ANYLINUX_REV` moves.
The build turns off its hooks, path mapping, and launch optimization, and
gives it the pinned helpers and `gtk-class-fix.c`, which it builds whenever
GTK uses glycin. quick-sharun downloads with wget when it is installed, which
cannot read the pinned local file, so the build refuses to run with wget
installed. The Arch container image is pinned by digest in
`build-in-container.sh` and the workflow, updated together. Its packages are
not pinned snapshots: `pacman -Syu` installs the current ones, checking their
signatures, and they supply the bundled libraries.

### What is bundled

- Python packages: only those in `assets/python-runtime-site-packages.txt`,
  besides Voxmasq. `verify-appimage.sh` rejects any other.
- Typelibs: the namespaces in `assets/typelibs.txt` and what they depend on,
  and the libraries those typelibs load. quick-sharun copies every typelib in
  the container, which would pull GTK 3 and GStreamer along.
- The worker: `lib/voxmasq` as `cmake --install` lays it out, with RUNPATH
  `$ORIGIN`, plus its own copy of the dynamic loader. The worker finds its
  ggml modules beside `/proc/self/exe`, which is the loader when it runs
  through one, so the loader has to be in that directory.
- The overlay: `lib/voxmasq/voxmasq-overlay`, beside the worker, with
  `InterVariable.ttf` and its OFL license, `LICENSE.Inter.txt`. It links only
  the C library, and finds the font beside `/proc/self/exe`, the private
  loader, as the worker finds its modules. The license files of the crates it
  links are in `share/licenses/voxmasq-overlay/crates/`, with
  `crates.txt` listing each crate's version and license.
- Fonts: the overlay draws with Inter and loads fontconfig, with dlopen, only
  for characters Inter lacks, such as Chinese or Japanese. It finds the
  bundled `libfontconfig.so.1`, which GTK uses too, on the private loader's
  library path, not the host's, which may be missing, as on NixOS, or built
  for another glibc. That fontconfig reads the host's `/etc/fonts/fonts.conf`
  and so finds the host's fonts. A host without one gets
  `assets/fonts.conf` through `FONTCONFIG_FILE`, which lists the usual system
  and user font folders. No fonts are bundled besides Inter.
- The settings app: its desktop entry, AppStream data, and icons, as the
  wheel installs them from `packaging/desktop/` and `voxmasq/gui/data/`.
  libadwaita must be 1.7 or newer, which the build and verification check.
- Programs: each bundled program runs through the bundled loader. The launcher
  runs Python, the worker, and the overlay itself. sharun runs the helpers in
  `bin/`.

### Graphics

No Vulkan ICDs, DRI drivers, EGL or GLX vendor libraries, or their manifests
are bundled, only the Vulkan loader and libglvnd that GTK and ggml link. The
host's drivers serve both. On NixOS, where driver manifests are in
`/run/opengl-driver/share`, the launcher adds that directory to the worker's
`XDG_DATA_DIRS`. `verify-appimage.sh` fails on any bundled driver.

### glibc

Every bundled ELF file runs on the bundled loader and libc, so the host's
glibc version does not matter. `check-glibc-compatibility.sh` checks during
the build and again in verification that the bundled libc defines every
`GLIBC_` symbol version the bundled files need, which catches a mixed build
environment. The AppImage starts on hosts as old as glibc 2.17 (CentOS 7).
The host needs a POSIX shell with GNU coreutils and findutils, `sha256sum` to
install, and `gpg` and `curl` or `wget` to update.

## The launcher

`runtime/voxmasq-appimage-runtime.sh` is installed four times in `bin/`:

- As `voxmasq`, it runs the CLI, opens the settings app without arguments,
  and implements the installer and updater.
- As `voxmasq-overlay`, it runs the overlay through the private loader.
- As `voxmasq-gui`, it runs the settings app, which `voxmasq gui` starts.
- As `qwen-live-worker`, it runs the worker through the private loader.

`runtime/AppRun` replaces quick-sharun's AppRun, which would prepend the
AppImage's `bin` to `PATH` and move `XDG_CACHE_HOME` for every program the
AppImage starts.

The launcher sets `PYTHONHOME`, `GI_TYPELIB_PATH`, `XDG_DATA_DIRS`, and similar
variables for its own Python and GTK, and never `LD_LIBRARY_PATH`. It sets
these for Voxmasq:

| Variable | Value |
| --- | --- |
| `VOXMASQ_APPDIR` | The runtime directory, resolved |
| `VOXMASQ_QWEN_WORKER` | `bin/qwen-live-worker` |
| `VOXMASQ_OVERLAY` | `bin/voxmasq-overlay` |
| `VOXMASQ_GUI` | `bin/voxmasq-gui` |
| `VOXMASQ_TOOLS_DIR` | `bin`, for `locations.tool()` to find `pw-record` and the other helpers |
| `VOXMASQ_EXECUTABLE` | The installed wrapper, or the AppImage file when it is not installed |
| `VOXMASQ_LAUNCHER` | The command for the launcher commands below |

Voxmasq starts every program, the host's and its own helpers alike, with
`voxmasq.process.host_environment()`: inside the AppImage, it drops every
entry that points into the runtime from every variable, and the AppImage
runtime's own `APPDIR`, `APPIMAGE`, `ARGV0`, and `OWD`. Host programs, such as
pi, Claude Code, Codex, and systemctl, then see the user's environment, and
the bundled helpers set up their own.

### Commands for the settings app

The settings app does not install or update anything itself. It runs
`$VOXMASQ_LAUNCHER` with one of these and reads the output, so the terminal and
the app share one implementation:

| Command | Purpose |
| --- | --- |
| *(no arguments)* | Opens the settings app, or without a display says what to run |
| `--appimage-status` | Prints the state as `key=value` lines |
| `--install [--no-service]` | Installs from the AppImage, or repairs from the installed runtime |
| `--uninstall [--purge]` | Removes the installation, and with `--purge` settings, credentials, and models |
| `--check-update [--allow-unsigned]` | Prints `installed_version`, `available_version`, `update_available`, and `release_url`, the release's page |
| `--self-update [--allow-unsigned] [--allow-downgrade]` | Installs the release the signed manifest names |

None needs root, and each refuses to run as root.

`--appimage-status` prints these keys, in this order:

| Key | Values |
| --- | --- |
| `integration_version` | `1`, the version of this interface and the install layout |
| `version` | The version of the AppImage or runtime that runs the command |
| `launch` | `appimage` from a loose AppImage, `installed` from the active runtime, `runtime` from another one |
| `appimage` | The AppImage's path when `launch=appimage` |
| `installed`, `installed_version` | `yes` or `no`, and the active runtime's version |
| `runtime` | The active runtime's directory |
| `wrapper`, `wrapper_state` | The wrapper's path, and `managed`, `missing`, or `foreign` for a file it did not write |
| `bin_dir_on_path` | Whether the wrapper's directory is on `PATH` |
| `command_on_path` | The `voxmasq` that `PATH` finds, which may be another installation |
| `desktop_entry` | Whether the menu entry is installed |
| `service_manager` | `systemd` when a user manager answers, `none` otherwise |
| `service` | The user unit: `managed`, `missing`, or `foreign` for one it did not write |
| `service_current` | Whether the unit runs the wrapper |
| `service_enabled`, `service_active` | systemd's words, such as `enabled` and `active`, or `unknown` |
| `superkey` | The push-to-talk superkey: `current`, `other` for one Voxmasq wrote for another `voxmasq`, `custom` for one the user changed, or `missing` |
| `integration_pending` | `yes` when the active runtime's wrapper, menu entry, superkeys, or service were not written, as after an update cut off past the switch, which `--self-update` finishes |
| `update_signing_key` | Whether this build carries a public key to check updates |
| `update_url` | The manifest it checks |
| `missing_install_tools`, `missing_update_tools` | Host tools that are missing, separated by spaces |
| `architecture` | `x86_64` |

Long commands print each step as a line starting with `==> `, warnings as
`warning: ` and errors as `error: ` on stderr. The app shows the latest step
and keeps the rest as details. The exit status is 0 on success, 1 on failure,
and 2 for an unknown option. `--check-update` exits 0 whether or not an update
is available. `--self-update` prints that the version is already installed and
exits 0 when there is nothing to do.

`--refresh-integration` is internal: the installer and updater run it from the
runtime they just activated, so the release being installed writes its own
wrapper, menu entry, superkeys, and service. `assets/integration-version` marks
the layout, and an update to a release with another refuses and says to
install that release by hand.

### Settings app

The desktop entry decides what runs without arguments: the build takes the
arguments of its `Exec=voxmasq ARGS` line, `gui`, and writes them into
`share/voxmasq/appimage/settings-command`. `voxmasq gui` starts
`bin/voxmasq-gui`.

The settings app finds the launcher through `VOXMASQ_LAUNCHER` and
`VOXMASQ_APPDIR`, when the runtime's `integration-version` is the one it
speaks (`voxmasq/appimage.py`). Every other installation has neither, and
shows no install or update. It runs the launcher on the GLib main loop
through asyncio, never waiting on it:

- A loose AppImage opens on an install page instead of the settings. Not yet
  installed, it offers Install, shows each `==> ` step, and keeps the output
  under Details. Installed already, it offers to open the installed Voxmasq,
  or to install this AppImage's version in its place. After an install, Open
  Voxmasq closes the window and starts the wrapper's `voxmasq gui`, which goes
  on with the first run.
- The installed AppImage runs `--check-update` once a day, also while the app
  stays open, and remembers when and what it found in
  `$XDG_STATE_HOME/voxmasq/appimage-update-check.json`, so a release found
  earlier shows again on the next start. It shows the result on Home, and an
  update cut off past the switch (`integration_pending`) as one to finish. Updates, in the menu and behind Update on Home, shows the release
  notes from the GitHub release and runs `--self-update`, then offers to
  restart into the new version. The window does not close while an install or
  update runs. A loose AppImage opens a window of its own even while the
  installed Voxmasq's settings are open.

## Installed layout

`--install` writes, for the user who runs it:

```text
~/.local/share/voxmasq/runtime/<sha256 of the AppImage>/   the extracted AppImage
~/.local/share/voxmasq/runtime/current -> <sha256>
~/.local/bin/voxmasq                                       the wrapper
~/.local/share/applications/tools.keymasq.Voxmasq.desktop
~/.local/share/icons/hicolor/scalable/apps/tools.keymasq.Voxmasq.svg
~/.local/share/icons/hicolor/symbolic/apps/tools.keymasq.Voxmasq-symbolic.svg
~/.config/systemd/user/voxmasq.service                     through `voxmasq service install`
~/.config/keymasq/superkeys/voxmasq*.toml                  pointed at the wrapper
```

`XDG_DATA_HOME` and `XDG_CONFIG_HOME` move them, and
`VOXMASQ_APPIMAGE_BIN_DIR`, an absolute path, moves the wrapper. The wrapper
keeps the bin and data folders it was installed with for the commands it
runs, so `--self-update` and `--uninstall` act on that installation. The wrapper sets `VOXMASQ_EXECUTABLE` to itself and runs `runtime/current/bin/voxmasq`, so the
unit, the menu entry, and the superkey name the wrapper and never a path in
the AppImage's mount. The launcher resolves `current` when it starts, so a
running process keeps its runtime across an update. Installs keep the active
runtime and the one before it.

The installer refuses to replace a `~/.local/bin/voxmasq` it did not write,
and leaves a unit or menu entry it did not write alone. It writes no
superkey: the settings app's first run or `voxmasq push-to-talk set` does.
It points the superkeys Voxmasq wrote for another installation, such as a
wheel or the loose AppImage, at the wrapper, the push-to-talk one and every
instruction's own key, with `voxmasq push-to-talk refresh`. Each keeps its file
and name, so Keymasq profiles still bind it. A superkey the user changed, or
pointed at another program, stays as it is. It prunes only directories named
after an AppImage's SHA-256. The launcher points Python's OpenSSL at the host's
CA bundle with `SSL_CERT_FILE` when it is unset, since distributions keep it in
different places. `--uninstall` stops and removes the unit when it runs the
wrapper, and stops with nothing removed when that fails. Then it removes the
wrapper, the menu entry, its icons, and the runtimes. It keeps `~/.config/voxmasq` with settings and credentials, the
models in `~/.local/share/voxmasq/models`, and the Keymasq superkeys and the
Voxmasq profile, which Keymasq may use. `--purge` removes those too, through
`voxmasq push-to-talk remove`: the Voxmasq profile while it holds only what
Voxmasq wrote, then each superkey Voxmasq wrote that no remaining profile
runs.

## Updates

The updater reads a manifest and its detached signature from the latest
GitHub release:

```text
https://github.com/nyrda/voxmasq/releases/latest/download/latest-x86_64.json
https://github.com/nyrda/voxmasq/releases/latest/download/latest-x86_64.json.sig
```

```json
{
  "version": "0.2.0",
  "architecture": "x86_64",
  "appimage_url": "https://github.com/nyrda/voxmasq/releases/download/v0.2.0/Voxmasq-0.2.0-x86_64.AppImage",
  "sha256": "..."
}
```

`--self-update` verifies the signature with the public key in the running
AppImage, `share/voxmasq/appimage/update-signing-key.asc`, refuses an older
version unless given `--allow-downgrade`, downloads the AppImage over HTTPS
into a private directory, and checks its SHA-256. Only then does it extract
it beside the runtimes, check every file against the runtime's file list,
move it into place, and switch `current` in one rename. The new runtime then
refreshes the wrapper, menu entry, superkeys, and service, restarting a
service that was enabled or running, and records that it did only when every
step succeeded. An update cut off between the switch and that refresh, or one
whose refresh failed, reports `integration_pending=yes` and finishes the
refresh when run again. An extraction cut off is cleared before the next.
Installs, updates, and uninstalls take a lock with `flock`, so two never run
at once.

`VOXMASQ_APPIMAGE_UPDATE_BASE_URL` points the updater at another channel and
allows `http` and `file` URLs, for testing. `--allow-unsigned` skips the
signature, still checking the architecture and SHA-256. It is for testing
only and works only with such a channel, never with the release one: a build
without a signing key cannot update otherwise. A download that stalls for a
minute fails rather than hold the lock.

## Releases

`.github/workflows/appimage.yml` builds and verifies the AppImage on pull
requests that touch its inputs, such as `native/`, `packaging/appimage/`,
`packaging/desktop/`, the settings app, the workflow, or `pyproject.toml`, and
on such pushes to main, without publishing. Both reuse a worker and overlay
cached on `native/` and the build scripts.

On a pushed `v*` tag, it checks that the tag matches the version in
`pyproject.toml`, builds the worker and overlay afresh, and refuses the placeholder signing
key. A separate release job in the `release` environment, which no pull
request reaches, writes `latest-x86_64.json`, signs it with
`VOXMASQ_RELEASE_SIGNING_KEY`, checks the signature against the public key
the build job took from the AppImage's AppDir, without running the AppImage
where the private key is, and attaches the AppImage, the manifest, its
signature, and `SHA256SUMS` to the tag's GitHub release. It also fills a
release created by hand or by the AUR workflow's release job, including one
that job created while this one was creating its own, but fails rather than
replace files a release already has. A rebuilt AppImage differs from the first build, so after an upload that
failed partway, delete the files it left on the release before rerunning. A
pre-release version also fails on a release made by hand that is not marked as
a pre-release. Tags with `a`, `b`, `rc`, or `dev` versions become pre-releases,
which `releases/latest` and so the updater skip.

### Update signing

The signing key is not chosen yet: a new key, or Keymasq's package signing
key. Until then `assets/update-signing-key.asc` is a placeholder marked
`TODO(signing)`, builds warn that they cannot check updates, and the release
job fails. To set it up:

1. Create a signing key without a passphrase for CI, or export the chosen
   one:

   ```sh
   gpg --quick-gen-key 'Voxmasq releases <nyrda@keymasq.tools>' ed25519 sign never
   gpg --armor --export-secret-keys FINGERPRINT > voxmasq-release-signing.key
   ```

2. Create the environment `release` under Settings, Environments, and limit
   its deployment branches and tags to the tag pattern `v*`. Add the private
   key as the environment secret `VOXMASQ_RELEASE_SIGNING_KEY`, for example
   `gh secret set VOXMASQ_RELEASE_SIGNING_KEY --env release < voxmasq-release-signing.key`,
   then delete the file. A repository secret would be readable from a
   workflow changed in a pull request from a branch of this repository.
3. Replace `assets/update-signing-key.asc` with the public key:
   `gpg --armor --export FINGERPRINT > packaging/appimage/assets/update-signing-key.asc`.

Changing the key later locks out installed AppImages, which only trust the key
they carry: release one version signed with the old key that carries the new
one first.

To test updates locally with a throwaway key, build with
`VOXMASQ_APPIMAGE_SIGNING_KEY=test-key.asc`, sign a manifest with
`gpg --armor --detach-sign --output latest-x86_64.json.sig latest-x86_64.json`,
serve both, and run
`VOXMASQ_APPIMAGE_UPDATE_BASE_URL=http://127.0.0.1:8000 voxmasq --self-update`.
