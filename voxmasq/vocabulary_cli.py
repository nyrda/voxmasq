import asyncio
import sys

from . import vocabulary as vocab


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


class TrainingSession:
    """The daemon's training session, driven from the terminal."""

    session = None

    async def connect(self, path):
        from . import client

        try:
            self.session = await client.training(path)
        except client.NotRunning:
            raise RuntimeError("Start voxmasq.service before vocabulary training") from None
        event = self.session.session
        print(f"Training with {event['backend']}\nMicrophone: {event['microphone']}")
        print("Training audio is not saved. Hosted backends send it to their provider.")

    async def capture(self):
        await self.session.start()
        incoming = asyncio.create_task(self.session.next())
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
                    await self.session.stop()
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
                    incoming = asyncio.create_task(self.session.next())
        finally:
            for task in (incoming, enter):
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def close(self):
        if self.session is not None:
            await self.session.close()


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
                start, end = vocab.span(text, selection)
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
                conflict = vocab.mapped_to(existing, source)
                if conflict is not None and conflict != target:
                    print(
                        f"Already maps to {conflict!r}; excluded. Use vocabulary add --force to change it."
                    )
                elif source == target:
                    print("Already spelled correctly; no rule needed.")
                else:
                    drafts[vocab.normalized(source)] = (source, text, start, end)
        if not drafts:
            print("No new corrections selected.")
            return 0
        entries = list(drafts.values())
        print("\nReview replacements:")
        for i, (source, text, start, end) in enumerate(entries, 1):
            print(f"{i}. {source!r} → {target!r}")
            print(f"   {text!r}\n   {(text[:start] + target + text[end:])!r}")
            if vocab.broad(source):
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
    if args.action == "term":
        if args.term_action == "add":
            await asyncio.to_thread(vocab.set_terms, file, add=[args.term])
        else:
            await asyncio.to_thread(vocab.set_terms, file, remove=[args.term])
        print(f"Saved {file}")
    elif args.action == "add":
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
