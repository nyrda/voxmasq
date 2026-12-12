#!/usr/bin/env bash
# Builds and checks Voxmasq without Nix in a plain Arch Linux container: the
# worker with CMake from the pinned llama.cpp and the overlay with Cargo from
# its lock file, offline after a fetch, both through scripts/build-native.sh as
# the AppImage builds them, and the wheel with `python -m build`, all
# installed into /usr as a distribution package would. Then it checks the CLI,
# the install layout, the overlay's Rust tests, libraries, and font lookup, the
# pytest suite against the installed package, and the worker's GPU check,
# which fails cleanly without a GPU.
#
#   scripts/check-arch.sh            # run every check in a new container
#   scripts/check-arch.sh --overlay  # then show the overlay on this Wayland desktop
#                                    # for 20 seconds; `hyprctl layers` lists it
#
# Needs podman and network access for the Arch packages, llama.cpp, and the
# overlay's crates.
set -euo pipefail

if [[ ${1:-} != --inside ]]; then
  root=$(cd "$(dirname "$0")/.." && pwd)
  # label=disable lets the container read the checkout and the Wayland socket
  # on SELinux hosts without relabeling them.
  args=(--rm --security-opt label=disable --volume "$root:/src:ro" --env "CHECK_OVERLAY=${1:-}")
  if [[ ${1:-} == --overlay ]]; then
    socket=${XDG_RUNTIME_DIR:?}/${WAYLAND_DISPLAY:?}
    args+=(--volume "$socket:/run/wayland-0" --env WAYLAND_DISPLAY=/run/wayland-0)
  fi
  exec podman run "${args[@]}" docker.io/library/archlinux:latest bash /src/scripts/check-arch.sh --inside
fi

step() { printf '\n== %s\n' "$*"; }

step "Install the build and runtime dependencies"
pacman -Syu --noconfirm --needed \
  base-devel cmake ninja shaderc spirv-headers vulkan-headers vulkan-icd-loader \
  python python-build python-installer python-setuptools python-wheel \
  python-websockets python-tomlkit python-gobject gtk4 libadwaita \
  desktop-file-utils appstream rust inter-font fontconfig \
  pipewire libnotify wl-clipboard python-pytest python-pytest-asyncio >/dev/null

build=/build
rm -rf "$build"
mkdir -p "$build"
# The source without build results or caches.
tar -C /src --exclude=./result\* --exclude=__pycache__ --exclude=.pytest_cache \
  --exclude=.ruff_cache --exclude=./build --exclude=./dist --exclude=./native/overlay/target \
  -cf - . | tar -C "$build" -xf -
cd "$build"

step "Build the worker and the overlay, as the AppImage does"
# The worker with CMake from the pinned llama.cpp, the overlay with Cargo from
# its lock file, offline after a fetch.
bash scripts/build-native.sh /usr /tmp/native-build

step "Test the overlay with Cargo"
(
  cd native/overlay
  # Nothing is beside the test binary, so Inter comes from inter-font through
  # fontconfig.
  CARGO_TARGET_DIR=/tmp/native-build/overlay CARGO_NET_OFFLINE=true cargo test --release --frozen
)

step "Build and install the wheel"
python -m build --wheel --no-isolation --outdir dist .
python -m zipfile -l dist/voxmasq-*.whl | grep -E 'defaults/send.toml|pi_fast.ts|entry_points|gui/data/style.css'
python -m installer dist/voxmasq-*.whl

step "The settings app's desktop entry, icons, and AppStream data"
desktop-file-validate /usr/share/applications/tools.keymasq.Voxmasq.desktop
appstreamcli validate --no-net /usr/share/metainfo/tools.keymasq.Voxmasq.metainfo.xml
ls /usr/share/icons/hicolor/scalable/apps/tools.keymasq.Voxmasq.svg \
  /usr/share/icons/hicolor/symbolic/apps/tools.keymasq.Voxmasq-symbolic.svg

step "The CLI"
cd /
voxmasq --version
voxmasq --help >/dev/null
voxmasq service --help >/dev/null
# Models go to the user's data folder, with no Nix model folder involved.
voxmasq model list --json | python -c '
import json, os, sys
report = json.load(sys.stdin)
assert report["root"] == os.path.expanduser("~/.local/share/voxmasq/models"), report["root"]
assert [m["name"] for m in report["models"]] == ["1.7b", "0.6b"]
assert not any(m["installed"] for m in report["models"])
'

step "The worker's private directory"
private=/usr/lib/voxmasq
ls "$private"
# Nothing reaches the shared library directory, where a distribution llama.cpp lives.
if compgen -G '/usr/lib/libllama*' >/dev/null || compgen -G '/usr/lib/libggml*' >/dev/null; then
  echo "worker libraries leaked into /usr/lib" >&2
  exit 1
fi
# Every ELF file of the worker finds its libraries beside itself, with no
# build path. The overlay links no libraries of its own, see below.
for file in "$private"/*; do
  [[ -L $file || $file == */voxmasq-overlay ]] && continue
  runpath=$(readelf -d "$file" | sed -n 's/.*(RUNPATH).*\[\(.*\)\]/\1/p;s/.*(RPATH).*\[\(.*\)\]/\1/p')
  [[ $runpath == '$ORIGIN' ]] || { echo "$file has RUNPATH '$runpath'" >&2; exit 1; }
