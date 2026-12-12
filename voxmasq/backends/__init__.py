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
    # The model it transcribes with, as its maker names it: for a backend with a
    # `model` setting, the default model's name.
    model_name: str = ""
    # Hosted backends: who runs the model, where to create a key, and the provider's
    # console when that is another page.
    provider: str = ""
    key_url: str = ""
    console_url: str = ""
    # The backend can apply the recording's instructions in the audio request.
    one_pass: bool = False

    @property
    def console(self):
        return self.console_url or self.key_url

    def create(self, config):
        return import_module(self.module).Backend(config.options(self.name))


OPENAI_AUDIO_MODEL = Field("Audio model ID", "gpt-6.3-astra")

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
        model_name="STT-1",
        provider="Inworld",
        key_url="https://docs.inworld.ai/administration/api-keys",
        console_url="https://platform.inworld.ai/",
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
            # Google's models only.
            "mode": Field("Transcription (verbatim, smart)", "verbatim", ("verbatim", "smart")),
        },
        flush_timeout=60,
        capture_during_begin=True,
        # Google's models take them as custom vocabulary; others ignore them.
        term_hints=True,
        api_key_env="AI_GATEWAY_API_KEY",
        model_name="MAI-Transcribe-2-Streaming",
        provider="Vercel AI Gateway",
        key_url="https://vercel.com/docs/ai-gateway",
        console_url="https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai-gateway%2Fapi-keys&title=AI+Gateway+API+Keys",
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
        model_name="GPT Live Transcribe",
        provider="OpenAI",
        key_url="https://platform.openai.com/api-keys",
    ),
    "openai-responses": BackendSpec(
        "openai-responses",
        "OpenAI Responses API with one-pass correction at stop",
        "voxmasq.backends.openai_responses",
        {
            "model": OPENAI_AUDIO_MODEL,
            "api_key_file": Field("API key", "", secret=True),
            "speed": Field("Service tier", "standard", ("standard", "fast")),
        },
        flush_timeout=60,
        capture_during_begin=True,
        term_hints=True,
        api_key_env="OPENAI_API_KEY",
        model_name="GPT-6.3 Astra",
        provider="OpenAI Responses",
        key_url="https://platform.openai.com/api-keys",
        one_pass=True,
    ),
    "openai-codex": BackendSpec(
        "openai-codex",
        "OpenAI via Codex's ChatGPT login, one audio turn at stop",
        "voxmasq.backends.openai_codex",
        {
            "model": OPENAI_AUDIO_MODEL,
            "command": Field("Codex executable", "codex"),
            "speed": Field("Service tier", "standard", ("standard", "fast", "ultrafast")),
        },
        flush_timeout=60,
        capture_during_begin=True,
        term_hints=True,
        model_name="GPT-6.3 Astra",
        provider="OpenAI via Codex",
        one_pass=True,
    ),
    "gemini-api": BackendSpec(
        "gemini-api",
        "Gemini Transcribe Live 1 hosted by Google",
        "voxmasq.backends.gemini",
        {
            "api_key_file": Field("API key", "", secret=True),
            "chunk_ms": Field("Audio chunk milliseconds", 100, (80, 100, 160)),
            "mode": Field("Transcription (verbatim, smart)", "verbatim", ("verbatim", "smart")),
        },
        flush_timeout=60,
        capture_during_begin=True,
        term_hints=True,
        api_key_env="GEMINI_API_KEY",
        model_name="Gemini Transcribe Live 1",
        provider="Google",
        key_url="https://aistudio.google.com/api-keys",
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
        model_name="Qwen3-ASR",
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
        model_name="Voxtral Mini Transcribe Realtime 3",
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
        model_name="Muse Voice Transcribe",
        provider="Meta",
        key_url="https://dev.meta.ai/",
    ),
}


def model_name(name, options=None, names=None):
    """The model `name` transcribes with: its descriptor's `model_name`, or for a
    backend whose `model` setting is not its default, that model's name in `names`,
    such as a catalog's, else its ID. qwen-local's `model` is a size, not a name."""
    spec = BACKENDS[name]
    field = spec.fields.get("model")
    if field is None or name == "qwen-local" or options is None:
        return spec.model_name
    model = options.get("model", field.default)
    if model == field.default:
        return spec.model_name
    return (names or {}).get(model) or model
