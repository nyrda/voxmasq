#!/usr/bin/env bash
# Checks a built AppImage, without a display or a GPU:
#
#   bash packaging/appimage/verify-appimage.sh dist/appimage/Voxmasq-VERSION-x86_64.AppImage
#
# The CLI through the AppImage; the extracted payload against its file list;
# the settings app's desktop entry and AppStream data; only declared Python
# packages and no graphics drivers; the private directory with the worker, its
# CPU backends, and the overlay with its font; libadwaita and the settings
# app's widgets; the bundled helpers; a clean environment for host programs;
# and, as an unprivileged user with a temporary home, install, status, the
# wrapper, the superkeys, an update check, and uninstall.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "usage: $0 <Voxmasq.AppImage>" >&2
  exit 2
fi
appimage="$(realpath "$1")"
[[ -x "$appimage" ]] || { echo "not executable: $appimage" >&2; exit 1; }
fail() { echo "verify: $*" >&2; exit 1; }
check() { printf '== %s\n' "$*"; }

export APPIMAGE_EXTRACT_AND_RUN=1 NO_AT_BRIDGE=1
unset DISPLAY WAYLAND_DISPLAY

check "The CLI through the AppImage"
"$appimage" --version
"$appimage" --help | grep -q -- '--self-update'
"$appimage" service --help >/dev/null
"$appimage" model list --json >/dev/null
# Without a display it says what to run instead of opening the settings app.
"$appimage" | grep -q -- '--install'

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
(cd "$tmp" && "$appimage" --appimage-extract >/dev/null)
appdir="$tmp/AppDir"
[[ -d "$appdir" ]] || appdir="$tmp/squashfs-root"
[[ -d "$appdir" ]] || fail "extraction produced no AppDir"
assets="$appdir/share/voxmasq/appimage"

check "The payload matches its file list"
list="share/voxmasq/appimage/runtime-files.txt"
entries=$(($(wc -l <"$appdir/$list") - 1))
[[ "$(tail -n 1 "$appdir/$list")" == "end $entries" ]] || fail "the file list has no end marker"
missing="$(cd "$appdir" && LC_ALL=C comm -23 <(sed '$d' "$list") \
  <(find . -mindepth 2 \( -type f -o -type l \) ! -path "./$list" -printf '%y %s %P\n' | LC_ALL=C sort))"
[[ -z "$missing" ]] || fail "files differ from the list: $(head -n 5 <<<"$missing")"
for asset in version integration-version update-signing-key.asc tools.keymasq.Voxmasq.desktop \
  icons/hicolor/scalable/apps/tools.keymasq.Voxmasq.svg \
  icons/hicolor/symbolic/apps/tools.keymasq.Voxmasq-symbolic.svg settings-command fonts.conf; do
  [[ -f "$assets/$asset" ]] || fail "missing asset $asset"
done
[[ "$(cat "$assets/settings-command")" == gui ]] || fail "the settings app is not \`voxmasq gui\`"

check "The settings app's desktop entry and AppStream data"
desktop-file-validate "$assets/tools.keymasq.Voxmasq.desktop"
appstreamcli validate --no-net "$appdir/share/metainfo/tools.keymasq.Voxmasq.appdata.xml"
[[ "$(cat "$assets/version")" == "$("$appimage" --version | awk '{print $NF}')" ]] ||
  fail "the version file does not match voxmasq --version"

