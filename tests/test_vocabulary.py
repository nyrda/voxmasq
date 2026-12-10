import asyncio
import json

import pytest

from voxmasq.vocabulary import (
    Replacer,
    Vocabulary,
    create_list,
    delete_list,
    list_path,
    load,
    marked_after,
    rename_list,
    replace,
    selected_terms,
    set_default,
    set_terms,
    span,
    update,
    validate,
)
from voxmasq.vocabulary_cli import teach


@pytest.mark.parametrize(
    "text,expected",
    [
        ("I use KEY   MASK, not key masking.", "I use Keymasq, not key masking."),
        ("key mask", "Keymasq"),
        ("key masks", "key masks"),
        ("monkey mask", "monkey mask"),
        ("key mask pro!", "Keymasq Pro!"),
        ("key ma", "key ma"),
        ("Straße!", "Street!"),
        ("ÄPFEL und key mask.", "Apples und Keymasq."),
    ],
)
def test_replacement_independent_of_stream_boundaries(text, expected):
    rules = {
        "key mask": "Keymasq",
        "key mask pro": "Keymasq Pro",
        "strasse": "Street",
        "äpfel": "Apples",
    }
    assert replace(text, rules) == expected
    for split in range(len(text) + 1):
        stream = Replacer(rules)
        assert stream.feed(text[:split]) + stream.feed(text[split:]) + stream.finish() == expected
    stream = Replacer(rules)
    assert "".join(stream.feed(c) for c in text) + stream.finish() == expected


def test_prefix_buffer_and_no_cascading_or_subword_matches():
    stream = Replacer({"key mask": "Voxmasq", "Voxmasq": "wrong"})
    assert stream.feed("hello k") == "hello "
    assert stream.feed("ey ma") == ""
    assert stream.feed("sk!") == "Voxmasq!"
    assert replace("ß", {"s": "wrong"}) == "ß"
    assert replace("C++!", {"C++": "C plus plus"}) == "C plus plus!"


def test_atomic_storage_conflicts_and_normalized_removal(tmp_path):
    path = tmp_path / "vocabulary.toml"
    assert load(path) == Vocabulary()
    create_list(path, "dev", ["Hyprland"], comment="Names I say often.")
    path.write_text('# Personal replacements.\ndefault = "dev"\n')
    update(path, {"key mask": "Keymasq"})
    update(path, {"vox mask": "Voxmasq"})
    with pytest.raises(ValueError, match="already maps"):
        update(path, {"KEY  MASK": "Other"})
    loaded = load(path)
    assert loaded.replacements == {"key mask": "Keymasq", "vox mask": "Voxmasq"}
    assert loaded.lists == {"dev": ["Hyprland"]}
    assert loaded.default == "dev"
    update(path, {"KEY MASK": "Other"}, force=True)
    update(path, remove="key mask")
    assert load(path).replacements == {"vox mask": "Voxmasq"}
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text().startswith("# Personal replacements.\n")
    assert list_path(path, "dev").read_text().startswith("# Names I say often.\n")


@pytest.mark.asyncio
async def test_term_commands_keep_the_replacements_and_comments(tmp_path):
    from voxmasq import cli

    config = tmp_path / "config.toml"
    path = tmp_path / "vocabulary.toml"
    path.write_text('# Personal rules.\n[replacements]\n"key mask" = "Keymasq"\n')
    terms_file = list_path(path, "default")
    terms_file.parent.mkdir(parents=True, exist_ok=True)
    terms_file.write_text("# Names I say often.\nHyprland\n")

    async def run(*arguments):
        return await cli.dispatch(cli.parser().parse_args(["--config", str(config), *arguments]))

    assert await run("vocabulary", "term", "add", "PipeWire") == 0
    # Already there in another case: not added twice.
    assert await run("vocabulary", "term", "add", "pipewire") == 0
    assert await run("vocabulary", "term", "remove", "HYPRLAND") == 0
    loaded = load(path)
    assert loaded.replacements == {"key mask": "Keymasq"}
    assert loaded.lists == {"default": ["PipeWire"]}
    assert terms_file.read_text().startswith("# Names I say often.\n")
    with pytest.raises(ValueError, match="No term"):
        await run("vocabulary", "term", "remove", "Hyprland")
    with pytest.raises(ValueError, match="terms"):
        await run("vocabulary", "term", "add", "a\x1b")
    with pytest.raises(ValueError, match="leading #"):
        await run("vocabulary", "term", "add", "#comment")
    assert await run("vocabulary", "term", "remove", "PipeWire") == 0
    assert load(path).lists == {"default": []}
    assert terms_file.read_text() == "# Names I say often.\n"


