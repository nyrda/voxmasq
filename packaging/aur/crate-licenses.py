"""Copy the license files of the overlay's crates into a folder, one per crate.

Reads `cargo metadata --format-version 1 --filter-platform TARGET` on stdin and
takes every crate the build resolves for that target, apart from the overlay
itself. Each folder gets the crate's LICENSE, COPYING, NOTICE, and UNLICENSE
files, and `crates.tsv` lists every crate with its version and the license
its manifest declares, including crates that ship no license file.

    cargo metadata ... | python crate-licenses.py DESTINATION
"""

import json
import shutil
import sys
from pathlib import Path

PREFIXES = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")


def main():
    destination = Path(sys.argv[1])
    metadata = json.load(sys.stdin)
    resolved = {node["id"] for node in metadata["resolve"]["nodes"]}
    own = set(metadata["workspace_members"])
    rows = []
    for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        if package["id"] not in resolved or package["id"] in own:
            continue
        name = f"{package['name']}-{package['version']}"
        source = Path(package["manifest_path"]).parent
        files = sorted(
            path
            for path in source.iterdir()
            if path.is_file() and path.name.upper().startswith(PREFIXES)
        )
        for path in files:
            target = destination / name / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            target.chmod(0o644)
        license = package.get("license") or package.get("license_file") or "unknown"
        rows.append(f"{package['name']}\t{package['version']}\t{license}\n")
    if not rows:
        sys.exit("no crates in the metadata")
    destination.mkdir(parents=True, exist_ok=True)
    listing = destination / "crates.tsv"
    listing.write_text("crate\tversion\tlicense\n" + "".join(rows))
    listing.chmod(0o644)


if __name__ == "__main__":
    main()
