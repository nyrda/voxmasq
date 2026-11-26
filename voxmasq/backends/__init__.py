"""Built-in backend descriptors. Runtime adapters are imported only when selected."""

from dataclasses import dataclass
from importlib import import_module


@dataclass(frozen=True)
class Transcript:
    """Complete, revisable recording text, rather than an append-only delta."""

    text: str
    final: bool = False


@dataclass(frozen=True)
class Field:
    label: str
    default: object
    choices: tuple = ()
    secret: bool = False
    minimum: int = 1


@dataclass(frozen=True)
class BackendSpec:
    name: str
    description: str
    module: str
    fields: dict
    max_seconds: int = 60
    flush_timeout: int = 30
    capture_during_prepare: bool = False
    capture_during_begin: bool = False
    # Capture rate for backends without a sample_rate setting.
    sample_rate: int = 16000
    # begin() also accepts vocabulary and correction terms as recognition hints.
    term_hints: bool = False
    api_key_env: str = ""
    # Hosted backends: who runs the model, and where to create a key.
    provider: str = ""
    key_url: str = ""

    def create(self, config):
        return import_module(self.module).Backend(config.options(self.name))


BACKENDS = {
    "inworld-api": BackendSpec(
        "inworld-api",
        "Inworld STT-1 realtime hosted by Inworld",
        "voxmasq.backends.inworld",
        {
            "api_key_file": Field("API key (Basic / Base64 credentials)", "", secret=True),
            "chunk_ms": Field("Audio chunk milliseconds", 80, (80, 160)),
        },
        flush_timeout=60,
        capture_during_begin=True,
        term_hints=True,
        api_key_env="INWORLD_API_KEY",
        provider="Inworld",
        key_url="https://docs.inworld.ai/administration/api-keys",
    ),
    "vercel-api": BackendSpec(
        "vercel-api",
        "Streaming transcription models through Vercel AI Gateway",
        "voxmasq.backends.vercel",
        {
            "api_key_file": Field("API key", "", secret=True),
            "model": Field("Streaming model", "microsoft/mai-transcribe-2-streaming"),
            "chunk_ms": Field("Audio chunk milliseconds", 80, (80, 160)),
            "sample_rate": Field("Audio sample rate Hz", 16000, (16000, 24000)),
        },
        flush_timeout=60,
        capture_during_begin=True,
        api_key_env="AI_GATEWAY_API_KEY",
        provider="Vercel AI Gateway",
        key_url="https://vercel.com/docs/ai-gateway",
    ),
    "openai-api": BackendSpec(
        "openai-api",
        "GPT Live Transcribe realtime hosted by OpenAI",
        "voxmasq.backends.openai_api",
        {
            "api_key_file": Field("API key", "", secret=True),
            "chunk_ms": Field("Audio chunk milliseconds", 80, (80, 160)),
        },
        flush_timeout=60,
        capture_during_begin=True,
        # Realtime transcription sessions accept 24 kHz PCM only.
        sample_rate=24000,
        term_hints=True,
        api_key_env="OPENAI_API_KEY",
        provider="OpenAI",
        key_url="https://platform.openai.com/api-keys",
    ),
    "qwen-local": BackendSpec(
        "qwen-local",
        "Qwen3-ASR 1.7B or 0.6B through llama.cpp on Vulkan, CUDA (qwen-cuda package), or the CPU",
        "voxmasq.backends.qwen",
        {
            "chunk_ms": Field("Audio chunk milliseconds", 160, (160, 320, 640)),
            "idle_timeout_seconds": Field(
                "Unload after idle seconds (0 keeps loaded)", 0, minimum=0
            ),
            "model": Field("Model (auto, 1.7b, 0.6b)", "auto", ("auto", "1.7b", "0.6b")),
            "device": Field("Device (auto, gpu, cpu)", "auto", ("auto", "gpu", "cpu")),
            "threads": Field("CPU threads (0 uses half the hardware threads)", 0, minimum=0),
        },
        capture_during_prepare=True,
        term_hints=True,
    ),
    "voxtral-api": BackendSpec(
        "voxtral-api",
        "Voxtral Mini Transcribe Realtime 3 hosted by Mistral",
        "voxmasq.backends.api",
        {
            "api_key_file": Field("API key", "", secret=True),
            "region": Field("Endpoint region (global, eu, us)", "global", ("global", "eu", "us")),
        },
        flush_timeout=60,
        capture_during_begin=True,
        term_hints=True,
        api_key_env="MISTRAL_API_KEY",
        provider="Mistral",
        key_url="https://console.mistral.ai/",
    ),
    "muse-api": BackendSpec(
        "muse-api",
        "Muse Voice Transcribe hosted by Meta",
        "voxmasq.backends.muse",
        {
            "api_key_file": Field("API key", "", secret=True),
            "chunk_ms": Field("Audio chunk milliseconds", 80, (80, 160)),
            "sample_rate": Field("Audio sample rate Hz", 24000, (16000, 24000)),
        },
        flush_timeout=60,
        capture_during_begin=True,
        api_key_env="META_API_KEY",
        provider="Meta",
        key_url="https://dev.meta.ai/",
    ),
}
