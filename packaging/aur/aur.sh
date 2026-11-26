#!/usr/bin/env bash
# Builds, checks, and publishes the AUR packages in packaging/aur. The release
# workflow, .github/workflows/aur.yml, runs these steps, and each also runs by
# hand, see packaging/aur/README.md.
#
#   aur.sh tarball OUT            the checkout as the tag's source archive would be,
#                                 OUT/voxmasq-VERSION.tar.gz, with uncommitted changes
#   aur.sh build TARBALL OUT [MAKEPKG_ARGS...]
#                                 on Arch, as a user: build voxmasq from TARBALL,
#                                 make the release assets from it, build voxmasq-bin
#                                 from those, and run namcap. OUT gets the assets,
#                                 both packages, and namcap's reports
#   aur.sh container build SRC OUT
#                                 in an Arch container, as root: install the
#                                 dependencies, run `build` on OUT/voxmasq-VERSION.tar.gz
#                                 as a user, then install each package in turn and try it
#   aur.sh container tree SRC OUT [LOCAL]
#                                 run `tree` in an Arch container
#   aur.sh tree OUT [LOCAL]       the files to publish, OUT/PKG/PKGBUILD and .SRCINFO,
#                                 with the checksums of the release's downloads, or of
#                                 the files of the same name in LOCAL. OUT/push lists
#                                 the packages whose AUR version is older, with the
#                                 AUR commit it saw
#   aur.sh push OUT               commit and push each package OUT/push lists, over
#                                 SSH, unless the AUR has moved on from that commit,
#                                 skipping one the AUR has already
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../.." && pwd)
packages=(voxmasq voxmasq-bin)
aur=${AUR_URL:-ssh://aur@aur.archlinux.org}
aur_read=${AUR_READ_URL:-https://aur.archlinux.org}

step() { printf '\n== %s\n' "$*"; }

# makepkg in DIRECTORY, with its sources, build, and package there whatever
# makepkg.conf says, so nothing comes from or goes to a shared cache.
makepkg_in() {
  local directory=$1
  shift
  (cd "$directory" && BUILDDIR=$(dirname "$directory") SRCDEST=$directory PKGDEST=$directory \
    SRCPKGDEST=$directory "$@")
}
die() { echo "aur.sh: $*" >&2; exit 1; }

version() {
  sed -n 's/^version = "\(.*\)"$/\1/p' "$root/pyproject.toml"
}

# One PKGBUILD variable, as makepkg reads it.
field() {
  # shellcheck disable=SC1090
  (source "$1" && eval "printf '%s\n' \"\${$2[@]}\"")
}

stage() {
  local package=$1 directory=$2
  rm -rf "$directory"
  mkdir -p "$directory"
  cp "$here/$package/PKGBUILD" "$directory/"
}

tarball() {
  local out=$1 name
  name=voxmasq-$(version)
  mkdir -p "$out"
  # Tracked and new files, as `git archive` of a commit with them would hold.
  (cd "$root" && git ls-files --cached --others --exclude-standard -z \
    | while IFS= read -r -d '' file; do [[ -e $file ]] && printf '%s\0' "$file"; done \
    | tar --null -T - --sort=name --owner=0 --group=0 --numeric-owner \
      --transform "s|^|$name/|" -czf "$out/$name.tar.gz")
  echo "$out/$name.tar.gz"
}

namcap_check() {
  local report=$1
  shift
  namcap "$@" | tee "$report"
  # Keymasq comes from the AUR, so a container without it cannot resolve it.
  if grep ' E: ' "$report" | grep -v "keymasq"; then
    die "namcap reports errors, see $report"
  fi
}

build() {
  local tarball out ver work
  tarball=$(realpath "$1")
  out=$(realpath -m "$2")
  shift 2
  ver=$(version)
  [[ $(basename "$tarball") == "voxmasq-$ver.tar.gz" ]] \
    || die "$tarball is not voxmasq-$ver.tar.gz"
  work=$out/work
  mkdir -p "$out"

  step "Build voxmasq from $tarball"
  stage voxmasq "$work/voxmasq"
  # makepkg takes a source file of the same name from beside the PKGBUILD.
  cp "$tarball" "$work/voxmasq/"
  local start=$SECONDS
  makepkg_in "$work/voxmasq" updpkgsums
  makepkg_in "$work/voxmasq" makepkg --force --noconfirm "$@"
  echo "Built voxmasq in $((SECONDS - start)) s"

  step "Make the release assets from it"
  local built=$work/voxmasq/pkg/voxmasq native=voxmasq-native-$ver-x86_64
  local wheel=voxmasq-$ver-py3-none-any.whl
  cp "$work/voxmasq/src/dist/$wheel" "$out/"
  rm -rf "${work:?}/$native"
  mkdir -p "$work/$native/lib"
  cp -a "$built/usr/lib/voxmasq" "$built/usr/lib/systemd" "$work/$native/lib/"
  cp -a "$built/usr/share/licenses/voxmasq" "$work/$native/licenses"
  tar -C "$work" --sort=name --owner=0 --group=0 --numeric-owner \
    --mtime="@${SOURCE_DATE_EPOCH:-$(date +%s)}" -cf - "$native" \
    | zstd -q -19 -T0 >"$out/$native.tar.zst"
  tar -tf "$out/$native.tar.zst" | grep -x "$native/lib/voxmasq/qwen-live-worker" >/dev/null \
    || die "the native tarball has no worker"

  step "Build voxmasq-bin from the assets"
  stage voxmasq-bin "$work/voxmasq-bin"
  cp "$out/$wheel" "$out/$native.tar.zst" "$work/voxmasq-bin/"
  start=$SECONDS
  makepkg_in "$work/voxmasq-bin" updpkgsums
  makepkg_in "$work/voxmasq-bin" makepkg --force --noconfirm "$@"
  echo "Built voxmasq-bin in $((SECONDS - start)) s"

  step "namcap"
  local package
  for package in "${packages[@]}"; do
    namcap_check "$out/namcap-$package-PKGBUILD.txt" "$here/$package/PKGBUILD"
    cp "$work/$package/$package-$ver"-*-x86_64.pkg.tar.zst "$out/"
    namcap_check "$out/namcap-$package.txt" "$out/$package-$ver"-*-x86_64.pkg.tar.zst
  done
  ls -l "$out"
}

# Root's part in an Arch container: a user that makepkg runs as, with its own
# copy of these scripts and the version, and its own scratch folder. The
# mounted OUT keeps its owner, so a rootless Podman user can still use it.
builder() {
  local src=$1
  id builder >/dev/null 2>&1 || useradd --create-home builder
  rm -rf /home/builder/src /home/builder/out
  mkdir -p /home/builder/src/packaging /home/builder/out
  cp -r "$src/packaging/aur" /home/builder/src/packaging/
  cp "$src/pyproject.toml" /home/builder/src/
  chown -R builder /home/builder/src /home/builder/out
}

# Copy files to the mounted OUT, owned as OUT is.
export_to() {
  local out=$1 owner file
  shift
  owner=$(stat -c %u:%g "$out")
  for file; do
    cp -a "$file" "$out/"
    chown -R "$owner" "$out/$(basename "$file")"
  done
}

container() {
  local mode=$1 src=$2 out=$3 ver deps scratch=/home/builder/out
  ver=$(version)
  mkdir -p "$out"
  if [[ $mode == tree ]]; then
    pacman -Syu --noconfirm --needed base-devel git pacman-contrib >/dev/null
    builder "$src"
    shift 3
    runuser -u builder -- bash /home/builder/src/packaging/aur/aur.sh tree "$scratch" "$@"
    export_to "$out" "$scratch"/voxmasq "$scratch"/voxmasq-bin "$scratch"/push
    return
  fi

  step "Install the build and runtime dependencies"
  # Every dependency of both packages but Keymasq, which is in the AUR.
  deps=$(for package in "${packages[@]}"; do
    for kind in depends makedepends checkdepends; do
      field "$src/packaging/aur/$package/PKGBUILD" "$kind"
    done
  done | sed 's/[<>=].*//' | grep -vx keymasq | sort -u)
  # shellcheck disable=SC2086
  pacman -Syu --noconfirm --needed base-devel git namcap pacman-contrib zstd $deps >/dev/null
  builder "$src"
  [[ -f $out/voxmasq-$ver.tar.gz ]] || die "no $out/voxmasq-$ver.tar.gz, make it with: aur.sh tarball OUT"
  install -o builder -m 644 "$out/voxmasq-$ver.tar.gz" "$scratch/"
  runuser -u builder -- bash /home/builder/src/packaging/aur/aur.sh build \
    "$scratch/voxmasq-$ver.tar.gz" "$scratch" --nodeps
  export_to "$out" "$scratch"/*.whl "$scratch"/*.tar.zst "$scratch"/namcap-*.txt

  local package output
  for package in "${packages[@]}"; do
    step "Install and try $package"
    pacman -U --noconfirm --nodeps --nodeps "$scratch/$package-$ver"-*-x86_64.pkg.tar.zst >/dev/null
    voxmasq --version
    voxmasq service --help >/dev/null
    grep -qx 'ExecStart=/usr/bin/voxmasq daemon' /usr/lib/systemd/user/voxmasq.service
    grep -qx 'Exec=/usr/bin/voxmasq gui' /usr/share/applications/tools.keymasq.Voxmasq.desktop
    if compgen -G '/usr/lib/libllama*' >/dev/null || compgen -G '/usr/lib/libggml*' >/dev/null; then
      die "$package puts llama.cpp's libraries in /usr/lib"
    fi
    python -c 'from voxmasq import locations
assert locations.qwen_worker() == "/usr/lib/voxmasq/qwen-live-worker", locations.qwen_worker()
assert locations.overlay() == "/usr/lib/voxmasq/voxmasq-overlay", locations.overlay()'
    # Without a GPU the check fails cleanly, after loading the CPU backend.
    output=$(/usr/lib/voxmasq/qwen-live-worker --check-gpu 2>&1) && die "$package found a GPU"
    grep -q '^device 0: CPU' <<<"$output" || die "$package's worker found no CPU backend: $output"
    [[ -s /usr/share/licenses/$package/crates/crates.tsv ]] || die "$package has no crate licenses"
    pacman -R --noconfirm "$package" >/dev/null
  done
}

tree() {
  local out assets ver package
  out=$(realpath -m "$1")
  assets=${2:+$(realpath "$2")}
  ver=$(version)
  rm -f "$out/push"
  for package in "${packages[@]}"; do
    step "$package $ver"
    stage "$package" "$out/$package"
    [[ $(field "$out/$package/PKGBUILD" pkgver) == "$ver" ]] \
      || die "$package's pkgver is not $ver"
    if [[ -n $assets ]]; then
      local source name
      while read -r source; do
        name=${source%%::*}
        [[ $name == "$source" ]] && name=${source##*/}
        if [[ -f $assets/$name ]]; then cp "$assets/$name" "$out/$package/"; fi
      done < <(field "$out/$package/PKGBUILD" source && field "$out/$package/PKGBUILD" source_x86_64)
    fi
    local pinned filled i
    mapfile -t pinned < <(field "$out/$package/PKGBUILD" sha256sums \
      && field "$out/$package/PKGBUILD" sha256sums_x86_64)
    makepkg_in "$out/$package" updpkgsums
    makepkg_in "$out/$package" makepkg --printsrcinfo >"$out/$package/.SRCINFO"
    # Only the checksums left out are filled in. A pinned one must still hold.
    mapfile -t filled < <(field "$out/$package/PKGBUILD" sha256sums \
      && field "$out/$package/PKGBUILD" sha256sums_x86_64)
    for i in "${!pinned[@]}"; do
      [[ ${pinned[i]} == SKIP || ${pinned[i]} == "${filled[i]}" ]] \
        || die "$package: a download does not match its pinned checksum ${pinned[i]}"
    done
    # Only the files the AUR gets.
    find "$out/$package" -mindepth 1 ! -name PKGBUILD ! -name .SRCINFO -delete
    grep -q "SKIP" "$out/$package/.SRCINFO" && die "$package has a checksum left out"
    cat "$out/$package/.SRCINFO"

    # The AUR's current version and commit, if the package exists there.
    local current="" commit
    rm -rf "$out/current-$package"
    # A package the AUR does not have clones as an empty repository.
    git -c init.defaultBranch=master clone --quiet --depth 1 "$aur_read/$package.git" "$out/current-$package" \
      || die "cannot read $package from $aur_read"
    commit=$(git -C "$out/current-$package" rev-parse -q --verify HEAD || echo none)
    if [[ -f $out/current-$package/.SRCINFO ]]; then
      current=$(sed -n 's/^\tpkgver = //p' "$out/current-$package/.SRCINFO")-$(
        sed -n 's/^\tpkgrel = //p' "$out/current-$package/.SRCINFO")
    fi
    rm -rf "$out/current-$package"
    local ours
    ours=$ver-$(field "$out/$package/PKGBUILD" pkgrel)
    if [[ -z $current ]] || (($(vercmp "$ours" "$current") > 0)); then
      echo "$package: publish $ours over ${current:-nothing}"
      # push refuses if the AUR has moved on from this commit since.
      echo "$package $commit" >>"$out/push"
    else
      echo "$package: the AUR has $current, keep it"
    fi
  done
  touch "$out/push"
}

push() {
  local out package commit work
  out=$(realpath "$1")
  work=$(mktemp -d)
  trap 'rm -rf "$work"' RETURN
  local seen
  while read -r package commit; do
    [[ -n $package ]] || continue
    step "Push $package"
    git -c init.defaultBranch=master clone --quiet "$aur/$package.git" "$work/$package"
    seen=$(git -C "$work/$package" rev-parse -q --verify HEAD || echo none)
    [[ $seen == "$commit" ]] \
      || die "$package changed on the AUR since aur.sh tree saw it at $commit, run tree again"
    cp "$out/$package/PKGBUILD" "$out/$package/.SRCINFO" "$work/$package/"
    (
      cd "$work/$package"
      git add PKGBUILD .SRCINFO
      if git diff --cached --quiet; then
        echo "$package: the AUR has these files already"
        exit 0
      fi
      ver=$(sed -n 's/^\tpkgver = //p' .SRCINFO)-$(sed -n 's/^\tpkgrel = //p' .SRCINFO)
      git -c user.name="${AUR_GIT_NAME:-nyrda}" -c user.email="${AUR_GIT_EMAIL:-nyrda@keymasq.tools}" \
        commit --quiet -m "Update to $ver"
      git push --quiet origin HEAD:master
      echo "$package: pushed $ver"
    )
  done <"$out/push"
}

command=${1:-}
shift || true
case $command in
  tarball) [[ $# == 1 ]] || die "usage: aur.sh tarball OUT"; tarball "$@" ;;
  build) [[ $# -ge 2 ]] || die "usage: aur.sh build TARBALL OUT [MAKEPKG_ARGS...]"; build "$@" ;;
  container)
    [[ $# -ge 3 && ($1 == build || $1 == tree) ]] || die "usage: aur.sh container build|tree SRC OUT [LOCAL]"
    container "$@"
    ;;
  tree) [[ $# -ge 1 ]] || die "usage: aur.sh tree OUT [LOCAL]"; tree "$@" ;;
  push) [[ $# == 1 ]] || die "usage: aur.sh push OUT"; push "$@" ;;
  *) die "usage: aur.sh tarball|build|container|tree|push ..., see the top of $0" ;;
esac
