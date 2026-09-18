import tomllib
from pathlib import Path

from voxmasq import __version__

ROOT = Path(__file__).parent.parent


def test_version_matches_project_metadata_and_changelog():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert project["version"] == __version__
    headings = [
        line.split()[1]
        for line in (ROOT / "CHANGELOG.md").read_text().splitlines()
        if line.startswith("## ")
    ]
    assert __version__ in headings
