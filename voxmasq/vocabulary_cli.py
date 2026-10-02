import asyncio
import json
import re
import sys
import unicodedata

from . import vocabulary as vocab
from .config import runtime_dir


async def ask(prompt):
    print(prompt, end="", flush=True)
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def read():
        line = sys.stdin.readline()
        if not future.done():
            if line:
                future.set_result(line.rstrip("\n"))
            else:
                future.set_exception(EOFError())
        loop.remove_reader(sys.stdin)

    loop.add_reader(sys.stdin, read)
    try:
        return await future
    finally:
        loop.remove_reader(sys.stdin)


def span(text, selection):
    words = list(re.finditer(r"\S+", text))
    if selection == "a":
        first, last = 1, len(words)
    else:
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", selection)
        if not match:
            raise ValueError("Enter a word number or range, such as 3-4")
        first, last = int(match[1]), int(match[2] or match[1])
    if not 1 <= first <= last <= len(words):
        raise ValueError("That range is outside the transcript")
    start, end = words[first - 1].start(), words[last - 1].end()

    def boundary(char):
        return char.isspace() or unicodedata.category(char).startswith("P")

    while start < end and boundary(text[start]):
        start += 1
    while end > start and boundary(text[end - 1]):
        end -= 1
    if start == end:
        raise ValueError("Select words, not just punctuation")
    return start, end


