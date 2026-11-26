# AUR packages

Two packages install the same files on Arch Linux:

| Package | Built from |
| --- | --- |
| `voxmasq` | The tag's source archive, `https://github.com/nyrda/voxmasq/archive/refs/tags/vVERSION.tar.gz`, and the llama.cpp archive pinned in `native/llama.cpp/source.json` |
| `voxmasq-bin` | Two assets of the tag's GitHub release, built with `voxmasq/PKGBUILD` in an Arch container |

Both install the Python package into the system's Python, the worker with its
llama.cpp libraries and ggml backends and the overlay into `/usr/lib/voxmasq`,
the user unit as `/usr/lib/systemd/user/voxmasq.service`, the desktop entry,
AppStream data, and icons, and the licenses in
`/usr/share/licenses/PKGNAME`: Voxmasq's, llama.cpp's and those of the code
it vendors, the model license notes, the Rust standard library's copyright
report, and one folder per Rust crate with `crates/crates.tsv` listing them
all. The unit and the desktop entry run
`/usr/bin/voxmasq`. Neither package ships Inter's font file. The overlay finds
`inter-font` through fontconfig.

## Release assets

The AUR workflow, `.github/workflows/aur.yml`, attaches these to the release
of each `v*` tag:

| Asset | Contents |
| --- | --- |
| `voxmasq-VERSION-py3-none-any.whl` | The pure-Python wheel. `voxmasq-bin` installs it with `python -m installer` in `package()`, so it lands in the Python of the machine that builds the package |
| `voxmasq-native-VERSION-x86_64.tar.zst` | `lib/voxmasq` and `lib/systemd/user/voxmasq.service`, for `/usr`, and `licenses` |

Both come from building `voxmasq/PKGBUILD`: the wheel from its `build()`, and
the tarball from its stripped package files. `voxmasq-bin` is then built from
them and checked like the source package.

## The files

- `voxmasq/PKGBUILD`, `voxmasq-bin/PKGBUILD`: the packages. Their `pkgver`
  follows `pyproject.toml` and their dependencies match, which
  `tests/test_aur.py` checks along with the llama.cpp pin. The checksums the
  release decides are `SKIP` here, and publishing fills them in.
- `crate-licenses.py`: copies the overlay's crate licenses, from
  `cargo metadata`, in `voxmasq/PKGBUILD`'s `package()`.
- `aur.sh`: every step the workflow runs, also for running by hand. Its header
  lists the commands.

## Build and test locally

makepkg uses a source file it finds beside the PKGBUILD instead of
downloading it, so local builds need no tag or release. `aur.sh` keeps each
package's sources, build, and package in its own folder, whatever
`makepkg.conf` sets. On Arch, as a user
with sudo:

```sh
packaging/aur/aur.sh tarball /tmp/aur
packaging/aur/aur.sh build /tmp/aur/voxmasq-0.1.0.tar.gz /tmp/aur --syncdeps --rmdeps
```

`tarball` packs the checkout, uncommitted changes included, as the tag's
archive would hold it. `build` builds `voxmasq` from it, makes the two release
assets, builds `voxmasq-bin` from those, and runs namcap on both. `/tmp/aur`
then holds the assets and both packages for `sudo pacman -U`, one at a time,
since they conflict.

Without Arch, run the same build in a container, as the workflow does. It
installs both packages in turn and tries them, and copies the assets, both
packages, and namcap's reports to `/tmp/aur` with that folder's owner:

```sh
packaging/aur/aur.sh tarball /tmp/aur
podman run --rm --volume "$PWD:/src:ro" --volume /tmp/aur:/out \
  docker.io/library/archlinux:base-devel \
  bash /src/packaging/aur/aur.sh container build /src /out
```

`aur.sh tree /tmp/aur-tree /tmp/aur` writes the files that would be
published, with the checksums of the local tarball and assets in `/tmp/aur`,
and lists in `/tmp/aur-tree/push` the packages whose AUR version is older,
with the AUR commit it saw. It fills in only the `SKIP` checksums and stops
when a download does not match a pinned one, such as llama.cpp's.
`AUR_READ_URL` and `AUR_URL` replace the AUR's HTTPS and SSH addresses, so
pointing both at a folder of bare repositories, such as
`file:///tmp/fake-aur` with `voxmasq.git` and `voxmasq-bin.git`, tries
`tree` and `push` without the AUR.

## Publishing

A pushed `v*` tag runs the workflow:

1. `build` checks that the tag matches the version in `pyproject.toml`, then
   builds and checks both packages in an Arch container.
2. `release` attaches the two assets to the tag's release with
   `scripts/release-attach.sh`. The first release job of any workflow creates
   the release, with generated notes and the title `Voxmasq VERSION`, and
   every other one uploads to it once it is no longer a draft. An asset the
   release has already is kept, so a rerun never replaces what the published
   checksums cover, and an upload that did not finish is replaced.
3. `aur` writes each PKGBUILD with the checksums of the tag's source archive
   and the release's assets as downloaded, generates `.SRCINFO` with
   `makepkg --printsrcinfo`, and pushes both to the AUR over SSH. A package
   whose AUR version is the same or newer is left alone, so a rerun pushes
   nothing. Pre-release tags, such as `v0.2.0rc1`, get a release but no AUR
   update.

Pull requests that change `packaging/aur/`, the workflow, or the release
script run `build` only. They never publish.

### Setup

1. Create the `release` environment in the repository's settings, limited to
   `v*` tags. The AppImage workflow signs its releases in the same
   environment.
2. Create an AUR account for publishing, and add an SSH key's public half to
   it, see [AUR submission guidelines](https://wiki.archlinux.org/title/AUR_submission_guidelines).
3. Add the private half to the `release` environment as the secret
   `AUR_SSH_PRIVATE_KEY`. Without it the `aur` job skips publishing with a
   notice, and the release still gets its assets.

The first push creates both packages on the AUR. The workflow pins the AUR's
Ed25519 host key, `SHA256:RFzBCUItH9LZS0cKB5UE6ceAYhBD5C8GeOBip8Z11+4`, as
published on the [AUR's home page](https://aur.archlinux.org).

### A new release

Change the version in `pyproject.toml`, `voxmasq/__init__.py`,
`CHANGELOG.md`, and both PKGBUILDs, with `pkgrel=1`, then push the tag.

### A packaging fix between releases

Raise `pkgrel` in the PKGBUILD that changed and merge it. Then publish it by
hand with an SSH key the AUR accepts:

```sh
podman run --rm --volume "$PWD:/src:ro" --volume /tmp/aur-tree:/out \
  docker.io/library/archlinux:base-devel \
  bash /src/packaging/aur/aur.sh container tree /src /out
packaging/aur/aur.sh push /tmp/aur-tree
```

`tree` downloads the released files, and `push` sends only packages whose
version is newer than the AUR's. `push` stops when the AUR has a commit that
`tree` did not see, so run `tree` again then.
