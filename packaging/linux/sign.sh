#!/usr/bin/env bash
set -euo pipefail

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export HOME="$work" GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME" "$work/db"
public=$(realpath "$(dirname "$0")/../appimage/assets/update-signing-key.asc")
fingerprint=$(gpg --batch --with-colons --show-keys "$public" | awk -F: '$1=="fpr" && !seen++ {print $10}')
test -n "$fingerprint"
printf '%s\n' "${SIGNING_KEY:?release signing key missing}" | gpg --batch --import
unset SIGNING_KEY
case $1 in
  rpm)
    shift
    rpm --dbpath "$work/db" --import "$public"
    for package in "$@"; do
      rpmsign --define "_gpg_name $fingerprint" --define "__gpg $(command -v gpg)" \
        --define '_gpg_digest_algo sha256' --addsign "$package"
      rpm --dbpath "$work/db" --checksig "$package" | grep -F 'signatures OK'
    done
    ;;
  manifest)
    cd "$2"
    sha256sum voxmasq_*.deb voxmasq-*.rpm >native-sha256sums.txt
    gpg --batch --local-user "$fingerprint" --armor --detach-sign native-sha256sums.txt
    ;;
  *) exit 2 ;;
esac
