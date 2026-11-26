#!/usr/bin/env bash
# Builds the x86_64 AnyLinux AppImage in an Arch Linux environment prepared by
# get-dependencies.sh. Writes dist/appimage/Voxmasq-VERSION-x86_64.AppImage.
#
# The helpers that assemble it (quick-sharun, sharun, appimagetool, uruntime,
# mkdwarfs, anylinux.c) and Inter's font are downloaded at pinned versions and
# checked against their SHA-256, as are llama.cpp for the worker and the
# overlay's crates. The Python runtime, GTK 4, libadwaita, and the helper
# programs come from the build environment's packages. See
# packaging/appimage/README.md.
#
# VOXMASQ_APPIMAGE_NATIVE_DIR    the worker and overlay installed earlier by
#                                scripts/build-native.sh, which skips building them
# VOXMASQ_APPIMAGE_SIGNING_KEY   the update public key to embed, instead of
#                                assets/update-signing-key.asc
# VOXMASQ_APPIMAGE_REQUIRE_SIGNING_KEY=1  fail when the embedded key is the
#                                placeholder, as release builds do
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERE="$REPO_ROOT/packaging/appimage"
# Deleted and recreated on every build.
BUILD_ROOT="$REPO_ROOT/build/appimage"
APPDIR="$BUILD_ROOT/AppDir"
WORKDIR="$BUILD_ROOT/work"
STAGING="$BUILD_ROOT/python-staging"
APPIMAGE_OUT="$BUILD_ROOT/out"
DIST_DIR="${VOXMASQ_APPIMAGE_DIST_DIR:-$REPO_ROOT/dist/appimage}"
APP_ID=tools.keymasq.Voxmasq
ASSETS=share/voxmasq/appimage
ARCH="$(uname -m)"

# Pinned build helpers. Update each version with its checksum, as the README describes.
ANYLINUX_REV=b3a9e985cdedf7efa81d172f182cd13983743147
QUICK_SHARUN_URL="https://raw.githubusercontent.com/pkgforge-dev/Anylinux-AppImages/$ANYLINUX_REV/useful-tools/quick-sharun.sh"
QUICK_SHARUN_SHA256=4b765d0b38621852f5fc6cbf460641fcce6103b548582d58942abc65ab7dbd93
ANYLINUX_SOURCE_URL="https://raw.githubusercontent.com/pkgforge-dev/Anylinux-AppImages/$ANYLINUX_REV/useful-tools/lib/anylinux.c"
ANYLINUX_SOURCE_SHA256=f29196b8c8e1ad8c76002eed1b9a7149000b40442514074262ede01a4f60ae05
GTK_CLASS_FIX_URL="https://raw.githubusercontent.com/pkgforge-dev/Anylinux-AppImages/$ANYLINUX_REV/useful-tools/lib/gtk-class-fix.c"
GTK_CLASS_FIX_SHA256=688baada3b4df75cddab2f3a08f61c7bbd299e784a3935ba439bac9e0e61bdd9
SHARUN_VERSION=2.2.3
SHARUN_SHA256=9befc93354f595bf1b6d2898cf745aab93838079a63400af1136d6b072ec13fa
APPIMAGETOOL_VERSION=0.3.2
APPIMAGETOOL_SHA256=44bedf8868cf6ff9f90654ad7260e6d1c0966d20276dced41fa8450f18eb2214
URUNTIME_VERSION=0.5.8
URUNTIME_SHA256=7edba92a430f71a2dcfe161ef9d143d0379894443666769ecf8884f41034d236
DWARFS_VERSION=0.15.3
DWARFS_SHA256=30c868737fdf7b4167b35650839bcbce0fd73d203f83702bc0afa7eaa2e1bded
# The overlay's font, as THIRD_PARTY.md names it.
INTER_VERSION=4.1
INTER_SHA256=9883fdd4a49d4fb66bd8177ba6625ef9a64aa45899767dde3d36aa425756b11e
# The license notices of what the AppImage file itself carries: the uruntime
# runtime with DwarFS's reading code, and sharun, at the versions above.
URUNTIME_LICENSE_SHA256=c4b670b0607ef626e670733093c9e4304b3bacc5076742de826d45f83e12e9d3
SHARUN_LICENSE_SHA256=ed1795c447be9b4ae96262f583b559f733a82f627b0265f860f22488c7f8b2ff
DWARFS_LICENSE_SHA256=01aacaeaa55c6d58fe8e78f1bc9904397e3428e9a381b8ca7e3352f85d52c2c7