done
ldd "$private/qwen-live-worker" | grep -E 'libllama|libmtmd|libggml'
if ldd "$private/qwen-live-worker" | grep -E 'libllama|libmtmd|libggml' | grep -v "$private/"; then
  echo "the worker resolves a library outside $private" >&2
  exit 1
fi

step "Python finds the worker and the overlay"
python - <<'EOF'
from voxmasq import locations
assert locations.qwen_worker() == "/usr/lib/voxmasq/qwen-live-worker", locations.qwen_worker()
assert locations.default_backend() == "qwen-local"
assert locations.overlay() == "/usr/lib/voxmasq/voxmasq-overlay", locations.overlay()
assert locations.gui_installed()
print("worker", locations.qwen_worker(), "| overlay", locations.overlay(),
      "| default", locations.default_backend())
EOF
# The settings app's widgets load with GTK 4 and libadwaita, without a display.
python -c 'import voxmasq.gui.window'
voxmasq gui --help >/dev/null

step "The overlay links only the C library"
overlay=$private/voxmasq-overlay
needed=$(readelf -d "$overlay" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p')
echo $needed
for library in $needed; do
  [[ $library =~ ^(libc|libm|libgcc_s|ld-linux-x86-64)\.so ]] \
    || { echo "the overlay links $library" >&2; exit 1; }
done

step "The overlay's font, through fontconfig and from beside the program"
# With nothing beside it, the overlay loads fontconfig, which finds inter-font.
LD_DEBUG=libs "$overlay" --render /tmp/fontconfig.png 2>/tmp/fontconfig.log
grep -q 'calling init: .*libfontconfig' /tmp/fontconfig.log \
  || { echo "the overlay did not load fontconfig" >&2; exit 1; }
# With Inter beside it, as Nix and the AppImage install it, it loads no fontconfig.
mkdir /tmp/beside
cp "$overlay" /tmp/beside/
ln -s /usr/share/fonts/inter/InterVariable.ttf /tmp/beside/InterVariable.ttf
LD_DEBUG=libs /tmp/beside/voxmasq-overlay --render /tmp/beside.png 2>/tmp/beside.log
if grep -q libfontconfig /tmp/beside.log; then
  echo "the overlay loaded fontconfig with Inter beside it" >&2
  exit 1
fi
# Both drew with the same font.
cmp /tmp/fontconfig.png /tmp/beside.png
# Without a font or a Wayland display it fails with a message, which hands the
# daemon over to notifications.
for missing in font display; do
  set +e
  if [[ $missing == font ]]; then
    output=$(VOXMASQ_OVERLAY_FONT=/nonexistent "$overlay" --render /tmp/none.png 2>&1)
  else
    output=$(env -u WAYLAND_DISPLAY XDG_RUNTIME_DIR=/tmp "$overlay" </dev/null 2>&1)
  fi
  code=$?
  set -e
  echo "$output"
  [[ $code == 1 && $output == voxmasq-overlay:* ]] \
    || { echo "unexpected overlay exit $code without a $missing" >&2; exit 1; }
done

step "The GPU check without a GPU, from the installed and a moved directory"
for worker in "$private/qwen-live-worker" /tmp/moved/qwen-live-worker; do
  [[ $worker == /tmp/* ]] && cp -a "$private" /tmp/moved
  set +e
  output=$("$worker" --check-gpu 2>&1)
  code=$?
  set -e
  echo "$output"
  # The CPU backend loads from the worker's own directory, and a missing GPU
  # is a clean failure.
  [[ $code == 1 ]] && grep -q 'No supported GPU available' <<<"$output" \
    && grep -q '^device 0: CPU' <<<"$output" \
    || { echo "unexpected GPU check from $worker: exit $code" >&2; exit 1; }
done

step "The test suite against the installed package"
# As a user: some tests check behaviour under file permissions, which root ignores.
useradd --create-home tester
mkdir -p /tmp/suite/packaging /tmp/suite/native/llama.cpp /tmp/suite/native/overlay
cp -r "$build/tests" "$build/docs" "$build/pyproject.toml" "$build/CHANGELOG.md" /tmp/suite/
install -Dm644 "$build/scripts/latency.py" /tmp/suite/scripts/latency.py
cp -r "$build/packaging/systemd" "$build/packaging/aur" "$build/packaging/desktop" /tmp/suite/packaging/
cp "$build/native/llama.cpp/source.json" /tmp/suite/native/llama.cpp/
cp "$build/native/overlay/Cargo.toml" /tmp/suite/native/overlay/
chown -R tester /tmp/suite
cd /tmp/suite
runuser -u tester -- python -c \
  'import voxmasq; assert voxmasq.__file__.startswith("/usr/lib/"), voxmasq.__file__'
runuser -u tester -- python -m pytest -q -p no:cacheprovider tests

if [[ $CHECK_OVERLAY == --overlay ]]; then
  step "The overlay on the host's Wayland desktop, for 20 seconds"
  timeout 20 voxmasq overlay || [[ $? == 124 ]]
fi

step "All checks passed"
