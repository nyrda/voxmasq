#!/usr/bin/env bash
set -euo pipefail

export CARGO_NET_OFFLINE=true
export CARGO_TARGET_DIR="$PWD/build/overlay"
manifest=native/overlay/Cargo.toml
if [[ $1 == build ]]; then
  cmake -S native/qwen -B build/worker -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
    -DLLAMA_CPP_ARCHIVE="$PWD/llama.tar.gz" -DGGML_NATIVE=OFF -DGGML_VULKAN=ON
  cmake --build build/worker
  cargo build --manifest-path "$manifest" --release --frozen
  # Fedora finds python3 through /usr/sbin first, and the entry script would then require that path.
  /usr/bin/python3 -m build --wheel --no-isolation
  exit
fi

[[ $1 == install ]]
dest=$(realpath -m "${2:?missing package root}")
DESTDIR="$dest" cmake --install build/worker --component worker
install -Dm755 "$CARGO_TARGET_DIR/release/voxmasq-overlay" -t "$dest/usr/lib/voxmasq"
/usr/bin/python3 -m installer --no-compile-bytecode --prefix=/usr --destdir="$dest" dist/*.whl
sed 's|@executable@|/usr/bin/voxmasq|' packaging/systemd/voxmasq.service \
  | install -Dm644 /dev/stdin "$dest/usr/lib/systemd/user/voxmasq.service"
sed -i 's|^Exec=voxmasq |Exec=/usr/bin/voxmasq |' \
  "$dest/usr/share/applications/tools.keymasq.Voxmasq.desktop"

licenses="$dest/usr/share/doc/voxmasq"
install -Dm644 LICENSE THIRD_PARTY.md native/LICENSE.qwen-asr native/LICENSE.model -t "$licenses"
llama=build/worker/_deps/llama_cpp-src
(cd "$llama" && find LICENSE licenses vendor -type f -iname 'LICENSE*' \
  -exec install -Dm644 {} "$licenses/llama.cpp/{}" \;)
for header in miniaudio/miniaudio.h stb/stb_image.h; do
  sed -n '/^This software is available/,$p' "$llama/vendor/$header" \
    | install -Dm644 /dev/stdin "$licenses/llama.cpp/vendor/${header%%/*}/LICENSE"
done
sed -n '1,/unlicense\.org/p' "$llama/vendor/sheredom/subprocess.h" \
  | install -Dm644 /dev/stdin "$licenses/llama.cpp/vendor/sheredom/LICENSE"
cargo metadata --manifest-path "$manifest" --format-version 1 --frozen \
  --filter-platform "$(rustc -vV | sed -n 's/^host: //p')" \
  | python3 packaging/aur/crate-licenses.py "$licenses/crates"