download_verified() {
  local label="$1" url="$2" expected="$3" destination="$4" actual
  curl -fsSL --retry 3 "$url" -o "$destination.download"
  actual="$(sha256sum "$destination.download" | awk '{print $1}')"
  if [[ "$actual" != "$expected" ]]; then
    echo "$label checksum mismatch for $url" >&2
    echo "expected: $expected" >&2
    echo "actual:   $actual" >&2
    exit 1
  fi
  mv -f "$destination.download" "$destination"
}

prepare_helpers() {
  local vendor="$BUILD_ROOT/verified-inputs"
  install -d "$vendor" "$APPDIR/lib"
  download_verified quick-sharun "$QUICK_SHARUN_URL" "$QUICK_SHARUN_SHA256" "$vendor/quick-sharun"
  download_verified anylinux.c "$ANYLINUX_SOURCE_URL" "$ANYLINUX_SOURCE_SHA256" "$vendor/anylinux.c"
  download_verified gtk-class-fix.c "$GTK_CLASS_FIX_URL" "$GTK_CLASS_FIX_SHA256" "$vendor/gtk-class-fix.c"
  download_verified sharun \
    "https://github.com/pkgforge-dev/sharun/releases/download/$SHARUN_VERSION/sharun-$ARCH" \
    "$SHARUN_SHA256" "$vendor/sharun"
  download_verified appimagetool \
    "https://github.com/pkgforge-dev/appimagetool/releases/download/$APPIMAGETOOL_VERSION/appimagetool-$ARCH-linux" \
    "$APPIMAGETOOL_SHA256" "$vendor/appimagetool"
  download_verified uruntime \
    "https://github.com/VHSgunzo/uruntime/releases/download/v$URUNTIME_VERSION/uruntime-appimage-dwarfs-lite-$ARCH" \
    "$URUNTIME_SHA256" "$vendor/uruntime"
  download_verified mkdwarfs \
    "https://github.com/mhx/dwarfs/releases/download/v$DWARFS_VERSION/dwarfs-universal-$DWARFS_VERSION-Linux-$ARCH" \
    "$DWARFS_SHA256" "$vendor/mkdwarfs"
  download_verified Inter \
    "https://github.com/rsms/inter/releases/download/v$INTER_VERSION/Inter-$INTER_VERSION.zip" \
    "$INTER_SHA256" "$vendor/Inter.zip"
  "$PYTHON" -I - "$vendor/Inter.zip" "$vendor/inter" <<'PY'
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as archive:
    for name in ("InterVariable.ttf", "LICENSE.txt"):
        archive.extract(name, sys.argv[2])
PY
  INTER_DIR="$vendor/inter"
  install -d "$vendor/licenses"
  download_verified "uruntime license" \
    "https://raw.githubusercontent.com/VHSgunzo/uruntime/v$URUNTIME_VERSION/LICENSE" \
    "$URUNTIME_LICENSE_SHA256" "$vendor/licenses/uruntime"
  download_verified "sharun license" \
    "https://raw.githubusercontent.com/pkgforge-dev/sharun/$SHARUN_VERSION/LICENSE" \
    "$SHARUN_LICENSE_SHA256" "$vendor/licenses/sharun"
  download_verified "DwarFS license" \
    "https://raw.githubusercontent.com/mhx/dwarfs/v$DWARFS_VERSION/LICENSE" \
    "$DWARFS_LICENSE_SHA256" "$vendor/licenses/dwarfs"
  HELPER_LICENSES="$vendor/licenses"
  chmod 0755 "$vendor"/{quick-sharun,appimagetool,uruntime,mkdwarfs}
  install -m 0755 "$vendor/sharun" "$APPDIR/sharun"
  cc -shared -fPIC -O2 "$vendor/anylinux.c" -o "$APPDIR/lib/anylinux.so"
  QUICK_SHARUN="$vendor/quick-sharun"
  # quick-sharun takes these instead of downloading its own. It builds
  # gtk-class-fix whenever GTK uses glycin, from a URL it fetches with wget
  # when installed and curl otherwise; only curl reads this file:// URL.
  if command -v wget >/dev/null; then
    echo "uninstall wget: quick-sharun would use it, and it cannot read the pinned local sources" >&2
    exit 1
  fi
  export APPIMAGETOOL="$vendor/appimagetool" RUNTIME="$vendor/uruntime" DWARFS_CMD="$vendor/mkdwarfs"
  export GTK_CLASS_FIX_SOURCE="file://$vendor/gtk-class-fix.c"
}

