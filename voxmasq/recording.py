import asyncio
import contextlib
import time

from . import instructions
from .audio import frames
from .backends import BACKENDS, Transcript
from .config import choices
from .output import CaptureLive, CaptureOutput, LiveOutput, Output, plan, report
from .vocabulary import Replacer


def settle(corrector, text, settings, preset):
    """Take the corrected text of a dictation and the instructions that apply without
    being said; return the text to deliver, the instructions that act on its delivery
    in order, and what was heard: `spoken`, the `(name, phrase)` pairs said in spoken
    order, `preset`, the names of those that apply without being said, and `metrics`.

    Prompts already changed the text; what is left acts on delivery."""
    text, spoken = corrector.split(text)
    metrics = dict(corrector.metrics)
    return settle_actions(
        text, settings, preset, spoken, corrector.phrases, metrics, corrector.missed(spoken)
    )


def settle_actions(text, settings, preset, spoken, phrases, metrics, missed=False):
    """Apply local delivery rules equally to separate and one-pass correction."""
    if spoken:
        metrics["instructions"] = spoken
    actions = settings["instructions"]
    chosen = [actions[name] for name in spoken if name in actions]
    # An instruction both chosen and spoken applies once, where it was said.
    preset = {n: e for n, e in preset.items() if n not in spoken}
    if missed:
        # A prompt that missed part of the text, such as half a translation,
        # must not reach the application; the text is only copied.
        chosen.append({"insert": "clipboard"})
    if any(actions[name].get("discard") for name in spoken if name in actions):
        # Nothing is copied or sent, not even the chosen instructions' keys.
        metrics["discarded"] = True
        text, chosen, preset = "", [], {}
    # A dictation that heard nothing sends nothing, so chosen controls never play alone.
    if text or chosen:
        chosen = [*preset.values(), *chosen]
    else:
        preset = {}
    heard = {"spoken": phrases, "preset": list(preset), "metrics": metrics}
    return text, chosen, heard


def settle_one_pass(text, settings, preset, reported):
    """A model's list alone cannot trigger controls. Match the configured phrases too."""
    phrases = []
    text, spoken = instructions.resolve(
        text, settings["instructions"], heard=phrases, reported_names=reported
    )
    if [name for name, _ in phrases] != reported:
        raise RuntimeError("The reported instructions did not match the dictated words")
    return settle_actions(text, settings, preset, spoken, phrases, {})


def applied(catalog, chosen, heard):
    """The instructions that applied to a dictation, in the order they act: those that
    apply without being said, as `always` or `chosen` with the slot values given, then
    the spoken ones with their phrase and the words said for their slots."""
    found = []
    for name in heard["preset"]:
        source = "chosen" if name in chosen else "always"
        found.append({"name": name, "source": source, "slots": chosen.get(name, {})})
    seen = set()
    for name, phrase in heard["spoken"]:
        if name in seen:
            continue
        seen.add(name)
        entry = catalog.get(name, {})
        found.append(
            {
                "name": name,
                "source": "spoken",
                "phrase": phrase,
                "slots": instructions.slots(entry, phrase),
            }
        )
    return found


async def correct_text(config, text, *, names=(), mappings=None, terms=()):
    """Correct text as if it were the draft of a dictation that just stopped, with the
    instructions in `names` chosen; return what that dictation would deliver.

    It runs the configured engine even while the correction pass is off, sends the
    text to its provider, and delivers nothing."""
    from .correction import Corrector

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Give the text to correct")
    if len(text) > 16384:
        raise ValueError("The text to correct is limited to 16384 characters")
    from .vocabulary import replace

    config, preset = config.choose(names, correction=True)
    settings = config.corrector()
    mappings = mappings or {}
    # Like a recording's draft, the text gets replacements before correction.
    # Off the event loop: long text with few matches takes a while.
    draft = (await asyncio.to_thread(replace, text, mappings)).strip()
    corrector = Corrector(settings, terms=[*terms, *mappings.values()])
    started = time.monotonic()
    warm = None
    corrector.start()
    try:
        # A session that fails to start fails its chunk, which reports the error.
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(corrector.starting), settings["timeout_seconds"])
            warm = round(time.monotonic() - started, 3)
        corrected = await corrector.finish(draft)
    finally:
        await corrector.close()
    final, chosen, heard = settle(corrector, corrected, settings, preset)
    metrics = heard.pop("metrics")
    return {
        "text": final,
        "draft": draft,
        "instructions": applied(config.catalog(), choices(names), heard),
        "delivery": report(plan(config, final, chosen)),
        "discarded": bool(metrics.get("discarded")),
        "engine": settings["engine"],
        "model": settings["model"],
        "warm_seconds": warm,
        "metrics": metrics,
        "error": corrector.error,
    }


