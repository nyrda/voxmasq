#!/usr/bin/env bash
# Builds Voxmasq's native programs without Nix and installs them into
# PREFIX/lib/voxmasq, as a distribution package or the AppImage ships them:
#
#   scripts/build-native.sh PREFIX [BUILD_DIR]
#
# - the Qwen worker, with CMake from the llama.cpp archive pinned in
#   native/llama.cpp/source.json, with the Vulkan backend and the baseline and
#   AVX2 CPU backends
# - the overlay, with Cargo from its lock file, offline after fetching the
#   crates it names with their checksums
#
# BUILD_DIR, build/native-build by default, keeps the CMake tree in worker/
# and Cargo's in overlay/ for incremental rebuilds. scripts/check-arch.sh and
# the AppImage build both use this script. The Vulkan shaders take most of the
# time, so CI caches PREFIX keyed on native/.
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "usage: $0 PREFIX [BUILD_DIR]" >&2
  exit 2
fi

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
prefix="$(realpath -m "$1")"
build="$(realpath -m "${2:-$root/build/native-build}")"

echo "== The worker, with CMake from the pinned llama.cpp"
cmake -S "$root/native/qwen" -B "$build/worker" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX="$prefix" \
  -DGGML_NATIVE=OFF \
  -DGGML_VULKAN=ON
cmake --build "$build/worker"
cmake --install "$build/worker" --component worker --prefix "$prefix"

echo "== The overlay, with Cargo from its lock file"
export CARGO_TARGET_DIR="$build/overlay"
(
  cd "$root/native/overlay"
  cargo fetch --locked
  CARGO_NET_OFFLINE=true cargo build --release --frozen
)
install -Dm755 "$CARGO_TARGET_DIR/release/voxmasq-overlay" -t "$prefix/lib/voxmasq"
ls -l "$prefix/lib/voxmasq"