check "Only declared Python packages"
site="$(find "$appdir/lib" -maxdepth 3 -type d -name site-packages -print -quit)"
unexpected=()
while IFS= read -r name; do
  [[ "$name" == voxmasq || "$name" == voxmasq-*.dist-info || "$name" == __pycache__ ]] && continue
  allowed=0
  while IFS= read -r pattern; do
    [[ -n "$pattern" && "$pattern" != \#* ]] || continue
    # shellcheck disable=SC2053 # the manifest holds glob patterns
    [[ "$name" == $pattern ]] && allowed=1 && break
  done <"$assets/python-runtime-site-packages.txt"
  [[ "$allowed" == 1 ]] || unexpected+=("$name")
done < <(find "$site" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort)
[[ ${#unexpected[@]} -eq 0 ]] || fail "undeclared Python packages: ${unexpected[*]}"

check "No graphics drivers: the host's serve GTK and Vulkan"
drivers="$(find "$appdir" \( -path '*/lib/dri' -o -path '*/share/vulkan' -o -path '*/etc/vulkan' \
  -o -path '*/share/glvnd' -o -path '*/lib/gbm' -o -name 'libvulkan_*.so*' -o -name 'libVkLayer_*.so*' \
  -o -name 'libEGL_*.so*' -o -name 'libGLX_*.so*' -o -name 'libnvidia-*.so*' -o -name 'libgallium*.so*' \
  -o -name '*_icd.*.json' -o -name '*_icd.json' \) -print)"
[[ -z "$drivers" ]] || fail "bundled graphics drivers: $drivers"

check "The private directory: the worker and the overlay"
private="$appdir/lib/voxmasq"
for file in qwen-live-worker ld-linux-x86-64.so.2 libggml-vulkan.so libggml-cpu-x64.so libggml-cpu-haswell.so \
  voxmasq-overlay InterVariable.ttf LICENSE.Inter.txt; do
  [[ -e "$private/$file" ]] || fail "lib/voxmasq/$file is missing"
done
compgen -G "$private/libggml-cuda*" >/dev/null && fail "a CUDA backend is bundled"
compgen -G "$appdir/lib/libllama*" >/dev/null && fail "libllama leaked out of lib/voxmasq"
[[ -s "$appdir/share/licenses/voxmasq-overlay/crates.txt" ]] || fail "the overlay's crate licenses are missing"
compgen -G "$appdir/share/licenses/voxmasq-overlay/crates/*/*" >/dev/null ||
  fail "no crate license files are bundled"
loader="$appdir/lib/ld-linux-x86-64.so.2"
for file in "$private"/*; do
  [[ -L "$file" || "${file##*/}" == ld-linux-x86-64.so.2 ]] && continue
  file -b "$file" | grep -q '^ELF' || continue
  if [[ "${file##*/}" == voxmasq-overlay ]]; then
    # It links only the C library, and loads fontconfig only when needed.
    for library in $(readelf -d "$file" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p'); do
      [[ $library =~ ^(libc|libm|libgcc_s|ld-linux-x86-64)\.so ]] || fail "the overlay links $library"
    done
  else
    runpath="$(readelf -d "$file" | sed -n 's/.*(RUNPATH).*\[\(.*\)\]/\1/p')"
    [[ "$runpath" == '$ORIGIN' ]] || fail "$file has RUNPATH '$runpath'"
  fi
  # Every library resolves inside the AppImage, as on a host without them.
  outside="$("$loader" --library-path "$private:$appdir/lib" --list "$file" |
    awk -v appdir="$appdir" '$2 == "=>" && index($3, appdir) != 1 { print $1 " " $3 }')"
  [[ -z "$outside" ]] || fail "${file##*/} resolves libraries outside the AppImage: $outside"
done
set +e
output="$("$appdir/bin/qwen-live-worker" --check-gpu 2>&1)"
code=$?
set -e
echo "$output"
grep -q '^device 0: CPU' <<<"$output" || fail "the worker did not load its CPU backend"
[[ $code == 0 ]] || grep -q 'No supported GPU available' <<<"$output" ||
  fail "the GPU check failed with exit $code"

python_bin="$(find "$appdir/shared/bin" -name 'python3.*' -type f -print -quit)"
run_python() {
  env -u LD_LIBRARY_PATH PYTHONHOME="$appdir" GI_TYPELIB_PATH="$appdir/lib/girepository-1.0" \
    XDG_DATA_DIRS="$appdir/share:/usr/local/share:/usr/share" VOXMASQ_APPDIR="$appdir" \
    VOXMASQ_TOOLS_DIR="$appdir/bin" VOXMASQ_QWEN_WORKER="$appdir/bin/qwen-live-worker" \
    VOXMASQ_OVERLAY="$appdir/bin/voxmasq-overlay" VOXMASQ_GUI="$appdir/bin/voxmasq-gui" \
    "$loader" --library-path "$appdir/lib" "$python_bin" -P -s -B "$@"
}

check "Python, GTK, and Voxmasq's lookups"
APPDIR_EXPECTED="$appdir" run_python - <<'PY'
import os

import tomlkit, websockets  # noqa: F401
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from voxmasq.gui import app  # noqa: E402

assert (Adw.get_major_version(), Adw.get_minor_version()) >= app.MINIMUM_ADWAITA
# The settings app's pages load without a display.
import voxmasq.gui.window  # noqa: E402,F401

# Every typelib loads from the AppImage, not from the build environment.
repository = gi.Repository.get_default()
outside = {
    namespace: repository.get_typelib_path(namespace)
    for namespace in repository.get_loaded_namespaces()
    if not repository.get_typelib_path(namespace).startswith(os.environ["APPDIR_EXPECTED"])
}
assert not outside, outside

from voxmasq import locations  # noqa: E402
from voxmasq.process import host_environment  # noqa: E402

appdir = os.environ["APPDIR_EXPECTED"]
assert locations.qwen_worker() == f"{appdir}/bin/qwen-live-worker"
assert locations.default_backend() == "qwen-local"
assert locations.overlay() == f"{appdir}/bin/voxmasq-overlay"
assert locations.gui_installed()
for name in ("pw-record", "pw-dump", "wl-copy", "notify-send"):
    assert locations.tool(name) == f"{appdir}/bin/{name}", name
# Host programs get none of the AppImage's variables.
env = host_environment()
leaks = {key: value for key, value in env.items() if appdir in value}
assert not leaks, leaks
assert env["XDG_DATA_DIRS"] == "/usr/local/share:/usr/share", env["XDG_DATA_DIRS"]
assert "PYTHONHOME" not in env and "GI_TYPELIB_PATH" not in env
print(
    "PyGObject", gi.__version__,
    "GTK", f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}",
    "libadwaita", f"{Adw.get_major_version()}.{Adw.get_minor_version()}",
)
PY

check "The overlay draws with Inter from beside it, and finds fontconfig in the AppImage"
env -u LD_LIBRARY_PATH LD_DEBUG=libs "$appdir/bin/voxmasq-overlay" --render "$tmp/overlay.png" \
  2>"$tmp/overlay.log" || { cat "$tmp/overlay.log" >&2; fail "the overlay did not render"; }
[[ -s "$tmp/overlay.png" ]] || fail "the overlay wrote no image"
if grep -q 'calling init: .*libfontconfig' "$tmp/overlay.log"; then
  fail "the overlay loaded fontconfig with Inter beside it"
fi
# For characters Inter lacks it loads the bundled fontconfig, whose libraries
# all resolve inside the AppImage.
outside="$("$loader" --library-path "$private:$appdir/lib" --list "$appdir/lib/libfontconfig.so.1" |
  awk -v appdir="$appdir" '$2 == "=>" && index($3, appdir) != 1 { print $1 " " $3 }')"
[[ -z "$outside" ]] || fail "fontconfig resolves libraries outside the AppImage: $outside"

check "The bundled helpers"
env -u LD_LIBRARY_PATH "$appdir/bin/pw-record" --help >/dev/null
env -u LD_LIBRARY_PATH "$appdir/bin/pw-dump" --help >/dev/null
env -u LD_LIBRARY_PATH "$appdir/bin/notify-send" --help >/dev/null
env -u LD_LIBRARY_PATH "$appdir/bin/wl-copy" --help >/dev/null

check "glibc"
find "$appdir" -type f -exec sh -c 'for f; do if file -b "$f" | grep -q "^ELF"; then echo "$f"; fi; done' sh {} + |
  bash "$(dirname "${BASH_SOURCE[0]}")/check-glibc-compatibility.sh" "$appdir/lib/libc.so.6"

check "Install, status, the wrapper, and uninstall, as a user"
# Under $tmp, which the exit trap removes whatever fails.
home="$tmp/home"
mkdir -m 0755 "$home"
chmod 0755 "$tmp"
if [[ "$(id -u)" == 0 ]]; then
  id voxmasq-verify >/dev/null 2>&1 || useradd --create-home voxmasq-verify
  as_user=(runuser -u voxmasq-verify --)
  copy="$tmp/Voxmasq.AppImage"
  install -o voxmasq-verify -m 0755 "$appimage" "$copy"
  chown voxmasq-verify "$home"
else
  as_user=()
  copy="$appimage"
fi
"${as_user[@]}" env -i HOME="$home" PATH="$home/.local/bin:/usr/bin:/bin" APPIMAGE_EXTRACT_AND_RUN=1 \
  VERIFY_APPIMAGE="$copy" sh -euc '
  # A superkey that Voxmasq wrote for another installation, such as pip.
  mkdir -p "$HOME/.config/keymasq/superkeys"
  printf "%s\n" "name = \"Voxmasq\"" "mode = \"overload\"" \
    "[[actions.overload_down]]" "action = \"exec\"" "cmd = \"/opt/old/bin/voxmasq start\"" \
    "[[actions.overload_up]]" "action = \"exec\"" "cmd = \"/opt/old/bin/voxmasq stop --wait\"" \
    >"$HOME/.config/keymasq/superkeys/voxmasq.toml"
  "$VERIFY_APPIMAGE" --install --no-service
  "$VERIFY_APPIMAGE" --appimage-status >"$HOME/status"
  cat "$HOME/status"
  grep -qx installed=yes "$HOME/status"
  grep -qx launch=appimage "$HOME/status"
  grep -qx wrapper_state=managed "$HOME/status"
  grep -qx desktop_entry=yes "$HOME/status"
  grep -qx superkey=current "$HOME/status"
  # The wrapper runs the extracted runtime, and everything names the wrapper.
  voxmasq --version
  voxmasq --appimage-status | grep -qx launch=installed
  grep -qx "Exec=$HOME/.local/bin/voxmasq gui" "$HOME/.local/share/applications/tools.keymasq.Voxmasq.desktop"
  [ -f "$HOME/.local/share/icons/hicolor/symbolic/apps/tools.keymasq.Voxmasq-symbolic.svg" ]
  grep -q "$HOME/.local/bin/voxmasq start" "$HOME/.config/keymasq/superkeys/voxmasq.toml"
  if grep -rq -e /tmp/appimage -e /.mount_ "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config"; then
    echo "a path into the AppImage was written" >&2
    exit 1
  fi
  [ -L "$HOME/.local/share/voxmasq/runtime/current" ]
  # An update check against a local, unsigned manifest of this same release.
  mkdir -p "$HOME/channel"
  sum=$(sha256sum "$VERIFY_APPIMAGE" | cut -d" " -f1)
  version=$(voxmasq --version | awk "{print \$NF}")
  printf "{\"version\": \"%s\", \"architecture\": \"x86_64\", \"appimage_url\": \"file://%s\", \"sha256\": \"%s\"}\n" \
    "$version" "$VERIFY_APPIMAGE" "$sum" >"$HOME/channel/latest-x86_64.json"
  VOXMASQ_APPIMAGE_UPDATE_BASE_URL="file://$HOME/channel" voxmasq --check-update --allow-unsigned | tee "$HOME/check"
  grep -qx update_available=no "$HOME/check"
  VOXMASQ_APPIMAGE_UPDATE_BASE_URL="file://$HOME/channel" voxmasq --self-update --allow-unsigned |
    grep -q "already installed"
  # A signed check fails without the signature rather than going ahead.
  if VOXMASQ_APPIMAGE_UPDATE_BASE_URL="file://$HOME/channel" voxmasq --check-update 2>/dev/null; then
    echo "an update check without a signature succeeded" >&2
    exit 1
  fi
  # The release channel never skips the signature.
  if voxmasq --check-update --allow-unsigned 2>/dev/null; then
    echo "--allow-unsigned worked on the release channel" >&2
    exit 1
  fi
  # A newer release whose AppImage does not match its checksum is refused, and
  # the installation stays as it was.
  before=$(readlink "$HOME/.local/share/voxmasq/runtime/current")
  printf "{\"version\": \"99.0\", \"architecture\": \"x86_64\", \"appimage_url\": \"file://%s\", \"sha256\": \"%064d\"}\n" \
    "$VERIFY_APPIMAGE" 0 >"$HOME/channel/latest-x86_64.json"
  if VOXMASQ_APPIMAGE_UPDATE_BASE_URL="file://$HOME/channel" voxmasq --self-update --allow-unsigned 2>"$HOME/refused"; then
    echo "an update with a wrong checksum was installed" >&2
    exit 1
  fi
  grep -q "does not match" "$HOME/refused"
  [ "$(readlink "$HOME/.local/share/voxmasq/runtime/current")" = "$before" ]
  mkdir -p "$HOME/.config/voxmasq" "$HOME/.local/share/voxmasq/models"
  touch "$HOME/.config/voxmasq/config.toml"
  voxmasq --uninstall
  [ ! -e "$HOME/.local/bin/voxmasq" ]
  [ ! -e "$HOME/.local/share/voxmasq/runtime" ]
  [ ! -e "$HOME/.local/share/applications/tools.keymasq.Voxmasq.desktop" ]
  [ -f "$HOME/.config/voxmasq/config.toml" ]
  [ -d "$HOME/.local/share/voxmasq/models" ]
  [ -f "$HOME/.config/keymasq/superkeys/voxmasq.toml" ]
  # --purge also removes the settings, the models, and the superkey Voxmasq wrote.
  "$VERIFY_APPIMAGE" --install --no-service >/dev/null
  voxmasq --uninstall --purge
  [ ! -e "$HOME/.config/voxmasq" ]
  [ ! -e "$HOME/.local/share/voxmasq" ]
  [ ! -e "$HOME/.config/keymasq/superkeys/voxmasq.toml" ]
'

check "All checks passed"
