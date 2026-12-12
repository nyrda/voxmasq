import pytest

from voxmasq.config import DEFAULT_INSTRUCTIONS, Config, load_files
from voxmasq.instructions import resolve

INSTRUCTIONS = {
    # send, type, copy, and the rest that Voxmasq ships.
    **load_files(DEFAULT_INSTRUCTIONS),
    "guild": {"say": ["guild chat", "in guild chat"], "before": "<macro:G>"},
    # Braces are only slots for a prompt; here they are a literal word.
    "deploy": {"say": ["deploy {target}"], "before": "<macro:D>"},
    "translate": {"say": ["translate to {language}"], "prompt": "Translate."},
}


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
        # A slot matches the word said in its place.
        ("Translate to French, guild chat, hi. Send.", None, "hi.", ["translate", "guild", "send"]),
        ("Deploy production now.", None, "Deploy production now.", []),
        ("Deploy target, now.", None, "now.", ["deploy"]),
    ],
)
def test_configured_phrases_are_removed_from_their_edge(text, ends, rest, names):
    catalog = Config(instructions=INSTRUCTIONS).validate().corrector()["instructions"]
    assert resolve(text, catalog, ends=ends) == (rest, names)


def test_slots_come_from_the_phrase_exact_matching_takes():
    from voxmasq.instructions import slots

    # Exact matching takes the longer phrase, so its slot holds the language.
    entry = {"say": ["translate {language}", "translate to {language}"], "prompt": "x"}
    assert slots(entry, "translate to German") == {"language": "German"}
    assert slots(entry, "translate to Brazilian Portuguese") == {"language": "Brazilian Portuguese"}
    assert slots(entry, "and then translate French") == {"language": "French"}
    # Without a prompt, braces are a literal word and nothing is a slot.
    assert slots({"say": ["deploy {target}"]}, "deploy target") == {}
