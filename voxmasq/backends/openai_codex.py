"""One complete recording per ephemeral Codex thread, using a ChatGPT login."""

import asyncio
import base64
import io
import shutil
import wave

from .. import correction, engines
from ..audio import float_to_pcm16
from ..locations import tool
from ..process import terminate
from . import Transcript
from .openai_responses import parse_dictation, prompt

LOGIN = "Run codex login and sign in with ChatGPT to use openai-codex"
START_TIMEOUT = 20


def accepts_audio(model):
    return "audio" in (model.get("inputModalities") or [])


async def audio_models(command, current=None):
    """Codex's audio models and their speeds for this ChatGPT login."""
    try:
        async with asyncio.timeout(engines.TIMEOUT_SECONDS):
            models, info = await engines.read_codex(command)
    except TimeoutError:
        raise RuntimeError("Codex did not list its models in time") from None
    except FileNotFoundError:
        raise RuntimeError("Install Codex or set backends.openai-codex.command") from None
    if ((info or {}).get("account") or {}).get("type") != "chatgpt":
        raise RuntimeError(LOGIN)
    entries = engines.codex_entries(m for m in models if accepts_audio(m))
    return {
        entry["id"]: {key: entry[key] for key in ("id", "name", "speeds")}
        for entry in entries
        if not entry["hidden"] or entry["id"] == current
    }


def wav(pcm):
    payload = io.BytesIO()
    with wave.open(payload, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes(pcm)
    return payload.getvalue()


async def encoder():
    """When available, encode during capture to reduce upload time at key release."""
    try:
        return await correction.spawn(
            [
                tool("ffmpeg"),
                "-nostdin",
                "-v",
                "error",
                "-f",
                "s16le",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-c:a",
                "libopus",
                "-b:a",
                "24k",
                "-application",
                "voip",
                "-f",
                "ogg",
                "pipe:1",
            ]
        )
    except OSError:
        return None


class Backend:
    name = "openai-codex"

    def __init__(self, options):
        self.command = options["command"]
        self.model = options["model"]
        self.speed = options["speed"]
        self.ready = False
        self.server = self.session = self.encoder = None

    def validate(self):
        if not shutil.which(self.command):
            raise ValueError("Install Codex or set backends.openai-codex.command")
        if not (correction.codex_home() / "auth.json").is_file():
            raise ValueError(LOGIN)

    async def prepare(self):
        self.validate()
        self.ready = True

    async def check(self):
        models = await audio_models(self.command, self.model)
        if self.model not in models:
            raise ValueError(f"Codex does not list {self.model} for audio input")

    async def _check_login(self):
        info = await self.server.request("account/read", {"refreshToken": False})
        if (info.get("account") or {}).get("type") != "chatgpt":
            raise RuntimeError(LOGIN)

    async def begin(self, emit, terms=(), *, catalog=None):
        self.emit = emit
        self.catalog = catalog or {}
        self.spoken = []
        self.pcm = bytearray()
        try:
            async with asyncio.timeout(START_TIMEOUT):
                await self._ensure_server()
                await self._check_login()
                settings = {"model": self.model, "speed": self.speed, "reasoning": "low"}
                self.session = correction.CodexSession(
                    settings, prompt(terms, self.catalog), warmup=False
                )
                await self.session.start(server=self.server)
                self.encoder = await encoder()
        except TimeoutError:
            # Keep the configured backend ready so the daemon accepts the next recording.
            await self.cancel()
            await self._retire()
            raise RuntimeError("Codex did not start dictation in time") from None

    async def _ensure_server(self):
        # The text-only engine can change models independently. Keep its process
        # separate so a vocabulary suggestion can't retire the audio server.
        if self.server and (
            self.server.reader.done() or self.server.served >= correction.CODEX_THREADS
        ):
            await self._retire()
        if self.server is None:
            server = correction.CodexServer(self.command, self.model)
            try:
                await server.start()
                if not any(
                    self.model in (m.get("model"), m.get("id")) and accepts_audio(m)
                    for m in server.models
                ):
                    raise RuntimeError(f"Codex does not list {self.model} for audio input")
            except BaseException:
                await server.close()
                raise
            self.server = server

    async def send(self, pcm):
        audio = float_to_pcm16(pcm)
        # Keep the bounded recording as a fallback for ffmpeg builds without libopus.
        self.pcm.extend(audio)
        if self.encoder:
            try:
                self.encoder.stdin.write(audio)
                await self.encoder.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                await self._stop_encoder()

    async def _stop_encoder(self):
        if self.encoder:
            self.encoder.stdin.close()
            await terminate(self.encoder)
            self.encoder = None

    async def _audio(self):
        if self.encoder:
            self.encoder.stdin.close()
            try:
                async with asyncio.timeout(2):
                    data = await self.encoder.stdout.read()
                    if await self.encoder.wait() == 0 and data.startswith(b"OggS"):
                        return "ogg", data
            except TimeoutError:
                await self._stop_encoder()
        return "wav", wav(self.pcm)

    async def finish(self):
        try:
            return await self._finish()
        except (asyncio.CancelledError, TimeoutError):
            # The recording deadline cancels this coroutine. A live reader
            # doesn't mean the server is still answering RPCs.
            await self._retire()
            raise

    async def _finish(self):
        try:
            if len(self.pcm) < 3200:
                return {}
            fmt, data = await self._audio()
            # Verify the active login immediately before sending any audio. Never
            # silently spend API credits if Codex was switched to key auth.
            await self._check_login()
            url = f"data:audio/{fmt};base64," + base64.b64encode(data).decode()
            try:
                reply = await self.session.ask_audio(url)
            except RuntimeError:
                raise RuntimeError(
                    f"Codex audio turn failed. Check Codex version and access to {self.model}"
                ) from None
            text, self.spoken = parse_dictation(reply, self.catalog)
            self.emit(Transcript(text, final=True))
            return {"openai_tier": self.session.tier, "audio_format": fmt, "audio_bytes": len(data)}
        finally:
            await self.cancel()

    async def cancel(self):
        self.pcm = self.catalog = self.emit = None
        await self._stop_encoder()
        session, self.session = self.session, None
        if session and not await session.close():
            await self._retire()

    async def _retire(self):
        server, self.server = self.server, None
        if server:
            await server.close()

    async def close(self):
        await self.cancel()
        await self._retire()
        self.ready = False
