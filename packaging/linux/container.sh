#!/usr/bin/env bash
set -euo pipefail

cd /src
source /etc/os-release
export DEBIAN_FRONTEND=noninteractive
case "$1:$ID" in
  build:debian)
    apt-get update
    apt-get install -y --no-install-recommends build-essential debhelper dh-python \
      cmake ninja-build cargo-web rustc-web glslc spirv-headers libvulkan-dev \
      python3-build python3-installer python3-setuptools python3-wheel
    exec bash packaging/linux/package.sh deb /out
    ;;
  build:fedora)
    dnf -y install rpm-build tar gzip gcc-c++ cmake ninja-build rust cargo \
      vulkan-loader-devel vulkan-headers glslc spirv-headers-devel patch \
      python3-devel python3-build python3-installer python3-setuptools python3-wheel
    exec bash packaging/linux/package.sh rpm /out
    ;;
  build:opensuse-leap)
    zypper -n install --no-recommends rpm-build tar gzip gcc-c++ cmake ninja rust cargo \
      vulkan-devel vulkan-headers shaderc spirv-headers patch python3 python3-build \
      python3-installer python3-setuptools python3-wheel
    exec bash packaging/linux/package.sh rpm /out
    ;;
  test:*) ;;
  *) exit 2 ;;
esac

key=/src/packaging/appimage/assets/update-signing-key.asc
repo=https://repo.keymasq.tools
case $ID in
  debian|ubuntu)
    apt-get update
    apt-get install -y --no-install-recommends ca-certificates
    echo "deb [signed-by=$key arch=amd64,all] $repo/debian stable main" \
      >/etc/apt/sources.list.d/keymasq.list
    apt-get update --error-on=any
    apt-get install -y --no-install-recommends /out/voxmasq_*_amd64.deb
    ;;
  fedora)
    rpm --import "$key"
    cat >/etc/yum.repos.d/keymasq.repo <<EOF
[keymasq]
name=Keymasq
baseurl=$repo/fedora/$VERSION_ID
gpgcheck=1
repo_gpgcheck=1
gpgkey=file://$key
EOF
    dnf -y --setopt=install_weak_deps=False install /out/voxmasq-*.fc"$VERSION_ID".x86_64.rpm
    ;;
  opensuse-leap|opensuse-tumbleweed)
    if [[ $ID == opensuse-tumbleweed ]]; then
      zypper -n dist-upgrade --no-recommends
    else
      cache=$(mktemp -d)
      for _ in 1 2 3; do
        if zypper -n --pkg-cache-dir "$cache" --plus-repo https://download.opensuse.org/tumbleweed/repo/oss/ \
          download python313-dbus_next; then
          break
        fi
        sleep 20
      done
      dbus=("$cache"/*/noarch/python313-dbus_next-*.noarch.rpm)
      test "${#dbus[@]}" = 1
      rpm -K "${dbus[0]}" | grep -F 'signatures OK'
      zypper -n install --no-recommends "${dbus[0]}"
      rm -rf "$cache"
    fi
    rpm --import "$key"
    zypper -n addrepo --gpgcheck "$repo/opensuse" keymasq
    zypper -n install --no-recommends --allow-unsigned-rpm inter-fonts /out/voxmasq-*.opensuse.x86_64.rpm
    ;;
  *) exit 2 ;;
esac

cd /
HOME=$(mktemp -d)
export HOME
for program in keymasq pw-record notify-send wl-copy; do
  command -v "$program"
done
voxmasq --version
voxmasq gui --help
voxmasq model list --json
python3 - <<'PY'
import voxmasq.gui.window
from voxmasq import locations
from gi.repository import Adw
from websockets.asyncio.client import connect

assert (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 7)
assert locations.qwen_worker() == "/usr/lib/voxmasq/qwen-live-worker"
assert locations.overlay() == "/usr/lib/voxmasq/voxmasq-overlay"
assert locations.default_backend() == "qwen-local"
PY
grep -Fx 'ExecStart=/usr/bin/voxmasq daemon' /usr/lib/systemd/user/voxmasq.service
grep -Fx 'Exec=/usr/bin/voxmasq gui' /usr/share/applications/tools.keymasq.Voxmasq.desktop
test -s /usr/share/metainfo/tools.keymasq.Voxmasq.metainfo.xml
test -s /usr/share/icons/hicolor/scalable/apps/tools.keymasq.Voxmasq.svg
notices=/usr/share/doc/voxmasq/crates/crates.tsv
case $ID in
  debian|ubuntu) dpkg-deb --fsys-tarfile /out/voxmasq_*_amd64.deb | tar -tf - | grep -Fx ".$notices" ;;
  *) rpm -ql voxmasq | grep -Fx "$notices" ;;
esac
cd /usr/lib/voxmasq
test -s libggml-vulkan.so
test -s libggml-cpu-x64.so
for file in qwen-live-worker *.so*; do
  libraries=$(ldd "./$file")
  if grep -E 'not found|lib(ggml|mtmd|llama).* => ' <<<"$libraries" | grep -v ' => /usr/lib/voxmasq/'; then
    exit 1
  fi
done
./voxmasq-overlay --render "$HOME/overlay.png"
test -s "$HOME/overlay.png"
./qwen-live-worker --check-gpu 2>"$HOME/devices" || grep -F 'No supported GPU' "$HOME/devices"
grep -F 'CPU' "$HOME/devices"
case $ID in
  debian|ubuntu) apt-get remove -y voxmasq ;;
  fedora) dnf -y remove --no-autoremove voxmasq ;;
  opensuse-leap|opensuse-tumbleweed) zypper -n remove voxmasq ;;
esac
test ! -e /usr/bin/voxmasq
test ! -e /usr/lib/systemd/user/voxmasq.service
test ! -e /usr/lib/voxmasq/qwen-live-worker
