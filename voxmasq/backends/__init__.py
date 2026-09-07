"""Built-in backend descriptors. Runtime adapters are imported only when selected."""

from dataclasses import dataclass
from importlib import import_module


@dataclass(frozen=True)
class Field:
    label: str
    default: object
    choices: tuple = ()
    secret: bool = False


@dataclass(frozen=True)
class BackendSpec:
    name: str
    description: str
    module: str
    fields: dict
    max_seconds: int = 60
    flush_timeout: int = 30

    def create(self, config):
        return import_module(self.module).Backend(config.options(self.name))


BACKENDS = {
    "voxtral-local": BackendSpec(
        "voxtral-local",
        "Voxtral Mini Realtime 4B Q4_K on Vulkan",
        "voxmasq.backends.local",
        {
            "chunk_ms": Field("Audio chunk milliseconds", 160, (160, 320, 640)),
            "threads": Field("CPU threads", 4),
        },
    ),
    "voxtral-api": BackendSpec(
        "voxtral-api",
        "Voxtral realtime hosted by Mistral",
        "voxmasq.backends.api",
        {"api_key_file": Field("API key", "", secret=True)},
        flush_timeout=60,
    ),
}