def test_named_term_lists_crud_default_and_merge_order(tmp_path):
    path = tmp_path / "vocabulary.toml"
    create_list(path, "general", ["Voxmasq", "Keymasq", "PipeWire"])
    create_list(path, "dev", ["Hyprland", "pipewire", "T3 Code"])
    create_list(path, "wow", ["WeakAuras", "Mythic+", "Raider.IO"])
    # Without `default`, "default" wins if present, else first alphabetically ("dev").
    assert load(path).default == "dev"
    set_default(path, "general")
    loaded = load(path)
    assert loaded.default == "general"
    assert loaded.configured_default == "general"
    # Explicitly requested lists come first, then default, deduplicated keeping first spelling.
    assert loaded.resolve(["dev"]) == ["Hyprland", "pipewire", "T3 Code", "Voxmasq", "Keymasq"]
    assert loaded.resolve(["wow", "dev"]) == [
        "WeakAuras",
        "Mythic+",
        "Raider.IO",
        "Hyprland",
        "pipewire",
        "T3 Code",
        "Voxmasq",
        "Keymasq",
    ]
    with pytest.raises(ValueError, match="Unknown term list: missing"):
        loaded.resolve(["missing"])
    # Renaming the default list updates vocabulary.toml.
    rename_list(path, "general", "base")
    assert load(path).default == "base"
    assert load(path).configured_default == "base"
    # Deleting the default list clears `default` cleanly.
    delete_list(path, "base")
    assert load(path).configured_default is None
    assert load(path).default == "dev"
    # Adding to a new named list creates it automatically.
    set_terms(path, add=["Orgrimmar"], list_name="raids")
    assert load(path).lists["raids"] == ["Orgrimmar"]


def test_selected_terms_orders_explicit_then_with_then_always():
    chosen = {
        "always-inst": {"always": True, "terms": ["base", "shared"]},
        "party": {"terms": ["wow", "shared"]},
    }
    assert selected_terms(["extra", "wow"], chosen, {"party": {}}) == [
        "extra",
        "wow",
        "shared",
        "base",
    ]


@pytest.mark.asyncio
async def test_vocabulary_terms_and_suggest_cli(tmp_path, monkeypatch, capsys):
    from voxmasq import cli, recording, vocabulary_cli

    config = tmp_path / "config.toml"
    path = tmp_path / "vocabulary.toml"

    async def run(*arguments):
        return await cli.dispatch(cli.parser().parse_args(["--config", str(config), *arguments]))

    assert await run("vocabulary", "terms", "create", "dev") == 0
    assert await run("vocabulary", "terms", "create", "wow") == 0
    assert await run("vocabulary", "terms", "default", "dev") == 0
    assert await run("vocabulary", "term", "add", "--list", "dev", "NixOS", "Hyprland") == 0
    assert await run("vocabulary", "terms", "rename", "wow", "warcraft") == 0
    assert await run("vocabulary", "list") == 0
    out = capsys.readouterr().out
    assert "dev (default): NixOS, Hyprland" in out
    assert "warcraft: empty" in out

    seen = []

    async def fake_suggest(cfg, cfg_path, topic, existing=(), count=40):
        seen.append((topic, list(existing), count))
        return ["WeakAuras", "Mythic+", "Raider.IO"]

    monkeypatch.setattr(recording, "run_suggest", fake_suggest)
    # --yes saves without prompting and creates a new list when needed.
    assert (
        await run("vocabulary", "suggest", "--list", "raids", "--count", "20", "--yes", "WoW") == 0
    )
    assert seen == [("WoW", [], 20)]
    assert load(path).lists["raids"] == ["WeakAuras", "Mythic+", "Raider.IO"]

    # Interactive selection keeps chosen indices.
    monkeypatch.setattr(vocabulary_cli.sys.stdin, "isatty", lambda: True)

    async def fake_ask(_):
        return "1, 3"

    monkeypatch.setattr(vocabulary_cli, "ask", fake_ask)
    assert await run("vocabulary", "suggest", "--list", "warcraft", "WoW addons") == 0
    assert load(path).lists["warcraft"] == ["WeakAuras", "Raider.IO"]

    assert await run("vocabulary", "terms", "delete", "raids") == 0
    assert "raids" not in load(path).lists


