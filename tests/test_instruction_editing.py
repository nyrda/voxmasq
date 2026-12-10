"""Editing instructions.toml one table at a time, as the settings app and
`voxmasq instructions set`, `rename`, and `remove` do: the rest of the file keeps
its comments, and nothing invalid is ever written."""

import tomllib

import pytest

from voxmasq import cli, configure

FILE = """\
# My instructions.

# "Good morning, send" presses Enter.
[send]
say = ["send"] # the one I use most
at = "end"
after = "<enter>"

# For the guild.
[guild]
say = ["guild chat"]
before = "<macro:Guild chat>"
down_ms = 20 # the game misses quick keys

# Says it formally.
[formal]
say = ["formal"]
prompt = "Rewrite the text formally."
"""


@pytest.fixture
def path(tmp_path, monkeypatch):
    # Renaming and removing follow with the instruction's own key in Keymasq's folder.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "instructions.toml"
    path.write_text(FILE)
    return path


def test_a_changed_table_keeps_its_comments_and_fields_the_editor_left_out(path):
    configure.save_instruction(
        path,
        "guild",
        {"say": ["guild chat", "in guild chat"], "before": "<macro:Guild chat>", "down_ms": 20},
        base=tomllib.loads(FILE)["guild"],
    )
    assert path.read_text() == FILE.replace(
        'say = ["guild chat"]', 'say = ["guild chat", "in guild chat"]'
    )


def test_a_renamed_table_stays_where_it_stood_with_its_comment(path):
    configure.save_instruction(
        path, "post", {"say": ["post it"], "at": "end", "after": "<enter>"}, old="send"
    )
    text = path.read_text()
    assert text.startswith('# My instructions.\n\n# "Good morning, send" presses Enter.\n[post]\n')
    assert 'say = ["post it"] # the one I use most' in text
    assert list(tomllib.loads(text)) == ["post", "guild", "formal"]


def test_a_new_table_goes_at_the_end(path):
    configure.save_instruction(
        path, "scratch", {"say": ["scratch that"], "at": "end", "discard": True}
    )
    text = path.read_text()
    assert text.startswith(FILE)
    assert tomllib.loads(text)["scratch"] == {"say": ["scratch that"], "at": "end", "discard": True}


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        # The first table: the file's own comment stays, the table's goes.
        ("send", "# My instructions.\n\n# For the guild.\n[guild]"),
        # One in the middle: the comment that leads into the next table stays.
        ("guild", 'after = "<enter>"\n\n# Says it formally.\n[formal]'),
        # The last one: the file ends after the values before it.
        ("formal", "down_ms = 20 # the game misses quick keys\n"),
    ],
)
def test_a_deleted_table_takes_its_comment_with_it(path, name, kept):
    configure.delete_instruction(path, name)
    text = path.read_text()
    assert kept in text
    assert name not in tomllib.loads(text)
    lead = {"send": "presses Enter", "guild": "For the guild", "formal": "formally"}[name]
    assert lead not in text
    assert text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize(
    ("change", "error"),
    [
        # Another instruction says the same at the same edge.
        (
            lambda p: configure.save_instruction(
                p, "post", {"say": ["send"], "at": "end", "after": "x"}
            ),
            "share the phrase",
        ),
        # A prompt is said at the start.
        (
            lambda p: configure.save_instruction(
                p, "formal", {"say": ["formal"], "at": "end", "prompt": "x"}
            ),
            "said at the start",
        ),
        (
            lambda p: configure.save_instruction(p, "bad name", {"say": ["x"], "after": "y"}),
            "Instruction names",
        ),
        (
            lambda p: configure.save_instruction(
                p, "guild", {"say": ["x"], "after": "y"}, old="send"
            ),
            "exists already",
        ),
        # Changed in the file since the editor read it.
        (
            lambda p: configure.save_instruction(
                p, "send", {"say": ["send"], "after": "y"}, base={"say": ["send"]}
            ),
            "changed in",
        ),
        (lambda p: configure.delete_instruction(p, "missing"), "No instruction"),
        # New in the editor, but the file has one by that name meanwhile.
        (
            lambda p: configure.save_instruction(
                p, "guild", {"say": ["x"], "after": "y"}, base=None
            ),
            "exists already",
        ),
    ],
)
def test_nothing_invalid_is_written(path, change, error):
    with pytest.raises(ValueError, match=error):
        change(path)
    assert path.read_text() == FILE


