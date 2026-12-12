#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/../.." && pwd)
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$root/pyproject.toml")
out=$(realpath "${2:?usage: package.sh deb|rpm OUT}")
archive="$out/voxmasq-$version.tar.gz"
test -s "$archive"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
case $1 in
  deb)
    tar -xzf "$archive"
    cd "voxmasq-$version"
    cp -r packaging/debian debian
    cp LICENSE debian/copyright
    cat >debian/changelog <<EOF
voxmasq ($version-1) stable; urgency=medium

  * Voxmasq $version.

 -- nyrda <nyrda@keymasq.tools>  $(date -Ru -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}")
EOF
    dpkg-buildpackage -B -us -uc
    cp ../voxmasq_*_amd64.deb "$out/"
    ;;
  rpm)
    mkdir -p SOURCES
    cp "$archive" SOURCES/
    sed "s/@VERSION@/$version/g" "$root/packaging/rpm/voxmasq.spec.in" >voxmasq.spec
    args=(--define "_topdir $work")
    if [[ -n $(rpm --eval '%{?suse_version}') ]]; then
      args+=(--define 'dist .opensuse')
    fi
    rpmbuild "${args[@]}" -ba voxmasq.spec
    cp RPMS/x86_64/voxmasq-[0-9]*.rpm "$out/"
    cp SRPMS/*.src.rpm "$out/"
    ;;
  *) exit 2 ;;
esac
