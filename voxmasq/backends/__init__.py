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
    # begin() also accepts vocabulary and correction terms as recognition hints.
    term_hints: bool = False
    api_key_env: str = ""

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
    ),
    "qwen-local": BackendSpec(
        "qwen-local",
        "Qwen3-ASR 1.7B on ROCm for AMD RDNA 3 or newer, or CUDA (qwen-cuda package)",
        "voxmasq.backends.qwen",
        {
            "chunk_ms": Field("Audio chunk milliseconds", 160, (160, 320, 640)),
            "idle_timeout_seconds": Field(
                "Unload after idle seconds (0 keeps loaded)", 0, minimum=0
            ),
        },
        capture_during_prepare=True,
        term_hints=True,
    ),
    "voxtral-local": BackendSpec(
        "voxtral-local",
        "Voxtral Mini Realtime 4B Q4_K on Vulkan (voxtral package)",
        "voxmasq.backends.local",
        {
            "chunk_ms": Field("Audio chunk milliseconds", 160, (160, 320, 640)),
            "threads": Field("CPU threads", 4),
            "transcription_delay_ms": Field(
                "Transcription delay milliseconds (lower trades accuracy for speed)",
                480,
                (*range(80, 1201, 80), 2400),
            ),
            "idle_timeout_seconds": Field(
                "Unload after idle seconds (0 keeps loaded)", 0, minimum=0
            ),
        },
        capture_during_prepare=True,
    ),
    "voxtral-api": BackendSpec(
        "voxtral-api",
        "Voxtral realtime hosted by Mistral",
        "voxmasq.backends.api",
        {"api_key_file": Field("API key", "", secret=True)},
        flush_timeout=60,
        capture_during_begin=True,
        api_key_env="MISTRAL_API_KEY",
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
    ),
}