def test_a_file_that_is_not_toml_is_left_alone(path):
    path.write_text("[send\n")
    with pytest.raises(ValueError, match="not valid TOML"):
        configure.save_instruction(path, "send", {"say": ["send"], "after": "<enter>"})
    assert path.read_text() == "[send\n"


async def run(config, *arguments):
    return await cli.dispatch(cli.parser().parse_args(["--config", str(config), *arguments]))


@pytest.mark.asyncio
async def test_instruction_commands_edit_the_file(path, capsys):
    config = path.with_name("config.toml")
    assert (
        await run(
            config,
            "instructions",
            "set",
            "search",
            "--say",
            "look up",
            "--before",
            "<shortcut:ctrl+l>",
            "--after",
            "<enter>",
            "--insert",
            "type",
        )
        == 0
    )
    assert await run(config, "instructions", "set", "formal", "--no-stream", "--always") == 0
    assert (
        await run(config, "instructions", "set", "search", "--after", "", "--insert", "default")
        == 0
    )
    assert await run(config, "instructions", "rename", "guild", "party") == 0
    assert await run(config, "instructions", "remove", "send") == 0
    instructions = tomllib.loads(path.read_text())
    assert list(instructions) == ["party", "formal", "search"]
    assert instructions["search"] == {"say": ["look up"], "before": "<shortcut:ctrl+l>"}
    assert instructions["formal"] == {
        "say": ["formal"],
        "prompt": "Rewrite the text formally.",
        "stream": False,
        "always": True,
    }
    assert "# the game misses quick keys" in path.read_text()
    with pytest.raises(ValueError, match="stream needs a prompt"):
        await run(config, "instructions", "set", "party", "--no-stream")


@pytest.mark.asyncio
async def test_an_instruction_takes_its_own_paste_shortcut_and_gives_it_back(path):
    config = path.with_name("config.toml")
    assert await run(config, "instructions", "set", "send", "--paste-shortcut", "ctrl+v") == 0
    assert tomllib.loads(path.read_text())["send"]["paste_shortcut"] == "ctrl+v"
    with pytest.raises(ValueError, match="paste_shortcut must look like"):
        await run(config, "instructions", "set", "send", "--paste-shortcut", "v")
    assert await run(config, "instructions", "set", "send", "--paste-shortcut", "default") == 0
    assert "paste_shortcut" not in tomllib.loads(path.read_text())["send"]


def test_a_deletion_that_would_leave_the_file_invalid_is_refused(path):
    # Two instructions share a phrase already: removing a third keeps the file broken.
    broken = FILE + '\n[post]\nsay = ["send"]\nat = "end"\nafter = "<tab>"\n'
    path.write_text(broken)
    with pytest.raises(ValueError, match="share the phrase"):
        configure.delete_instruction(path, "formal")
    assert path.read_text() == broken
    # Removing one of the two fixes it.
    configure.delete_instruction(path, "post")
    assert path.read_text() == FILE


@pytest.mark.asyncio
async def test_instruction_can_attach_and_clear_term_lists(path):
    config = path.with_name("config.toml")
    assert await run(config, "instructions", "set", "wow", "--terms", "wow", "--terms", "raid") == 0
    assert tomllib.loads(path.read_text())["wow"] == {"terms": ["wow", "raid"]}
    with pytest.raises(ValueError, match="terms must be"):
        await run(config, "instructions", "set", "wow", "--terms", "bad name")
    with pytest.raises(ValueError, match="discard cannot be combined"):
        await run(
            config,
            "instructions",
            "set",
            "drop",
            "--say",
            "drop",
            "--discard",
            "--terms",
            "wow",
        )
    with pytest.raises(ValueError, match="not when spoken"):
        await run(config, "instructions", "set", "spoken", "--say", "wow", "--terms", "wow")
    assert await run(config, "instructions", "set", "guild", "--terms", "wow") == 0
    assert tomllib.loads(path.read_text())["guild"]["terms"] == ["wow"]
    assert await run(config, "instructions", "set", "guild", "--no-terms") == 0
    assert "terms" not in tomllib.loads(path.read_text())["guild"]
