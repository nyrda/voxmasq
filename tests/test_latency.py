import importlib.util
from pathlib import Path

from voxmasq.daemon import timing

spec = importlib.util.spec_from_file_location(
    "latency", Path(__file__).parent.parent / "scripts" / "latency.py"
)
latency = importlib.util.module_from_spec(spec)
spec.loader.exec_module(latency)


def test_report_reads_the_timing_the_daemon_logs():
    result = {
        "audio_seconds": 12.5,
        "timeline": {"audio_closed": 0.031, "draft_final": 0.15, "delivered": 0.9},
        "correction_waited_for": "turn",
        "correction_rest_characters": 42,
        "correction_tokens": {"input": 2100, "cached": 2000, "output": 96, "reasoning": 80},
    }
    log = [
        "Voxmasq: dictation qwen-local; correction pi, model m, reasoning low",
        f"Voxmasq: {timing(result)}",
    ]
    [(setup, fields)] = latency.entries(log)
    assert setup == "dictation qwen-local; correction pi, model m, reasoning low"
    assert fields == {
        "audio_closed": "0.031",
        "draft_final": "0.15",
        "delivered": "0.9",
        "audio_seconds": "12.5",
        "waited_for": "turn",
        "rest_characters": "42",
        "input_tokens": "2100",
        "cached_tokens": "2000",
        "output_tokens": "96",
        "reasoning_tokens": "80",
    }