require_python_modules() {
  "$PYTHON" - <<'PY'
import sys

import build, gi, installer, tomlkit, websockets  # noqa: F401

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

# As voxmasq/gui/app.py requires.
if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 7):
    sys.exit(f"the settings app needs libadwaita 1.7 or newer, not {Adw.get_minor_version()}")
PY
}

# The worker and the overlay, as scripts/check-arch.sh builds them.
build_native() {
  if [[ -n "${VOXMASQ_APPIMAGE_NATIVE_DIR:-}" ]]; then
    NATIVE_DIR="$(realpath "$VOXMASQ_APPIMAGE_NATIVE_DIR")"
  else
    NATIVE_DIR="$BUILD_ROOT/native"
    bash "$REPO_ROOT/scripts/build-native.sh" "$NATIVE_DIR" "$REPO_ROOT/build/appimage-native"
  fi
  local program
  for program in qwen-live-worker voxmasq-overlay; do
    [[ -x "$NATIVE_DIR/lib/voxmasq/$program" ]] || {
      echo "no $program in $NATIVE_DIR/lib/voxmasq" >&2
      exit 1
    }
  done
}

build_wheel() {
  rsync -a --exclude .git --exclude build --exclude dist --exclude 'result*' \
    --exclude __pycache__ --exclude .pytest_cache --exclude .ruff_cache --exclude .venv \
    "$REPO_ROOT/" "$WORKDIR/source/"
  "$PYTHON" -m build --wheel --no-isolation --outdir "$WORKDIR/wheel" "$WORKDIR/source"
  "$PYTHON" -m installer --destdir "$STAGING" "$WORKDIR"/wheel/*.whl
}

# The settings app's desktop entry, AppStream data, and icons, as the wheel
# installs them from packaging/desktop and voxmasq/gui/data.
find_desktop_files() {
  local data
  data="$(find "$STAGING" -type d -path '*/share/applications' -print -quit)"
  data="${data%/applications}"
  DESKTOP_SOURCE="$data/applications/$APP_ID.desktop"
  METAINFO_SOURCE="$data/metainfo/$APP_ID.metainfo.xml"
  ICONS_SOURCE="$data/icons/hicolor"
  ICON_SOURCE="$ICONS_SOURCE/scalable/apps/$APP_ID.svg"
  local file
  for file in "$DESKTOP_SOURCE" "$METAINFO_SOURCE" "$ICON_SOURCE"; do
    [[ -f "$file" ]] || {
      echo "the wheel does not install $file" >&2
      exit 1
    }
  done
  # `Exec=voxmasq ARGS` opens the settings app; the launcher runs ARGS.
  SETTINGS_COMMAND="$(sed -n 's/^Exec=voxmasq \(.*\)$/\1/p' "$DESKTOP_SOURCE" | head -n 1)"
  [[ -n "$SETTINGS_COMMAND" ]] || {
    echo "$DESKTOP_SOURCE does not run \`voxmasq ARGS\`" >&2
    exit 1
  }
}

install_launcher() {
  for name in voxmasq voxmasq-overlay voxmasq-gui qwen-live-worker; do
    install -Dm755 "$HERE/runtime/voxmasq-appimage-runtime.sh" "$APPDIR/bin/$name"
  done
}

