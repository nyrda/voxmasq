#!/usr/bin/env bash
# Checks that the bundled libc defines every GLIBC_ symbol version that the
# AppImage's ELF files need, and prints the newest one they need:
#
#   check-glibc-compatibility.sh AppDir/lib/libc.so.6 < list-of-elf-files
#
# Every bundled program runs on the bundled loader and libc, so the host's
# glibc version does not matter. A file needing more than the bundled libc
# offers came from a mismatched build environment and would fail to load.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "usage: $0 <libc.so.6> < ELF files" >&2
  exit 2
fi
libc="$1"

versions() {
  # Version needs or definitions, as section headers name them in readelf.
  LC_ALL=C readelf --wide --version-info "$2" | awk -v section="$1" '
    /^Version (needs|definition) section/ { inside = index($0, section) > 0; next }
    inside {
      for (field = 1; field < NF; field++)
        if ($field == "Name:" && $(field + 1) ~ /^GLIBC_[0-9]/) print $(field + 1)
    }'
}

provided="$(versions "definition" "$libc" | sort -u)"
[[ -n "$provided" ]] || {
  echo "no GLIBC symbol versions defined in $libc" >&2
  exit 1
}

required_file="$(mktemp)"
trap 'rm -f "$required_file"' EXIT
failed=0
count=0
while IFS= read -r consumer; do
  count=$((count + 1))
  needed="$(versions "needs" "$consumer" | sort -u)"
  [[ -n "$needed" ]] || continue
  printf '%s\n' "$needed" >>"$required_file"
  missing="$(comm -23 <(printf '%s\n' "$needed") <(printf '%s\n' "$provided"))"
  if [[ -n "$missing" ]]; then
    echo "$consumer needs glibc symbol versions the bundled libc lacks: $(tr '\n' ' ' <<<"$missing")" >&2
    failed=1
  fi
done
[[ "$failed" == 0 ]] || exit 1

newest() { sed 's/^GLIBC_//' | sort -t. -k1,1n -k2,2n -k3,3n | tail -n 1; }
echo "glibc: the bundled libc provides up to $(newest <<<"$provided"), and $count ELF files need at most $(sort -u "$required_file" | newest)"
