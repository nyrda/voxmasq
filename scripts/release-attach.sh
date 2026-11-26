#!/usr/bin/env bash
# Attaches files to a tag's GitHub release, creating the release first when no
# other job has. Every release job follows the same rule: the first one to get
# here creates the release with generated notes, the title "Voxmasq VERSION",
# and pre-release versions kept off releases/latest. Every other job uploads to
# it. A file the release has already keeps the published copy, so a rerun
# changes nothing that users or the AUR packages have checked.
#
#   GH_TOKEN=... GITHUB_REPOSITORY=owner/repo scripts/release-attach.sh TAG FILE...
set -euo pipefail

tag=${1:?usage: release-attach.sh TAG FILE...}
shift
repo=${GITHUB_REPOSITORY:?}

flags=()
case $tag in
  *a[0-9]* | *b[0-9]* | *rc[0-9]* | *dev[0-9]*) flags=(--prerelease --latest=false) ;;
esac

if ! gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then
  # Another workflow's release job may create it at the same moment.
  gh release create "$tag" --verify-tag --generate-notes --title "Voxmasq ${tag#v}" \
    "${flags[@]}" --repo "$repo" \
    || gh release view "$tag" --repo "$repo" >/dev/null
fi

published=$(gh release view "$tag" --repo "$repo" --json assets --jq '.assets[].name')
for file in "$@"; do
  name=$(basename "$file")
  if grep -qxF -- "$name" <<<"$published"; then
    echo "$tag has $name already, keeping it"
  else
    gh release upload "$tag" "$file" --repo "$repo"
    echo "Attached $name to $tag"
  fi
done