install_assets() {
  local assets="$APPDIR/$ASSETS" key="${VOXMASQ_APPIMAGE_SIGNING_KEY:-$HERE/assets/update-signing-key.asc}"
  # The icons the installer copies to the user's icon theme: the app's own and
  # its symbolic one. The settings app's other icons load from its package.
  install -d "$assets/icons/hicolor"
  cp -r "$ICONS_SOURCE/." "$assets/icons/hicolor/"
  printf '%s\n' "$VERSION" >"$assets/version"
  install -m644 "$HERE/assets/integration-version" "$HERE/assets/python-runtime-site-packages.txt" \
    "$HERE/assets/typelibs.txt" "$HERE/assets/fonts.conf" "$assets/"
  install -m644 "$DESKTOP_SOURCE" "$assets/$APP_ID.desktop"
  install -Dm644 "$METAINFO_SOURCE" "$APPDIR/share/metainfo/$APP_ID.appdata.xml"
  printf '%s\n' "$SETTINGS_COMMAND" >"$assets/settings-command"
  # A private key exported by mistake must never ship.
  if grep -q 'PRIVATE KEY' "$key"; then
    echo "$key holds a private key; give the public key to embed" >&2
    exit 1
  fi
  install -m644 "$key" "$assets/update-signing-key.asc"
  if ! grep -q 'BEGIN PGP PUBLIC KEY BLOCK' "$assets/update-signing-key.asc"; then
    if [[ "${VOXMASQ_APPIMAGE_REQUIRE_SIGNING_KEY:-0}" == 1 ]]; then
      echo "the update signing key in $key is a placeholder; release builds need the real one" >&2
      exit 1
    fi
    echo "warning: no update signing key; this AppImage updates only with --allow-unsigned" >&2
  fi
  install -d "$APPDIR/share/licenses/voxmasq"
  install -m644 "$REPO_ROOT/LICENSE" "$REPO_ROOT/THIRD_PARTY.md" "$REPO_ROOT"/native/LICENSE.* \
    "$APPDIR/share/licenses/voxmasq/"
  local helper
  for helper in uruntime sharun dwarfs; do
    install -Dm644 "$HELPER_LICENSES/$helper" "$APPDIR/share/licenses/$helper/LICENSE"
  done
}

# quick-sharun maps /usr paths in binaries to random /tmp ones unless told
# not to. Restore any it wrote anyway and drop its hook, as Keymasq does.
remove_hardcoded_path_mapping() {
  local hook="$APPDIR/bin/01-path-mapping-hardcoded.hook"
  [[ -f "$hook" ]] || return 0
  "$PYTHON" - "$APPDIR" "$hook" <<'PY'
from pathlib import Path
import re
import sys

appdir, hook = Path(sys.argv[1]), Path(sys.argv[2])
text = hook.read_text(encoding="utf-8")
replacements = []
for kind in ("bin", "lib", "share"):
    match = re.search(rf"^_tmp_{kind}=(.*)$", text, re.MULTILINE)
    if match and (token := match.group(1).strip().strip("\"'")):
        generated, original = f"/tmp/{token}".encode(), f"/usr/{kind}".encode()
        if len(generated) != len(original):
            raise SystemExit(f"cannot restore the {kind} path mapping")
        replacements.append((generated, original))
for root in (appdir / "lib", appdir / "shared/bin"):
    for path in root.rglob("*") if root.is_dir() else ():
        if path.is_file() and not path.is_symlink():
            content = path.read_bytes()
            restored = content
            for generated, original in replacements:
                restored = restored.replace(generated, original)
            if restored != content:
                path.write_bytes(restored)
hook.unlink()
PY
}

ensure_python_command() {
  local versioned
  versioned="$("$PYTHON" -c 'import sys; print(f"python{sys.version_info.major}.{sys.version_info.minor}")')"
  [[ -x "$APPDIR/shared/bin/$versioned" ]] || {
    echo "quick-sharun did not deploy $versioned" >&2
    exit 1
  }
  [[ -e "$APPDIR/shared/bin/python3" ]] || ln -s "$versioned" "$APPDIR/shared/bin/python3"
}

