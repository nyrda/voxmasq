# Native Linux packages

Voxmasq packages for x86_64 include the Vulkan and CPU worker, the overlay,
the settings app and a systemd user unit. They depend on Keymasq 0.20.0 or
newer. On [Arch Linux](#arch-linux), use the AUR. For DEB and RPM packages,
add the Keymasq repository first so your package manager can resolve it.
Don't mix a Keymasq AppImage installation with its native packages. See
[switching installations](https://github.com/nyrda/keymasq/blob/master/docs/install.md#switching-between-the-appimage-and-a-native-package).

Keymasq and Voxmasq use the same repository entry, and the commands below
install Voxmasq from it. To install a package you downloaded from a
[Voxmasq release](https://github.com/nyrda/voxmasq/releases) instead,
[verify it](#verify-a-download) and pass its path to the same command, for
example `sudo apt install ./voxmasq_*_amd64.deb`. Run that in a directory
with just one matching version.
For systems without Python 3.13 and libadwaita 1.7, including Ubuntu 24.04,
use the [Voxmasq AppImage](../README.md#appimage) with a compatible installation
of Keymasq.

## Verify a download

Packages from the repository are verified by your package manager. For a
package from a release, download `native-sha256sums.txt` and
`native-sha256sums.txt.asc` from the same release as the package. Run these
commands in a directory containing only those two files and the one package
you chose. Continue only if the
signature and the package checksum pass.

```bash
(
  set -euo pipefail
  export GNUPGHOME
  GNUPGHOME=$(mktemp -d)
  trap 'rm -rf "$GNUPGHOME"' EXIT
  curl -fsSL https://repo.keymasq.tools/gpg-key.asc | gpg --batch --import
  gpg --batch --export 3B7EC801343B3BCF4739FD131F7F3E2D32AAA393 >"$GNUPGHOME/release.gpg"
  gpgv --keyring "$GNUPGHOME/release.gpg" native-sha256sums.txt.asc native-sha256sums.txt
  sha256sum --ignore-missing --strict -c native-sha256sums.txt
)
```

## Debian 13 and Ubuntu 26.04

Use the same DEB on both. On Linux Mint, check the base release first.
Mint versions based on Ubuntu 24.04 need the AppImage. If you already have
the Keymasq APT source with `arch=all`, edit it to use `arch=amd64,all`
and skip to `sudo apt update`.

```sh
sudo install -d -m 755 /etc/apt/keyrings
sudo curl -fsSL https://repo.keymasq.tools/gpg-key.asc -o /etc/apt/keyrings/keymasq.asc
echo 'deb [signed-by=/etc/apt/keyrings/keymasq.asc arch=amd64,all] https://repo.keymasq.tools/debian stable main' | sudo tee /etc/apt/sources.list.d/keymasq.list
sudo apt update
sudo apt install voxmasq
```

## Fedora 43, 44 and 45

Enable the Keymasq repository once. It serves the RPM built for your
Fedora release.

```sh
sudo tee /etc/yum.repos.d/keymasq.repo <<'EOF'
[keymasq]
name=Keymasq
baseurl=https://repo.keymasq.tools/fedora/$releasever
gpgcheck=1
repo_gpgcheck=1
gpgkey=https://repo.keymasq.tools/gpg-key.asc
EOF
sudo rpm --import https://repo.keymasq.tools/gpg-key.asc
sudo dnf install voxmasq
```

## Bazzite

Download the RPM for the underlying Fedora release from a
[Voxmasq release](https://github.com/nyrda/voxmasq/releases) and
[verify it](#verify-a-download). Layer it with Keymasq and reboot into the
new deployment. A local RPM stays pinned until you replace it.

```sh
sudo dnf5 copr enable nyrda/keymasq
sudo rpm-ostree install keymasq ./voxmasq-*.fc"$(rpm -E %fedora)".x86_64.rpm
systemctl reboot
```

## openSUSE Leap 16.0 and Tumbleweed

**Leap 16.0 only** needs one extra step for a new Keymasq installation.
Leap lacks Keymasq's `python313-dbus_next` dependency. Download just that
signed, pure Python RPM from openSUSE. The extra repository applies to
the download command only. The package will need manual updates until
your repositories provide it.

```bash
(
  set -euo pipefail
  cache=$(mktemp -d)
  trap 'rm -rf "$cache"' EXIT
  zypper --pkg-cache-dir "$cache" --plus-repo https://download.opensuse.org/tumbleweed/repo/oss/ \
    download python313-dbus_next
  dbus=("$cache"/*/noarch/python313-dbus_next-*.noarch.rpm)
  test "${#dbus[@]}" = 1
  LC_ALL=C rpm -K "${dbus[0]}" | grep -F 'signatures OK'
  sudo zypper install "${dbus[0]}"
)
```

On **both releases**, add the Keymasq repository once and install Voxmasq.

```sh
sudo rpm --import https://repo.keymasq.tools/gpg-key.asc
sudo zypper addrepo -f --gpgcheck https://repo.keymasq.tools/opensuse keymasq
sudo zypper install voxmasq
```

## Arch Linux

Install the prebuilt [`voxmasq-bin`](https://aur.archlinux.org/packages/voxmasq-bin)
or build [`voxmasq`](https://aur.archlinux.org/packages/voxmasq) from source.
Both packages depend on Keymasq. With an AUR helper such as `yay`, run

```sh
yay -S voxmasq-bin   # or yay -S voxmasq
```

For GPU transcription, install your Vulkan driver (`vulkan-radeon`,
`vulkan-intel`, or `nvidia-utils`). The overlay can use `inter-font`.

## Start dictating

After installation, enable the Keymasq daemon and your session service.
Run the second command as your desktop user.

```sh
sudo systemctl enable --now keymasqd
systemctl --user enable --now keymasq-session
```

Follow [first run](../README.md#first-run) to add your device in Keymasq
and choose your push-to-talk key in Voxmasq. Click **Start** on **Home**
if the packaged user service is stopped. Local GPU inference needs your distribution's Vulkan
driver. No models or drivers are bundled.

## Update or remove

Update with your package manager, then run `systemctl --user daemon-reload`
and `systemctl --user restart voxmasq.service`. On Bazzite reboot after changing
the deployment instead. To remove Voxmasq, first run
`systemctl --user disable --now voxmasq.service`. Then remove `voxmasq` with
`apt remove`, `dnf remove`, `zypper remove` or `rpm-ostree uninstall`.
On Arch, use `pacman -R voxmasq-bin` or `pacman -R voxmasq` for the package you installed.
Your settings, downloaded models and Keymasq profiles stay in your home folder.
