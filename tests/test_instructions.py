import pytest

from voxmasq.config import Config
from voxmasq.instructions import resolve

GUILD = {
    "guild": {"say": ["guild chat", "in guild chat"], "at": "start", "before": "<macro:G>"},
    # Braces are only slots in modifiers; here they are a literal word.
    "deploy": {"say": ["deploy {target}"], "at": "start", "before": "<macro:D>"},
}
TRANSLATE = {"translate": {"say": ["translate to {language}"], "prompt": "Translate."}}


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
        # Modifiers are start phrases too; a slot matches the word said in its place.
        ("Translate to French, guild chat, hi. Send.", None, "hi.", ["translate", "guild", "send"]),
        ("Deploy production now.", None, "Deploy production now.", []),
        ("Deploy target, now.", None, "now.", ["deploy"]),
    ],
)
def test_configured_phrases_are_removed_from_their_edge(text, ends, rest, names):
    settings = Config(instructions=GUILD, modifiers=TRANSLATE).validate().corrector()
    catalog = {**settings["instructions"], **settings["modifiers"]}
    assert resolve(text, catalog, ends=ends) == (rest, names)
