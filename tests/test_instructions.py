import pytest

from voxmasq.config import Config
from voxmasq.instructions import resolve

GUILD = {"guild": {"say": ["guild chat", "in guild chat"], "at": "start", "before": "<macro:G>"}}


@pytest.mark.parametrize(
    "text, ends, rest, names",
    [
        ("In guild chat, good morning. Send.", None, "good morning.", ["guild", "send"]),
        # Instructions chain at an edge; the longest phrase wins ("type out", not "type").
        ("Guild chat type out good morning send", None, "good morning", ["guild", "type", "send"]),
        ("Good morning, send.", None, "Good morning", ["send"]),
        # A phrase counts only at its instruction's edge.
        ("Send it to Anna.", None, "Send it to Anna.", []),
        ("Send.", None, "", ["send"]),
        # A repeated instruction is removed each time and applied once.
        ("Send send.", None, "", ["send"]),
        ("Hi, send, send.", [("send", "send"), ("send", "send")], "Hi", ["send"]),
        # Text without words is kept.
        ("🙂", None, "🙂", []),
        ("Copy, 🙂", None, "🙂", ["copy"]),
    ],
)
def test_configured_phrases_are_removed_from_their_edge(text, ends, rest, names):
    catalog = Config(instructions=GUILD).validate().corrector()["instructions"]
    assert resolve(text, catalog, ends=ends) == (rest, names)
