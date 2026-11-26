#!/usr/bin/env bash
# Installs what the AppImage build needs in an Arch Linux container: the
# worker's and the overlay's build tools, and the Python runtime, GTK 4,
# libadwaita, fontconfig, and helper programs that the AppImage bundles from
# this environment.
set -euo pipefail

pacman -Syu --noconfirm --needed \
  base-devel \
  ca-certificates \
  appstream \
  cmake \
  curl \
  desktop-file-utils \
  file \
  fontconfig \
  git \
  gobject-introspection \
  gtk4 \
  hicolor-icon-theme \
  libadwaita \
  libarchive \
  libnotify \
  ninja \
  patchelf \
  pipewire \
  pipewire-audio \
  python \
  python-build \
  python-gobject \
  python-installer \
  python-setuptools \
  python-tomlkit \
  python-websockets \
  python-wheel \
  rsync \
  rust \
  shaderc \
  spirv-headers \
  vulkan-headers \
  vulkan-icd-loader \
  wl-clipboard
