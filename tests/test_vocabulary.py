import asyncio
import json

import pytest

from voxmasq.vocabulary import Replacer, load, marked_after, replace, span, update, validate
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
    assert load(path) == ({}, [])
    # Hand-written terms survive replacement updates.
    path.write_text('# Names I say often.\nterms = ["Hyprland"]\n')
    update(path, {"key mask": "Keymasq"})
    update(path, {"vox mask": "Voxmasq"})
    with pytest.raises(ValueError, match="already maps"):
        update(path, {"KEY  MASK": "Other"})
    assert load(path) == ({"key mask": "Keymasq", "vox mask": "Voxmasq"}, ["Hyprland"])
    update(path, {"KEY MASK": "Other"}, force=True)
    update(path, remove="key mask")
    assert load(path) == ({"vox mask": "Voxmasq"}, ["Hyprland"])
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text().startswith("# Names I say often.\n")


@pytest.mark.asyncio
async def test_term_commands_keep_the_replacements_and_comments(tmp_path):
    from voxmasq import cli

    config = tmp_path / "config.toml"
    path = tmp_path / "vocabulary.toml"
    path.write_text(
        '# Names I say often.\nterms = ["Hyprland"]\n\n[replacements]\n"key mask" = "Keymasq"\n'
    )

    async def run(*arguments):
        return await cli.dispatch(cli.parser().parse_args(["--config", str(config), *arguments]))

    assert await run("vocabulary", "term", "add", "PipeWire") == 0
    # Already there in another case: not added twice.
    assert await run("vocabulary", "term", "add", "pipewire") == 0
    assert await run("vocabulary", "term", "remove", "HYPRLAND") == 0
    assert load(path) == ({"key mask": "Keymasq"}, ["PipeWire"])
    assert path.read_text().startswith("# Names I say often.\n")
    with pytest.raises(ValueError, match="No term"):
        await run("vocabulary", "term", "remove", "Hyprland")
    with pytest.raises(ValueError, match="terms"):
        await run("vocabulary", "term", "add", "a\x1b")
    assert await run("vocabulary", "term", "remove", "PipeWire") == 0
    # The last term removed leaves no empty list behind.
    assert "terms" not in path.read_text()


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
    "text", ['terms = [""]', 'terms = ["a\\u001b"]', 'terms = "Keymasq"', "[terms]\na = 1"]
)
def test_invalid_terms(tmp_path, text):
    path = tmp_path / "vocabulary.toml"
    path.write_text(text)
    with pytest.raises(ValueError, match="terms"):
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
    assert load(tmp_path / "vocabulary.toml") == ({"key mask": "Keymasq", "keymas": "Keymasq"}, [])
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