# What a correction check corrects: a short draft with a mistake to fix.
CHECK_TEXT = "this is a short check of the correction pass, it's fixes the grammar"


async def daemon_correction(path, text, names=(), term_lists=()):
    """Correct text in the running daemon, with its warm Codex server and settings.
    Returns its result, or None when no daemon runs or it uses another configuration
    file. Raises ValueError for a request it refuses and RuntimeError when it fails."""
    from .client import control

    request = {
        "command": "correct",
        "text": text,
        "with": list(names),
        "config_path": str(path.resolve()),
    }
    if term_lists:
        request["terms"] = list(term_lists)
    response = await control(request, optional=True)
    if response is None or response.get("code") == "config_path":
        return None
    if response.get("status") != "ok":
        message = response.get("message", "Correction failed")
        raise ValueError(message) if response.get("code") == "invalid" else RuntimeError(message)
    return response


async def local_correction(config, path, text, names=(), term_lists=()):
    """Correct text here, as the daemon would, with the vocabulary beside `path`."""
    from .correction import retire
    from .vocabulary import load as load_vocabulary
    from .vocabulary import path_for, selected_terms

    _, preset = config.choose(names, correction=True)
    selected = selected_terms(term_lists, preset, choices(names))
    vocab = await asyncio.to_thread(load_vocabulary, path_for(path))
    terms = vocab.resolve(selected)
    try:
        return await correct_text(
            config, text, names=names, mappings=vocab.replacements, terms=terms
        )
    finally:
        await retire()


async def run_correction(config, path, text, names=(), term_lists=()):
    """Correct text in the running daemon, or here when no daemon runs or it uses
    another configuration file."""
    result = await daemon_correction(path, text, names, term_lists)
    if result is not None:
        return result
    return await local_correction(config, path, text, names, term_lists)


async def daemon_suggest(path, topic, existing=(), count=40):
    """Ask the running daemon's correction engine for term suggestions, or None if
    no daemon runs or it uses another configuration file."""
    from .client import control

    request = {
        "command": "suggest",
        "topic": topic,
        "existing": list(existing),
        "count": count,
        "config_path": str(path.resolve()),
    }
    response = await control(request, optional=True)
    if response is None or response.get("code") == "config_path":
        return None
    if response.get("status") != "ok":
        message = response.get("message", "Term suggestion failed")
        raise ValueError(message) if response.get("code") == "invalid" else RuntimeError(message)
    return response.get("terms", [])


async def local_suggest(config, topic, existing=(), count=40):
    """Ask the configured correction engine here for term suggestions."""
    from .correction import retire, suggest_terms

    try:
        return await suggest_terms(config, topic, existing=existing, count=count)
    finally:
        await retire()


async def run_suggest(config, path, topic, existing=(), count=40):
    """Ask for term suggestions via the running daemon, or locally when unavailable."""
    result = await daemon_suggest(path, topic, existing=existing, count=count)
    if result is not None:
        return result
    return await local_suggest(config, topic, existing=existing, count=count)


