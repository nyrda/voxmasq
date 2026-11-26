#!/usr/bin/env bash
# Builds and verifies the AppImage in a fresh Arch Linux container with podman
# or docker, as the release workflow does:
#
#   packaging/appimage/build-in-container.sh
#
# The checkout is mounted read-write: the AppImage lands in dist/appimage/, and
# the worker's CMake tree and the overlay's Cargo tree stay in
# build/appimage-native/ for the next run. VOXMASQ_APPIMAGE_NATIVE_DIR names a
# worker and overlay built earlier by scripts/build-native.sh, relative to the
# checkout, to skip their build. VOXMASQ_APPIMAGE_SIGNING_KEY names an update
# public key in the checkout to embed, such as a throwaway one for testing.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
engine=${CONTAINER_ENGINE:-$(command -v podman || command -v docker)}
# Pinned by digest, as .github/workflows/appimage.yml pins it. pacman then
# updates it with packages it checks the signatures of.
image=docker.io/library/archlinux:base-devel@sha256:949ecb1661609ab7e8f6854ba03efd62792e7a796313738e94b040c095c20d91
[[ -n $engine ]] || { echo "podman or docker is required" >&2; exit 1; }

exec "$engine" run --rm --security-opt label=disable \
  --volume "$root:/workspace" --workdir /workspace \
  --env VOXMASQ_APPIMAGE_NATIVE_DIR="${VOXMASQ_APPIMAGE_NATIVE_DIR:-}" \
  --env VOXMASQ_APPIMAGE_SIGNING_KEY="${VOXMASQ_APPIMAGE_SIGNING_KEY:-}" \
  --env VOXMASQ_APPIMAGE_REQUIRE_SIGNING_KEY="${VOXMASQ_APPIMAGE_REQUIRE_SIGNING_KEY:-0}" \
  "$image" \
  bash -c '
    set -euo pipefail
    bash packaging/appimage/get-dependencies.sh
    bash packaging/appimage/make-appimage.sh
    bash packaging/appimage/verify-appimage.sh dist/appimage/Voxmasq-*-x86_64.AppImage
    # The checkout belongs to the user who started the container.
    chown -R "$(stat -c %u:%g /workspace)" build dist
  '