# Only the declared runtime packages, not the build tools in site-packages.
copy_python_packages() {
  local python_lib bundled_site runtime_site staged_site pattern
  local -a matches
  python_lib="$(find "$APPDIR/lib" -maxdepth 1 -type d -name 'python3*' -print -quit)"
  [[ -n "$python_lib" ]] || {
    echo "no bundled Python library directory in $APPDIR/lib" >&2
    exit 1
  }
  bundled_site="$python_lib/site-packages"
  runtime_site="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
  staged_site="$(find "$STAGING" -type d -name site-packages -print -quit)"
  rm -rf "$bundled_site"
  mkdir -p "$bundled_site"
  while IFS= read -r pattern; do
    [[ -n "$pattern" && "$pattern" != \#* ]] || continue
    mapfile -t matches < <(compgen -G "$runtime_site/$pattern" || true)
    [[ ${#matches[@]} -gt 0 ]] || {
      echo "the Python package $pattern is not installed" >&2
      exit 1
    }
    cp -aL "${matches[@]}" "$bundled_site/"
  done <"$HERE/assets/python-runtime-site-packages.txt"
  cp -a "$staged_site"/voxmasq "$staged_site"/voxmasq-*.dist-info "$bundled_site/"
  chmod -R u+w "$bundled_site"
  # Compiled once here: the runtime is read-only and runs Python with -B.
  "$PYTHON" -m compileall -q -j0 "$bundled_site" "$python_lib" >/dev/null || true
  PYTHON_LIB="$python_lib"
}

# The worker and the overlay keep their private directory, the worker's
# libraries with RUNPATH $ORIGIN. The worker finds its ggml modules, and the
# overlay its font, beside /proc/self/exe, which is the dynamic loader when one
# runs them, so the directory gets its own copy of the loader.
install_native() {
  local private="$APPDIR/lib/voxmasq"
  cp -a "$NATIVE_DIR/lib/voxmasq" "$private"
  cp -L "$APPDIR/lib/ld-linux-x86-64.so.2" "$private/ld-linux-x86-64.so.2"
  install -m644 "$INTER_DIR/InterVariable.ttf" "$private/InterVariable.ttf"
  install -m644 "$INTER_DIR/LICENSE.txt" "$private/LICENSE.Inter.txt"
}

# The overlay links its crates, so their license files ship with it, from the
# sources Cargo fetched for the lock file, with a list of each crate's license.
write_crate_licenses() {
  local out="$APPDIR/share/licenses/voxmasq-overlay"
  install -d "$out/crates"
  # Fetched again when the overlay was built elsewhere, as in CI's cache.
  (cd "$REPO_ROOT/native/overlay" && cargo fetch --locked)
  cargo metadata --manifest-path "$REPO_ROOT/native/overlay/Cargo.toml" --format-version 1 \
    --locked --offline --filter-platform "$ARCH-unknown-linux-gnu" >"$WORKDIR/crates.json"
  "$PYTHON" -I - "$WORKDIR/crates.json" "$out" <<'PY'
import json
import shutil
import sys
from pathlib import Path

metadata = json.load(open(sys.argv[1], encoding="utf-8"))
out = Path(sys.argv[2])
members = set(metadata["workspace_members"])
# The crates the overlay links: its dependency graph without build-only crates.
nodes = {node["id"]: node for node in metadata["resolve"]["nodes"]}
linked, pending = set(), list(members)
while pending:
    for dependency in nodes[pending.pop()]["deps"]:
        kinds = {kind["kind"] for kind in dependency["dep_kinds"]}
        if kinds & {None, "normal"} and dependency["pkg"] not in linked:
            linked.add(dependency["pkg"])
            pending.append(dependency["pkg"])
lines = []
for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
    if package["id"] not in linked:
        continue
    source = Path(package["manifest_path"]).parent
    folder = out / "crates" / f"{package['name']}-{package['version']}"
    files = [
        path
        for path in sorted(source.iterdir())
        if path.is_file() and path.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE"))
    ]
    if files:
        folder.mkdir(parents=True)
        for path in files:
            shutil.copy(path, folder / path.name)
    else:
        print(f"warning: the crate {package['name']} ships no license file", file=sys.stderr)
    lines.append(f"{package['name']} {package['version']} {package['license']}")
if not lines:
    sys.exit("cargo metadata lists no crates the overlay links")
(out / "crates.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"crate licenses: {len(lines)} crates")
PY
  install -m644 "$REPO_ROOT/LICENSE" "$out/LICENSE"
}

# A library the worker, a ggml module, or the overlay needs, such as libvulkan,
# that the build environment lacks would leave it unloadable on every host.
check_worker_dependencies() {
  local file missing=""
  for file in "$APPDIR"/lib/voxmasq/*; do
    [[ -L "$file" || "${file##*/}" == ld-linux-x86-64.so.2 ]] && continue
    [[ "$(file -b "$file")" == ELF\ * ]] || continue
    missing+="$(ldd "$file" | awk -v file="${file##*/}" '/not found/ { print file ": " $1 }')"
  done
  [[ -z "$missing" ]] || {
    echo "the worker's libraries are missing dependencies:" >&2
    echo "$missing" >&2
    exit 1
  }
}

copy_build_library() {
  local dependency="$1"
  [[ -f "$dependency" && "$dependency" != "$APPDIR"/* ]] || return 0
  local destination
  destination="$APPDIR/lib/$(basename "$dependency")"
  if [[ ! -e "$destination" ]]; then
    cp -L "$dependency" "$destination"
    chmod u+w "$destination"
  fi
}

# Only the declared namespaces and what they depend on: quick-sharun copies
# every typelib in the build environment, which would pull GTK 3 and
# GStreamer along through bundle_typelib_libraries.
prune_typelibs() {
  local keep
  keep="$(GI_TYPELIB_PATH="$APPDIR/lib/girepository-1.0" "$PYTHON" - "$HERE/assets/typelibs.txt" <<'PY'
import importlib
import sys
import warnings

import gi

warnings.simplefilter("ignore")
for line in open(sys.argv[1], encoding="utf-8"):
    if line.strip() and not line.startswith("#"):
        namespace, version = line.split()
        gi.require_version(namespace, version)
        importlib.import_module(f"gi.repository.{namespace}")
repository = gi.Repository.get_default()
for namespace in repository.get_loaded_namespaces():
    print(f"{namespace}-{repository.get_version(namespace)}.typelib")
PY
  )"
  find "$APPDIR/lib/girepository-1.0" -name '*.typelib' -printf '%f\n' | while IFS= read -r typelib; do
    grep -Fqx "$typelib" <<<"$keep" || rm -f "$APPDIR/lib/girepository-1.0/$typelib"
  done
  echo "typelibs: $(tr '\n' ' ' <<<"$keep")"
}

# Libraries that typelibs load by name, such as libadwaita, which no ELF file
# links.
bundle_typelib_libraries() {
  local name dependency
  compgen -G "$APPDIR/lib/girepository-1.0/*.typelib" >/dev/null || {
    echo "quick-sharun deployed no typelibs" >&2
    exit 1
  }
  strings "$APPDIR"/lib/girepository-1.0/*.typelib | tr ',' '\n' |
    awk '/^lib.*\.so(\.|$)/' | sort -u | while IFS= read -r name; do
    dependency="$(find /usr/lib -maxdepth 1 \( -type f -o -type l \) -name "$name" -print -quit)"
    [[ -z "$dependency" ]] || copy_build_library "$dependency"
  done
}

# Every library an ELF file in the AppDir links, until nothing new turns up.
bundle_elf_dependencies() {
  local list="$BUILD_ROOT/elf-dependencies.txt" copied dependency elf
  for _ in 1 2 3 4; do
    : >"$list"
    while IFS= read -r -d '' elf; do
      [[ "$(file -Lb "$elf")" == ELF\ * ]] || continue
      ldd "$elf" 2>/dev/null | awk '$2 == "=>" && $3 ~ /^\// { print $3 } $1 ~ /^\// { print $1 }' \
        >>"$list" || true
    done < <(find "$@" -type f \( -name '*.so' -o -name '*.so.*' -o -perm /111 \) -print0)
    sort -u -o "$list" "$list"
    copied=0
    while IFS= read -r dependency; do
      if [[ -f "$dependency" && ! -e "$APPDIR/lib/$(basename "$dependency")" ]]; then
        copy_build_library "$dependency"
        copied=1
      fi
    done <"$list"
    [[ "$copied" == 1 ]] || break
  done
}

# The host's graphics drivers serve GTK and the worker's Vulkan backend; the
# AppImage keeps only the loaders that find them.
remove_graphics_drivers() {
  rm -rf "$APPDIR/lib/dri" "$APPDIR/lib/gbm" "$APPDIR/lib/vdpau" \
    "$APPDIR/share/drirc.d" "$APPDIR/share/glvnd" "$APPDIR/share/vulkan" "$APPDIR/etc/vulkan"
  # GLVND's own libEGL.so.1 and libGLX.so.0 stay; vendor libraries such as
  # libEGL_mesa or libGLX_nvidia go.
  find "$APPDIR/lib" -maxdepth 1 \( -name 'libvulkan_*.so*' -o -name 'libVkLayer_*.so*' \
    -o -name 'libEGL_*.so*' -o -name 'libGLX_*.so*' -o -name 'libnvidia-*.so*' \
    -o -name 'libgallium*.so*' -o -name 'libdril*.so*' \) -delete
}

# The license files of every Arch package that supplied a bundled file, and
# a list of those packages with their versions.
write_licenses() {
  local -a sources=()
  local file original
  while IFS= read -r -d '' file; do
    original="/usr/lib/${file#"$APPDIR"/lib/}"
    [[ -e "$original" ]] || original="/usr/bin/${file##*/}"
    [[ -e "$original" ]] && sources+=("$(realpath "$original")")
  done < <(find "$APPDIR/lib" "$APPDIR/shared/bin" -path "$APPDIR/lib/voxmasq" -prune -o -type f -print0)
  # Files that no package owns, such as generated caches, are skipped.
  printf '%s\n' "${sources[@]}" | sort -u | { xargs -r pacman -Qqo 2>/dev/null || true; } | sort -u |
    while IFS= read -r package; do
      pacman -Q "$package"
      # Some link into /usr/share/doc, which the Arch container leaves out.
      if [[ -d "/usr/share/licenses/$package" ]] &&
        ! cp -rL "/usr/share/licenses/$package" "$APPDIR/share/licenses/" 2>/dev/null; then
        echo "warning: some license files of $package are missing from the build environment" >&2
      fi
      # The standard texts the package names by SPDX identifier, which Arch
      # keeps once in /usr/share/licenses/spdx rather than per package, as glibc's LGPL.
      LC_ALL=C pacman -Qi "$package" | sed -n 's/^Licenses *: //p' | tr -s ' ()' '\n' |
        while IFS= read -r license; do
          if [[ -f "/usr/share/licenses/spdx/$license.txt" ]]; then
            install -Dm644 "/usr/share/licenses/spdx/$license.txt" \
              "$APPDIR/share/licenses/spdx/$license.txt"
          fi
        done
    done >"$APPDIR/share/licenses/bundled-packages.txt"
  echo "licenses: $(wc -l <"$APPDIR/share/licenses/bundled-packages.txt") bundled packages"
}

check_glibc() {
  local elf
  : >"$BUILD_ROOT/glibc-consumers.txt"
  while IFS= read -r -d '' elf; do
    [[ "$(file -b "$elf")" == ELF\ * ]] && printf '%s\n' "$elf" >>"$BUILD_ROOT/glibc-consumers.txt"
  done < <(find "$APPDIR" -type f -print0)
  bash "$HERE/check-glibc-compatibility.sh" "$APPDIR/lib/libc.so.6" <"$BUILD_ROOT/glibc-consumers.txt"
}

write_runtime_file_list() {
  local list="$ASSETS/runtime-files.txt"
  # Packing rewrites the AppDir's top-level entries; the runtime uses the rest.
  (
    cd "$APPDIR"
    find . -mindepth 2 \( -type f -o -type l \) ! -path "./$list" -printf '%y %s %P\n'
  ) | LC_ALL=C sort >"$WORKDIR/runtime-files.txt"
  printf 'end %s\n' "$(wc -l <"$WORKDIR/runtime-files.txt")" >>"$WORKDIR/runtime-files.txt"
  install -m644 "$WORKDIR/runtime-files.txt" "$APPDIR/$list"
}

if [[ "$ARCH" != x86_64 ]]; then
  echo "Only x86_64 AppImages are built." >&2
  exit 1
fi

PYTHON="$(realpath "$(command -v python3)")"
VERSION="$("$PYTHON" -c 'import pathlib, tomllib; print(tomllib.loads(pathlib.Path("'"$REPO_ROOT"'/pyproject.toml").read_text())["project"]["version"])')"
require_python_modules

[[ ! -d "$BUILD_ROOT" ]] || chmod -R u+w "$BUILD_ROOT"
rm -rf "$BUILD_ROOT"
mkdir -p "$WORKDIR" "$APPDIR/bin" "$APPIMAGE_OUT" "$DIST_DIR"
prepare_helpers
build_native
build_wheel
find_desktop_files
install_launcher

export APPDIR
export OUTPATH="$APPIMAGE_OUT"
export DESKTOP="$DESKTOP_SOURCE"
export ICON="$ICON_SOURCE"
export MAIN_BIN=voxmasq
export DEPLOY_PYTHON=1
export DEPLOY_GTK=1
export DEPLOY_GDK=1
export GTK_DIR=gtk-4.0
export DEPLOY_PIPEWIRE=1
export DEPLOY_OPENGL=0
export DEPLOY_VULKAN=0
export ALWAYS_SOFTWARE=0
export VERSION
# No downloads or binary patching beyond the pinned inputs above.
export STRACE_MODE=0 ADD_HOOKS='' GTK_CLASS_FIX=0 OPTIMIZE_LAUNCH=0 PATH_MAPPING=''

# The helpers Voxmasq runs, through locations.tool().
tools=()
for name in pw-record pw-dump wl-copy notify-send; do
  tools+=("$(command -v "$name")") || {
    echo "$name is not installed" >&2
    exit 1
  }
done
"$QUICK_SHARUN" "$PYTHON" "${tools[@]}"

chmod -R u+w "$APPDIR"
# gtk-class-fix names the windows of the programs sharun starts, which have
# none, and announces itself on their stderr.
sed -i '/^gtk-class-fix.so$/d' "$APPDIR/.preload"
sed -i '/^GTK_WINDOW_CLASS=/d' "$APPDIR/.env"
rm -f "$APPDIR/lib/gtk-class-fix.so" "$APPDIR/.gtk-class-fix.c"
remove_hardcoded_path_mapping
ensure_python_command
copy_python_packages
install_native
write_crate_licenses
install_assets
prune_typelibs
bundle_typelib_libraries
bundle_elf_dependencies "$PYTHON_LIB" "$APPDIR/lib" "$APPDIR/bin" "$APPDIR/shared/bin"
check_worker_dependencies
remove_graphics_drivers
write_licenses
check_glibc
rm -f "$APPDIR/AppRun" "$APPDIR/AppRun.sh" "$APPDIR/AppRun.lib"
install -m755 "$HERE/runtime/AppRun" "$APPDIR/AppRun"
chmod -R a+rX "$APPDIR"
write_runtime_file_list

"$QUICK_SHARUN" --make-appimage

produced=("$APPIMAGE_OUT"/*.AppImage)
if [[ ${#produced[@]} -ne 1 || ! -f "${produced[0]}" ]]; then
  echo "expected one AppImage in $APPIMAGE_OUT, found: ${produced[*]}" >&2
  exit 1
fi
# Only this build's AppImage, so verification and CI pick it.
rm -f "$DIST_DIR"/Voxmasq-*-"$ARCH".AppImage
install -Dm755 "${produced[0]}" "$DIST_DIR/Voxmasq-$VERSION-$ARCH.AppImage"
ls -l "$DIST_DIR/Voxmasq-$VERSION-$ARCH.AppImage"
