import importlib.util
from pathlib import Path
from types import SimpleNamespace

from voxmasq.config import Config
from voxmasq.daemon import timing

spec = importlib.util.spec_from_file_location(
    "latency", Path(__file__).parent.parent / "scripts" / "latency.py"
)
latency = importlib.util.module_from_spec(spec)
spec.loader.exec_module(latency)


def test_report_reads_the_done_line_the_daemon_logs():
    config = Config(
        backend="qwen-local",
        correction={"engine": "pi", "model": "anthropic/claude-sonnet-5-5", "reasoning": "low"},
    )
    backend = SimpleNamespace(model="1.7b", device="gpu")
    result = {
        "audio_seconds": 2.964,
        "timeline": {
            "audio_closed": 0.002,
            "draft_final": 0.117,
            "correction_sent": 0.118,
            "first_token": 0.644,
            "correction_done": 0.719,
            "delivered": 0.934,
        },
        "correction_waited_for": "turn",
        "correction_rest_characters": 47,
        "correction_tokens": {"input": 3185, "cached": 3154, "output": 23, "reasoning": 80},
    }
    line = f"Voxmasq: {timing(config, result, backend=backend)}"
    assert line == (
        "Voxmasq: done asr=qwen-local(1.7b,gpu) corr=pi(anthropic/claude-sonnet-5-5,low) "
        "audio=2.96s close=2ms draft=115ms wait=1ms waited=turn ttft=526ms gen=75ms "
        "deliver=215ms total=934ms rest=47ch tok=3185in/3154c/23out/80r"
    )
    [(setup, fields)] = latency.entries([line])
    assert setup == "asr=qwen-local(1.7b,gpu)  corr=pi(anthropic/claude-sonnet-5-5,low)"
    assert fields == {
        "close": 2.0,
        "draft": 115.0,
        "wait": 1.0,
        "waited": "turn",
        "ttft": 526.0,
        "gen": 75.0,
        "deliver": 215.0,
        "total": 934.0,
        "audio": 2.96,
        "rest": 47.0,
        "input_tokens": 3185,
        "cached_tokens": 3154,
        "output_tokens": 23,
        "reasoning_tokens": 80,
    }


def test_done_line_covers_uncorrected_and_missing_first_token():
    uncorrected = Config(backend="voxtral-api", backends={"voxtral-api": {"region": "eu"}})
    line = f"Voxmasq: {timing(uncorrected, {'audio_seconds': 1.5, 'timeline': {'audio_closed': 0.005, 'draft_final': 0.125, 'delivered': 0.145}}, correction=False)}"
    assert line == (
        "Voxmasq: done asr=voxtral-api(eu) corr=off audio=1.50s "
        "close=5ms draft=120ms deliver=20ms total=145ms"
    )
    [(setup, fields)] = latency.entries([line])
    assert setup == "asr=voxtral-api(eu)  corr=off"
    assert fields == {"audio": 1.5, "close": 5.0, "draft": 120.0, "deliver": 20.0, "total": 145.0}

    no_delta = Config(
        backend="qwen-local",
        backends={"qwen-local": {"model": "0.6b", "device": "cpu"}},
        correction={"engine": "codex", "speed": "fast"},
    )
    line = f"Voxmasq: {timing(no_delta, {'audio_seconds': 0.0, 'timeline': {'audio_closed': 0.001, 'draft_final': 0.051, 'correction_sent': 0.052, 'correction_done': 0.552, 'delivered': 0.602}})}"
    assert "corr=codex(gpt-6.1-terra,low,fast)" in line
    assert "turn=500ms" in line
    [(setup, fields)] = latency.entries([line])
    assert setup == "asr=qwen-local(0.6b,cpu)  corr=codex(gpt-6.1-terra,low,fast)"
    assert fields["turn"] == 500.0
    assert latency.fmt(0.0, 2) == "0"
