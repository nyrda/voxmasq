import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

from voxmasq import __version__

ROOT = Path(__file__).parent.parent


def test_version_matches_project_metadata_and_changelog():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["version"] == __version__
    final = re.match(r"\d+\.\d+\.\d+", __version__)[0]
    headings = [
        line.split()[1]
        for line in (ROOT / "CHANGELOG.md").read_text().splitlines()
        if line.startswith("## ")
    ]
    assert final in headings
    overlay = tomllib.loads((ROOT / "native/overlay/Cargo.toml").read_text())["package"]
    assert overlay["version"] == final
    metainfo = ET.parse(ROOT / "packaging/desktop/tools.keymasq.Voxmasq.metainfo.xml")
    releases = [el.attrib["version"] for el in metainfo.findall(".//releases/release")]
    assert final in releases
