#!/usr/bin/env bash
# Builds and checks Voxmasq without Nix in a plain Arch Linux container: the
# worker with CMake from the pinned llama.cpp, the wheel with `python -m build`,
# both installed into /usr as a distribution package would, then the CLI, the
# install layout, the pytest suite against the installed package, and the
# worker's GPU check, which fails cleanly without a GPU.
#
#   scripts/check-arch.sh            # run every check in a new container
#   scripts/check-arch.sh --overlay  # then show the overlay on this Wayland desktop
#                                    # for 20 seconds; `hyprctl layers` lists it
#
# Needs podman and network access for the Arch packages and llama.cpp.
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
  python-websockets python-tomlkit python-gobject python-cairo gtk4 gtk4-layer-shell \
  libadwaita desktop-file-utils appstream \
  pipewire libnotify wl-clipboard python-pytest python-pytest-asyncio >/dev/null

build=/build
rm -rf "$build"
mkdir -p "$build"
# The source without build results or caches.
tar -C /src --exclude=./result\* --exclude=__pycache__ --exclude=.pytest_cache \
  --exclude=.ruff_cache --exclude=./build -cf - . | tar -C "$build" -xf -
cd "$build"

step "Build the worker with CMake from the pinned llama.cpp"
cmake -S native/qwen -B worker -G Ninja -DCMAKE_INSTALL_PREFIX=/usr \
  -DGGML_NATIVE=OFF -DGGML_VULKAN=ON
cmake --build worker
cmake --install worker --component worker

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
# Every ELF file finds its libraries beside itself, with no build path.
for file in "$private"/*; do
  [[ -L $file ]] && continue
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
assert locations.overlay_installed()
assert locations.gui_installed()
print("worker", locations.qwen_worker(), "| default", locations.default_backend())
EOF
# The settings app's widgets load with GTK 4 and libadwaita, without a display.
python -c 'import voxmasq.gui.window'
voxmasq gui --help >/dev/null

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
mkdir -p /tmp/suite/packaging
cp -r "$build/tests" "$build/pyproject.toml" "$build/CHANGELOG.md" /tmp/suite/
cp -r "$build/packaging/systemd" /tmp/suite/packaging/
chown -R tester /tmp/suite
cd /tmp/suite
runuser -u tester -- python -c \
  'import voxmasq; assert voxmasq.__file__.startswith("/usr/lib/"), voxmasq.__file__'
runuser -u tester -- python -m pytest -q -p no:cacheprovider tests

if [[ $CHECK_OVERLAY == --overlay ]]; then
  step "The overlay on the host's Wayland desktop, for 20 seconds"
  # No GPU in the container: GTK draws with cairo.
  GSK_RENDERER=cairo timeout 20 voxmasq overlay --style wave || [[ $? == 124 ]]
fi

step "All checks passed"
