import pytest

from voxmasq.config import Config
from voxmasq.instructions import resolve

GUILD = {"guild": {"say": ["guild chat", "in guild chat"], "at": "start", "before": "<macro:G>"}}


@pytest.mark.parametrize(
    "text, rest, names",
    [
        ("In guild chat, good morning. Send.", "good morning.", ["guild", "send"]),
        # Instructions chain at an edge; the longest phrase wins ("type out", not "type").
        ("Guild chat type out good morning send", "good morning", ["guild", "type", "send"]),
        ("Good morning, send.", "Good morning", ["send"]),
        # A phrase counts only at its instruction's edge.
        ("Send it to Anna.", "Send it to Anna.", []),
        ("Send.", "", ["send"]),
    ],
)
def test_configured_phrases_are_removed_from_their_edge(text, rest, names):
    catalog = Config(instructions=GUILD).validate().corrector()["instructions"]
    assert resolve(text, catalog) == (rest, names)