def test_delete_refuses_referenced_list_and_rename_updates_instructions(tmp_path):
    import tomllib

    path = tmp_path / "vocabulary.toml"
    inst = tmp_path / "instructions.toml"
    create_list(path, "wow", ["WeakAuras"])
    create_list(path, "dev", ["Hyprland"])
    inst.write_text('[party]\nbefore = "/p "\nterms = ["wow", "dev"]\n')

    with pytest.raises(ValueError, match="used by instruction\\(s\\): party"):
        delete_list(path, "wow")
    assert "wow" in load(path).lists

    rename_list(path, "wow", "warcraft")
    assert "warcraft" in load(path).lists
    assert tomllib.loads(inst.read_text())["party"]["terms"] == ["warcraft", "dev"]


@pytest.mark.asyncio
async def test_suggest_cli_clamps_to_remaining_list_room(tmp_path, monkeypatch):
    from voxmasq import cli, recording, vocabulary

    config = tmp_path / "config.toml"
    path = tmp_path / "vocabulary.toml"
    create_list(path, "full", [f"term{i}" for i in range(vocabulary.MAX_TERMS_PER_LIST)])
    create_list(path, "almost", [f"term{i}" for i in range(vocabulary.MAX_TERMS_PER_LIST - 2)])

    seen = []

    async def fake_suggest(cfg, cfg_path, topic, existing=(), count=40):
        seen.append(count)
        return ["extra1", "extra2"][:count]

    monkeypatch.setattr(recording, "run_suggest", fake_suggest)

    async def run(*arguments):
        return await cli.dispatch(cli.parser().parse_args(["--config", str(config), *arguments]))

    with pytest.raises(ValueError, match="256-term limit"):
        await run("vocabulary", "suggest", "--list", "full", "--yes", "Topic")
    assert (
        await run("vocabulary", "suggest", "--list", "almost", "--count", "40", "--yes", "Topic")
        == 0
    )
    assert seen == [2]
    assert len(load(path).lists["almost"]) == vocabulary.MAX_TERMS_PER_LIST


@pytest.mark.parametrize(
    ("marked", "tapped", "after"),
    [
        (set(), 4, {4}),
        # Outside the span: it grows to include the word.
        ({4}, 2, {2, 3, 4}),
        # An end: the span shrinks.
        ({2, 3, 4}, 4, {2, 3}),
        ({4}, 4, set()),
        # Inside: only that word, so a whole take narrows to the misheard word.
        ({1, 2, 3, 4, 5}, 3, {3}),
    ],
)
def test_tapping_words_keeps_one_span(marked, tapped, after):
    assert marked_after(marked, tapped) == after


@pytest.mark.parametrize(
    "rules", [{"": "a"}, {"a": ""}, {"a": "\x1b"}, {"A": "a", "a": "b"}, {"x": 1}]
)
def test_invalid_rules(rules):
    with pytest.raises(ValueError):
        validate(rules)


@pytest.mark.parametrize(
    "text", ['terms = ["Keymasq"]', 'default = "missing"', 'default = "bad name"']
)
def test_invalid_vocabulary_toml(tmp_path, text):
    path = tmp_path / "vocabulary.toml"
    path.write_text(text)
    with pytest.raises(ValueError):
        load(path)


@pytest.mark.parametrize("content", ["a\x1b\n", "x" * 101 + "\n"])
def test_invalid_term_file_lines(tmp_path, content):
    path = tmp_path / "vocabulary.toml"
    terms = tmp_path / "terms"
    terms.mkdir()
    (terms / "default.txt").write_text(content)
    with pytest.raises(ValueError, match="terms/default.txt"):
        load(path)


def test_word_selection_preserves_surrounding_punctuation():
    text = 'I configured "key mask", yesterday.'
    start, end = span(text, "3-4")
    assert text[start:end] == "key mask"
    assert text[:start] + "Keymasq" + text[end:] == 'I configured "Keymasq", yesterday.'
    with pytest.raises(ValueError):
        span(text, "0-8")


@pytest.mark.parametrize(
    "text,source",
    [
        (" Key Musk", "Key Musk"),
        (" Key Musk.", "Key Musk"),
        ("‘Key Musk’…", "Key Musk"),
        ("'Key Musk'", "Key Musk"),
        ("— « Key Musk » …", "Key Musk"),
        ("„Öl Maß“！", "Öl Maß"),
        ("'don't stop.'", "don't stop"),
        ("E-Mail.", "E-Mail"),
        ("C++.", "C++"),
        ("Model 4.", "Model 4"),
    ],
)
def test_training_mapping_excludes_boundary_punctuation(text, source):
    start, end = span(text, "a")
    assert text[start:end] == source
    expected = text[:start] + "Target" + text[end:]
    assert replace(text, {source: "Target"}) == expected


@pytest.mark.parametrize("text", ["…", "— « » …", "' '"])
def test_training_rejects_punctuation_only_selection(text):
    with pytest.raises(ValueError, match="not just punctuation"):
        span(text, "a")


