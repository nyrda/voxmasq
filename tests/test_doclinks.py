"""Links from the settings app into the docs."""

import re
from pathlib import Path

from voxmasq import doclinks

DOCS = Path(__file__).parent.parent / "docs"


def anchors(page):
    """The anchors GitHub gives the page's headings."""
    found = set()
    in_code = False
    for line in (DOCS / page).read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and (heading := re.match(r"#{1,6} (.+)", line)):
            text = re.sub(r"[^\w\- ]", "", heading.group(1).strip().lower())
            found.add(text.replace(" ", "-"))
    return found


def test_every_docs_link_names_a_heading():
    for page, anchor in doclinks.every():
        assert anchor in anchors(page), f"docs/{page} has no heading for #{anchor}"