async def record(
    config,
    backend,
    stop,
    state,
    *,
    sample=None,
    fast=False,
    seconds=60,
    mappings=None,
    terms=(),
    sink=None,
    indicator=None,
    on_draft=None,
    chosen=None,
    captured=False,
    on_text=None,
    on_final=None,
):
    """Record, recognize, correct, and deliver one dictation; return its metrics.

    `on_text` gets each version of the draft, and `on_final` the outcome before it is
    delivered: the final `text` and `draft`, the instructions heard as `settle`
    reports them, and the `delivery` it will make. When `captured`, the whole pipeline
    runs, but nothing is printed, copied, or sent to Keymasq."""
    spec = BACKENDS[config.backend]
    sample_rate = config.options().get("sample_rate", spec.sample_rate)
    seconds = min(seconds, spec.max_seconds)
    mappings = mappings or {}
    replacer = Replacer(mappings)
    # Spelling hints for recognition and correction. Terms come first because
    # backends may cap the list, and replacements apply regardless.
    hints = [*terms, *mappings.values()]
    started = time.monotonic()
    first_text = None
    audio_seconds = 0.0
    events = 0
    stop_reason = "stopped"
    success = False
    metrics = {}
    draft = ""
    snapshot = raw = None
    corrector = None
    settings = config.corrector() if sink is None else None
    if settings and not spec.one_pass:
        from .correction import Corrector

        corrector = Corrector(settings, terms=hints)
    # Without correction, text is typed while recording, as it is recognized.
    live = settings is None
    if sink is not None:
        output = sink
    elif captured:
        output = CaptureLive(config, (chosen or {}).values()) if live else CaptureOutput(config)
    else:
        output = LiveOutput(config, (chosen or {}).values()) if live else Output(config)

    def current():
        return snapshot if snapshot is not None else draft

    def emit(text):
        nonlocal first_text, events, snapshot, raw, draft
        if isinstance(text, Transcript):
            # Recompute vocabulary against the current version, never stale deltas.
            raw = text.text
            snapshot = Replacer(mappings).feed(raw, final=text.final)
            if live:
                output.replace(snapshot, final=text.final)
                if text.final and sink is None:
                    output.finish_dictation()
        elif text:
            piece = replacer.feed(text)
            draft += piece
            if live:
                output.append(piece)
        else:
            return
        if corrector:
            corrector.update(current(), audio_seconds)
        if isinstance(text, Transcript) and not raw:
            return
        first_text = first_text if first_text is not None else time.monotonic() - started
        events += 1
        if indicator:
            indicator.transcript(current())
        if on_text:
            on_text(current())

    def ready(reason=None):
        nonlocal stop_reason
        if reason:
            stop_reason = reason
        else:
            state("recording")

    source = None
    first_chunk = None
    # Monotonic times of each step after stop, in order, for the `timeline` metric.
    marks = {}
    stop_watch = None

    def capture(buffer_seconds=5):
        return frames(
            config.microphone,
            stop,
            config.options().get("chunk_ms", 160),
            seconds,
            ready,
            sample=sample,
            fast=fast,
            buffer_seconds=buffer_seconds,
            sample_rate=sample_rate,
        )

    async def send(pcm):
        nonlocal audio_seconds
        if live and output.error:
            raise output.error
        await asyncio.wait_for(backend.send(pcm), 30)
        audio_seconds += len(pcm) / (sample_rate * 4)
        if indicator:
            indicator.audio(pcm, sample_rate)
        # Audio time passes in pauses too, so finished sentences become stable.
        if corrector:
            corrector.update(current(), audio_seconds)

    try:
        if stop.is_set():
            raise asyncio.CancelledError
        stop_watch = asyncio.create_task(stop.wait())
        stop_watch.add_done_callback(lambda _: marks.setdefault("stop", time.monotonic()))
        if corrector:
            corrector.start()
        # Buffer at most one recording while loading a model or opening a session.
        # Starting the generator opens capture and starts its independent producer.
        if spec.capture_during_begin or (spec.capture_during_prepare and not backend.ready):
            source = capture(buffer_seconds=seconds)
            first_chunk = asyncio.create_task(anext(source, None))
        # The overlay says so while a local model loads, which can take seconds.
        loading = indicator is not None and spec.capture_during_prepare and not backend.ready
        if loading:
            indicator.loading(True)
        try:
            await backend.prepare()
        finally:
            if loading:
                indicator.loading(False)
        await output.open()
        if spec.one_pass:
            await backend.begin(
                emit, terms=hints, catalog=settings["instructions"] if settings else None
            )
        elif spec.term_hints:
            await backend.begin(emit, terms=hints)
        else:
            await backend.begin(emit)
        if source is None:
            if stop.is_set():
                raise asyncio.CancelledError
            source = capture()
        else:
            pcm = await first_chunk
            if pcm is not None:
                await send(pcm)
        async for pcm in source:
            await send(pcm)
        # Capture that ends on its own, at the length limit, stops here.
        marks.setdefault("stop", time.monotonic())
        marks["audio_closed"] = time.monotonic()
        state("flushing")
        try:
            metrics = await asyncio.wait_for(backend.finish(), spec.flush_timeout)
        except TimeoutError as error:
            if str(error):
                raise
            raise RuntimeError(f"{config.backend} did not finish dictation in time") from None
        marks["draft_final"] = time.monotonic()
        if snapshot is None:
            tail = replacer.finish()
            draft += tail
        else:
            snapshot = Replacer(mappings).feed(raw, final=True)
        if on_draft:
            on_draft(current().strip())
        if live:
            if snapshot is None:
                output.append(tail)
            else:
                output.replace(snapshot, final=True)
            if sink is None:
                output.finish_dictation()
            state("draining")
            if sink is None:
                await output.play_after()
            else:
                await output.drain()
            marks["delivered"] = time.monotonic()
            if sink is None and not captured and config.output == "stdout":
                print(flush=True)
            if on_final:
                final = current().strip()
                heard = {"spoken": [], "preset": list(chosen or {}) if final else []}
                on_final({"text": final, "draft": final, **heard, "delivery": output.describe()})
        else:
            text = draft_text = current().strip()
            # Instructions chosen at start, and those that always apply, count as said
            # first, so spoken ones override them; an empty recording sends nothing.
            preset, chosen, heard = chosen or {}, [], {"spoken": [], "preset": []}
            if spec.one_pass:
                text, chosen, heard = settle_one_pass(text, settings, preset, backend.spoken)
                metrics.update(heard.pop("metrics"))
            elif text:
                state("correcting")
                text = await corrector.finish(current())
                if rest := corrector.rest:
                    marks["correction_sent"] = rest.sent
                    marks["first_token"] = rest.first_token
                marks["correction_done"] = time.monotonic()
                text, chosen, heard = settle(corrector, text, settings, preset)
                metrics.update(heard.pop("metrics"))
            delivery = output.describe(text, chosen) if on_final else None
            if on_final:
                on_final({"text": text, "draft": draft_text, **heard, "delivery": delivery})
            state("draining")
            await output.deliver(text, chosen)
            marks["delivered"] = time.monotonic()
            if output.inserted:
                metrics["insert"] = output.inserted
            if output.warning:
                metrics["delivery_warning"] = output.warning
                if on_final and delivery:
                    on_final(
                        {
                            "delivery": {
                                **delivery,
                                "mode": output.inserted or delivery["mode"],
                                "copy": output.copied,
                                "paste_shortcut": None,
                            }
                        }
                    )
        success = True
        return {
            "audio_seconds": round(audio_seconds, 3),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "first_text_seconds": round(first_text, 3) if first_text is not None else None,
            "characters": output.chars,
            "text_events": events,
            "stop_reason": stop_reason,
            "timeline": {
                step: round(at - marks["stop"], 3)
                for step, at in marks.items()
                if step != "stop" and at is not None
            },
            **metrics,
        }
    finally:
        stop.set()
        if stop_watch:
            stop_watch.cancel()
        if first_chunk:
            first_chunk.cancel()
            await asyncio.gather(first_chunk, return_exceptions=True)
        if source:
            await source.aclose()
        if not success:
            await backend.cancel()
        if corrector:
            await corrector.close()
        await output.close()