@pytest.mark.asyncio
@pytest.mark.parametrize("save_answers", [[""], ["y"], ["typo", ""]])
async def test_guided_training_repetitions_sentence_trial_and_save(
    tmp_path, monkeypatch, capsys, save_answers
):
    from voxmasq import vocabulary_cli as cli

    transcripts = iter(
        [" key mask", "‘key mask’…", "keymas", "I use key mask, daily.", "Try key mask now."]
    )
    answers = iter(
        [
            "",
            "a",
            "",
            "",
            "a",
            "",
            "",
            "a",
            "",
            "",
            "3-4",
            "",
            "",
            "",
            "n",
        ]
        + save_answers
    )
    closed = []

    async def ask(_):
        return next(answers)

    async def connect(self, path):
        pass

    async def capture(self):
        return next(transcripts)

    async def close(self):
        closed.append(True)

    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "ask", ask)
    monkeypatch.setattr(cli.TrainingSession, "connect", connect)
    monkeypatch.setattr(cli.TrainingSession, "capture", capture)
    monkeypatch.setattr(cli.TrainingSession, "close", close)
    assert await teach(tmp_path / "config.toml", "Keymasq") == 0
    assert load(tmp_path / "vocabulary.toml") == Vocabulary(
        replacements={"key mask": "Keymasq", "keymas": "Keymasq"}
    )
    output = capsys.readouterr().out
    assert "Try Keymasq now." in output
    assert "Mapping: 'key mask' → 'Keymasq'" in output
    assert "Sentence preview: '‘Keymasq’…'" in output
    assert closed


@pytest.mark.asyncio
async def test_training_connection_owns_capture_and_never_exposes_text_in_status(
    tmp_path, monkeypatch
):
    from voxmasq import daemon
    from voxmasq.backends import BackendSpec
    from voxmasq.config import Config

    class Backend:
        ready = True

    monkeypatch.setattr(BackendSpec, "create", lambda *_: Backend())
    app = daemon.Daemon(Config(notifications={"enabled": False}), tmp_path / "config.toml")
    app.state = "idle"
    cancelled = asyncio.Event()

    async def recording(config, backend, stop, state, **kwargs):
        assert "mappings" not in kwargs
        sink = kwargs["sink"]
        state("recording")
        sink.append("private raw key mask")
        try:
            await stop.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return {"characters": sink.chars}

    monkeypatch.setattr(daemon, "record", recording)
    server = await asyncio.start_unix_server(app.client, path=tmp_path / "socket")
    reader, writer = await asyncio.open_unix_connection(str(tmp_path / "socket"))

    async def send(command, **kwargs):
        writer.write((json.dumps({"command": command, **kwargs}) + "\n").encode())
        await writer.drain()

    async def receive(kind, **fields):
        async with asyncio.timeout(2):
            while True:
                value = json.loads(await reader.readline())
                if value.get("event") == kind and all(value.get(k) == v for k, v in fields.items()):
                    return value

    try:
        await send("training", config_path=str(app.path.resolve()))
        await receive("session")
        await send("start")
        await receive("state", state="recording")
        assert app.training and "private raw" not in json.dumps(app.snapshot())
        with pytest.raises(RuntimeError, match="training"):
            await app.command({"command": "toggle"})
        await send("stop")
        result = await receive("result")
        assert result["text"] == "private raw key mask"
        assert "private raw" not in json.dumps(app.snapshot())
        await send("start")
        await receive("state", state="recording")
        writer.close()
        await writer.wait_closed()
        await asyncio.wait_for(cancelled.wait(), 2)
        async with asyncio.timeout(2):
            while app.training:
                await asyncio.sleep(0.01)
        assert app.state == "idle"
    finally:
        writer.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_declining_training_save_preserves_existing_file(tmp_path, monkeypatch):
    from voxmasq import vocabulary_cli as cli

    file = tmp_path / "vocabulary.toml"
    update(file, {"existing": "Existing"})
    before = file.read_bytes()
    answers = iter(["", "a", "", "s", "s", "s", "", "s", "n"])
    closed = []

    async def ask(_):
        return next(answers)

    async def connect(self, path):
        pass

    async def capture(self):
        return "key mask"

    async def close(self):
        closed.append(True)

    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "ask", ask)
    monkeypatch.setattr(cli.TrainingSession, "connect", connect)
    monkeypatch.setattr(cli.TrainingSession, "capture", capture)
    monkeypatch.setattr(cli.TrainingSession, "close", close)
    assert await teach(tmp_path / "config.toml", "Keymasq") == 0
    assert file.read_bytes() == before and closed
