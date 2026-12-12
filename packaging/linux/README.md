# DEB and RPM releases

[Installation](../../docs/packages.md) covers the user steps. The build targets
x86_64. The Debian 13 build also runs on Ubuntu 26.04. The openSUSE Leap 16.0
build also runs on Tumbleweed. Fedora 43, 44 and 45 each build their own RPM.
Bazzite uses the RPM for its Fedora base. Test layering on a disposable
Bazzite deployment.

## Reproduce the builds

Run at the repository root with Podman, GNU tar, curl and jq. Cargo vendors
the overlay dependencies from Cargo.lock. The script checks the llama.cpp
archive against the CMake pin. Neither compilation nor the COPR rebuild
needs network access. The containers fetch distribution packages before
building, and install tests fetch Keymasq from its signed repository.

```bash
set -e
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
nix develop -c packaging/linux/source.sh
run_container() {
  podman run --rm --security-opt label=disable \
    -v "$PWD:/src:ro" -v "$PWD/dist/distro:/out" -e SOURCE_DATE_EPOCH \
    "$1" bash /src/packaging/linux/container.sh "$2"
}
for image in docker.io/library/debian:trixie registry.fedoraproject.org/fedora:{43,44,45} docker.io/opensuse/leap:16.0; do
  run_container "$image" build
  run_container "$image" test
done
run_container docker.io/library/ubuntu:26.04 test
run_container docker.io/opensuse/tumbleweed:latest test
```

Use an empty output directory when changing versions. The build takes its
version from `pyproject.toml`. Debian uses `cargo-web` and `rustc-web` because
the overlay requires Rust 1.88 or newer. Keep the vendor directory intact.
Cargo verifies files such as `Cargo.toml.orig` that `dh_clean` normally deletes.
Pass `--no-ext-rename` to `dh_python3` so it preserves the filenames of
the CPU and Vulkan modules the worker loads at runtime.
Private llama.cpp libraries have an `$ORIGIN` runpath. They must not satisfy
other packages' dependencies or require a system llama.cpp.

Run the test phase in a **fresh** container. It uses the actual DEB or RPM
and verifies that the package manager installs Keymasq, the Python and GTK
dependencies, and the host utilities. It imports the GUI without a display,
renders the overlay, checks native library resolution and CPU backend loading,
then removes Voxmasq. No desktop service, credentials, model or GPU is needed.

## Release jobs

[Native packages](../../.github/workflows/native-packages.yml) builds and tests
on packaging pull requests, manual runs and `v*` tag pushes. Only pushed tags
matching the project version may enter the protected `release` environment.
Use the same `VOXMASQ_RELEASE_SIGNING_KEY` as the AppImage. The release job
signs the binary RPMs and the Fedora 44 source RPM, then publishes them and
the DEB with `native-sha256sums.txt` and its detached signature. It verifies
the files downloaded from the release against the checked-in public key.
Reruns keep uploaded files. If a partial release mixes builds and fails
verification, don't import it. Restore the original matching artifacts or
make a new release.

For stable tags only, set the repository variable `ENABLE_COPR_PUBLISH=true`,
`COPR_OWNER=nyrda` and the release secret `COPR_CONFIG` to an authorized COPR
client configuration to submit the self-contained SRPM to `nyrda/keymasq`.
Enable the Fedora x86_64 chroots there. No COPR credentials are needed to
build, test or attach the packages.

## Publish to the shared repository

The private [keymasq-repo publisher](https://github.com/nyrda/keymasq-repo)
maintains one signed repository for Keymasq and Voxmasq. It reads the
release through GitHub, so this repository must be public, or the publisher
needs a token that can read its releases.

1. In the Voxmasq release environment, set `REPO_DISPATCH_TOKEN` to a
   fine-grained token with Actions read and write access scoped to
   `nyrda/keymasq-repo`. Keep the server upload token in the publisher.
2. Set the repository variable `ENABLE_REPO_PUBLISH=true`. On stable
   tag pushes the `publish-repos` job waits for the verified GitHub release,
   dispatches `publish.yml` on the publisher's master branch with the
   project and tag, and waits for that exact run to succeed.
3. If publication fails, inspect the linked run. Retry the failed job or
   dispatch the same project and tag manually from the publisher. Existing
   files must have identical checksums. A changed package needs a new version.

The publisher checks the signed manifest for the DEB, the openSUSE RPM,
one binary RPM per Fedora release and exactly one Fedora source RPM. It
takes the Fedora releases from the manifest, so the build matrix can change
here alone. Any other DEB or RPM in the release fails the import. The
source RPM goes to COPR separately. Pull requests, manual Voxmasq builds
and prereleases never dispatch.
