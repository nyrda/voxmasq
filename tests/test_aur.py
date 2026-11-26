import json
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent
AUR = ROOT / "packaging/aur"
ARRAYS = (
    "arch",
    "license",
    "depends",
    "optdepends",
    "provides",
    "conflicts",
    "source",
    "sha256sums",
    "source_x86_64",
)


def pkgbuild(name):
    """A PKGBUILD's variables, as makepkg reads them: strings, and lists for arrays."""
    script = (
        'source "$1"; shift; '
        'for v; do declare -n ref=$v; printf "%s\\0" "$v" "${#ref[@]}" "${ref[@]}"; done'
    )
    names = ("pkgname", "pkgver", "pkgrel", "_llama_rev", *ARRAYS)
    output = subprocess.run(
        ["bash", "-c", script, "pkgbuild", str(AUR / name / "PKGBUILD"), *names],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    tokens = iter(output.split("\0")[:-1])
    found = {}
    for key in tokens:
        values = [next(tokens) for _ in range(int(next(tokens)))]
        found[key] = values if key in ARRAYS else "".join(values)
    return found


def test_packages_follow_the_project_version():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    for name in ("voxmasq", "voxmasq-bin"):
        package = pkgbuild(name)
        assert package["pkgname"] == name
        assert package["pkgver"] == version
        # A packaging fix between releases raises it, see packaging/aur/README.md.
        assert int(package["pkgrel"]) >= 1


def test_source_package_builds_the_pinned_llama_cpp():
    pin = json.loads((ROOT / "native/llama.cpp/source.json").read_text())
    package = pkgbuild("voxmasq")
    assert package["_llama_rev"] == pin["rev"]
    sources = dict(zip(package["source"], package["sha256sums"], strict=True))
    archive = f"llama.cpp-{pin['rev']}.tar.gz::{pin['url']}"
    assert sources[archive] == pin["sha256"]
    # The release workflow fills in the tag archive's checksum.
    assert sources[package["source"][0]] == "SKIP"


def test_binary_package_installs_the_same_way():
    source, binary = pkgbuild("voxmasq"), pkgbuild("voxmasq-bin")
    for key in ("arch", "license", "depends", "optdepends"):
        assert binary[key] == source[key], key
    assert binary["provides"] == [f"voxmasq={source['pkgver']}"]
    assert binary["conflicts"] == ["voxmasq"]
    assert [Path(url).name for url in binary["source"] + binary["source_x86_64"]] == [
        f"voxmasq-{source['pkgver']}-py3-none-any.whl",
        f"voxmasq-native-{source['pkgver']}-x86_64.tar.zst",
    ]
