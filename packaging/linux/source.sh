#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
out=$(realpath -m "${1:-dist/distro}")
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml)
name=voxmasq-$version
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$out" "$work/$name/.cargo"
tar --exclude=target --exclude=__pycache__ --exclude='*.pyc' -cf - \
  LICENSE README.md THIRD_PARTY.md pyproject.toml voxmasq native \
  packaging/{desktop,systemd,linux,debian,rpm,aur/crate-licenses.py} \
  | tar -xf - -C "$work/$name"
cd "$work/$name"
curl -fLSs --retry 3 "$(jq -er .url native/llama.cpp/source.json)" -o llama.tar.gz
echo "$(jq -er .sha256 native/llama.cpp/source.json)  llama.tar.gz" | sha256sum -c -
cargo vendor --locked --versioned-dirs --manifest-path native/overlay/Cargo.toml vendor \
  >.cargo/config.toml
tar -C "$work" --sort=name --mtime="@${SOURCE_DATE_EPOCH:-0}" \
  --owner=0 --group=0 --numeric-owner -czf "$out/$name.tar.gz" "$name"