class TrainingSession:
    async def connect(self, path):
        try:
            self.reader, self.writer = await asyncio.open_unix_connection(
                str(runtime_dir() / "control.sock"),
                limit=1024 * 1024,
            )
        except (FileNotFoundError, ConnectionRefusedError):
            raise RuntimeError("Start voxmasq.service before vocabulary training") from None
        await self.send({"command": "training", "config_path": str(path.resolve())})
        event = await self.receive()
        if event.get("event") != "session":
            raise RuntimeError(
                "Daemon does not support vocabulary training; restart after upgrading"
            )
        print(f"Training with {event['backend']}\nMicrophone: {event['microphone']}")
        print("Training audio is not saved. Hosted backends send it to their provider.")

    async def send(self, event):
        self.writer.write((json.dumps(event) + "\n").encode())
        await self.writer.drain()

    async def receive(self):
        line = await self.reader.readline()
        if not line:
            raise RuntimeError("Training connection closed")
        event = json.loads(line)
        if event.get("status") == "error":
            raise RuntimeError(event.get("message", "Training failed"))
        return event

    async def capture(self):
        await self.send({"command": "start"})
        incoming = asyncio.create_task(self.receive())
        enter = None
        stopped = False
        try:
            while True:
                done, _ = await asyncio.wait(
                    [incoming] + ([enter] if enter else []),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if enter and enter in done:
                    enter.result()
                    enter = None
                    stopped = True
                    await self.send({"command": "stop"})
                    print("Finishing…")
                if incoming in done:
                    event = incoming.result()
                    if event.get("event") == "result":
                        if event["status"] == "failed":
                            raise RuntimeError(event["message"])
                        if event["status"] != "completed":
                            return ""
                        return event["text"]
                    if event.get("state") == "recording" and not stopped and enter is None:
                        enter = asyncio.create_task(ask("Listening. Enter stops recording. "))
                    incoming = asyncio.create_task(self.receive())
        finally:
            for task in (incoming, enter):
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def close(self):
        if hasattr(self, "writer"):
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except OSError:
                pass


async def marked_sample(session, target, instruction):
    while True:
        choice = (await ask(f"\n{instruction}\nEnter records; s skips: ")).strip().lower()
        if choice == "s":
            return None
        text = await session.capture()
        print(f"\nRecognized: {text!r}")
        if not text.strip():
            print("No speech recognized. Try again.")
            continue
        print("  ".join(f"{i}:{w!r}" for i, w in enumerate(text.split(), 1)))
        while True:
            selection = (
                (await ask("Mark words (e.g. 2-3), a=all, r=record again, s=skip: "))
                .strip()
                .lower()
            )
            if selection == "s":
                return None
            if selection == "r":
                break
            try:
                start, end = span(text, selection)
                source = text[start:end]
                vocab.validate({source: target})
            except ValueError as error:
                print(error)
                continue
            print(f"Mapping: {source!r} → {target!r}")
            print(f"Sentence preview: {(text[:start] + target + text[end:])!r}")
            if (await ask("Use this selection? [Y/n] ")).strip().lower() in {"", "y", "yes"}:
                return source, text, start, end


async def teach(path, target):
    if not sys.stdin.isatty():
        raise ValueError(
            "Training needs an interactive terminal; use vocabulary add for direct mappings"
        )
    target = target.strip()
    vocab.validate({target: target})
    file = vocab.path_for(path)
    existing, _ = await asyncio.to_thread(vocab.load, file)
    session = TrainingSession()
    drafts = {}
    try:
        await session.connect(path)
        print(f"\nTeach {target!r}. Ctrl+C exits without saving.")
        instructions = [f"Say {target!r}, repetition {i}/3." for i in range(1, 4)]
        instructions += [f"Use {target!r} in a natural sentence."]
        for instruction in instructions:
            result = await marked_sample(session, target, instruction)
            if result:
                source, text, start, end = result
                key = vocab.normalized(source)
                conflict = next(
                    (v for k, v in existing.items() if vocab.normalized(k) == key), None
                )
                if conflict is not None and conflict != target:
                    print(
                        f"Already maps to {conflict!r}; excluded. Use vocabulary add --force to change it."
                    )
                elif source == target:
                    print("Already spelled correctly; no rule needed.")
                else:
                    drafts[key] = (source, text, start, end)
        if not drafts:
            print("No new corrections selected.")
            return 0
        entries = list(drafts.values())
        print("\nReview replacements:")
        for i, (source, text, start, end) in enumerate(entries, 1):
            print(f"{i}. {source!r} → {target!r}")
            print(f"   {text!r}\n   {(text[:start] + target + text[end:])!r}")
            if len(vocab.normalized(source)) <= 3 or vocab.normalized(source) in {
                "the",
                "and",
                "der",
                "die",
                "das",
                "und",
            }:
                print("   Broad match: this also replaces the phrase in unrelated sentences.")
        while True:
            selected = (
                await ask("Keep which rules? Enter=all, comma-separated numbers, or none: ")
            ).strip()
            if selected.lower() == "none":
                print("Discarded.")
                return 0
            try:
                indices = (
                    list(range(len(entries)))
                    if not selected
                    else sorted({int(n.strip()) - 1 for n in selected.split(",")})
                )
                if not indices or any(i < 0 or i >= len(entries) for i in indices):
                    raise ValueError
                additions = {entries[i][0]: target for i in indices}
                break
            except ValueError:
                print("Choose numbers from the review list.")
        preview = {
            k: v
            for k, v in existing.items()
            if vocab.normalized(k) not in {vocab.normalized(s) for s in additions}
        }
        preview.update(additions)
        while True:
            choice = (
                (await ask("\nTry a new sentence. Enter records; s skips the trial: "))
                .strip()
                .lower()
            )
            if choice == "s":
                break
            text = await session.capture()
            print(f"\nRaw:       {text!r}\nCorrected: {vocab.replace(text, preview)!r}")
            if (await ask("Try another sentence? [y/N] ")).strip().lower() not in {"y", "yes"}:
                break
        while True:
            choice = (await ask(f"Save {len(additions)} replacement(s)? [Y/n] ")).strip().lower()
            if choice in {"", "y", "yes"}:
                await asyncio.to_thread(vocab.update, file, additions)
                print(f"Saved {file}. Applies to the next dictation.")
                break
            if choice in {"n", "no"}:
                print("Discarded. Vocabulary unchanged.")
                break
            print("Press Enter to save, or enter n to discard.")
        return 0
    except EOFError:
        print("\nDiscarded. Vocabulary unchanged.")
        return 130
    finally:
        await session.close()


async def dispatch(args):
    file = vocab.path_for(args.config)
    if args.action == "teach":
        return await teach(args.config, args.phrase)
    if args.action == "add":
        await asyncio.to_thread(vocab.update, file, {args.source: args.target}, force=args.force)
        print(f"Saved {file}")
    elif args.action == "remove":
        await asyncio.to_thread(vocab.update, file, remove=args.source)
        print(f"Saved {file}")
    else:
        mappings, terms = await asyncio.to_thread(vocab.load, file)
        if args.action == "list":
            print(f"Vocabulary: {file}")
            print("Terms: " + (", ".join(terms) if terms else "none"))
            for source, target in mappings.items():
                print(f"{source!r} → {target!r}")
            if not mappings:
                print("No replacements configured.")
        elif args.action == "test":
            print(vocab.replace(args.text, mappings))
    return 0
