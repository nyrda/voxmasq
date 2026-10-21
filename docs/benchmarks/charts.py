"""Render the benchmark charts in docs/images from results-2026-10-09.json, with the
backends benchmarked again in results-2026-10-20.json.

    python3 docs/benchmarks/charts.py

Each chart is written twice, for GitHub's light and dark themes; the docs pick one with
<picture>. Blue is always what Voxmasq delivers, and orange what it improves on: the
uncorrected draft, or transcribing only after you stop.
"""

import json
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
DATA = json.loads((HERE / "results-2026-10-09.json").read_text())
LATER = json.loads((HERE / "results-2026-10-20.json").read_text())
IMAGES = HERE.parent / "images"

THEMES = {
    "light": {
        "ink": "#1f2328",
        "muted": "#59636e",
        "grid": "#d1d9e0",
        "draft": "#eb6834",
        "corrected": "#2a78d6",
        "surface": "#ffffff",
    },
    "dark": {
        "ink": "#f0f6fc",
        "muted": "#9198a1",
        "grid": "#3d444d",
        "draft": "#d95926",
        "corrected": "#3987e5",
        "surface": "#0d1117",
    },
}
FONT = 'font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"'
BACKENDS = {
    "qwen-local": "qwen-local",
    "voxtral-api": "voxtral-api, Realtime 3",
    "muse-api": "muse-api",
    "inworld-api": "inworld-api",
    "vercel-api": "vercel-api, MAI-Transcribe-2",
}


def text(x, y, value, size=13, fill="ink", anchor="start", weight=400, halo=False):
    # A halo in the surface color keeps value labels readable where they cross gridlines.
    ring = ' stroke="{surface}" stroke-width="4" paint-order="stroke"' if halo else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{{{fill}}}" '
        f'text-anchor="{anchor}" font-weight="{weight}"{ring}>{escape(value)}</text>'
    )


def bar(x, y, width, height, fill):
    # Square at the baseline, 4px rounded at the data end.
    r = min(4, width / 2, height / 2)
    return (
        f'<path d="M{x:.1f},{y:.1f} h{width - r:.1f} a{r},{r} 0 0 1 {r},{r} '
        f'v{height - 2 * r:.1f} a{r},{r} 0 0 1 -{r},{r} h-{width - r:.1f} z" fill="{{{fill}}}"/>'
    )


def legend(x, y, draft="Uncorrected draft", corrected="After the correction pass"):
    # About 6px per character at 12px, plus the swatch and a gap.
    second = x + 16 + len(draft) * 6 + 24
    return "".join(
        [
            f'<circle cx="{x + 5}" cy="{y - 4}" r="5" fill="{{draft}}"/>',
            text(x + 16, y, draft, 12, "muted"),
            f'<circle cx="{second + 5:.1f}" cy="{y - 4}" r="5" fill="{{corrected}}"/>',
            text(second + 16, y, corrected, 12, "muted"),
        ]
    )


def svg(width, height, title, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" {FONT}><title>{escape(title)}</title>'
        f"{body}</svg>\n"
    )


def backends_chart():
    # The current runtimes and models: qwen-local on its llama.cpp worker and Realtime 3
    # with context bias. The results also hold voxtral-local, which Voxmasq no longer ships.
    later = {
        "qwen-local": next(r for r in LATER["qwen_local"] if r["runtime"].startswith("llama.cpp")),
        "voxtral-api": next(
            r for r in LATER["voxtral_api"]
            if r["context_bias"] and r["endpoint"] == "global" and "corrected_wer" in r
        ),
    }
    rows = [*({"backend": name, **row} for name, row in later.items())]
    rows += [row for row in DATA["backends"] if row["backend"] in BACKENDS and row["backend"] not in later]
    left, right, top, step = 210, 40, 78, 34
    width = 720
    height = top + step * len(rows) + 46
    scale = (width - left - right) / 12
    parts = [
        text(0, 22, "Word error rate by speech backend", 17, weight=600),
        text(0, 42, "90 dictations in English and German; lower is better", 12, "muted"),
        legend(0, 64),
    ]
    for tick in range(0, 13, 2):
        x = left + tick * scale
        parts.append(
            f'<line x1="{x:.1f}" y1="{top - 8}" x2="{x:.1f}" y2="{top + step * len(rows) - 8}" '
            f'stroke="{{grid}}" stroke-width="1"/>'
        )
        parts.append(text(x, top + step * len(rows) + 8, f"{tick}%", 11, "muted", "middle"))
    for i, row in enumerate(rows):
        y = top + i * step + 8
        draft, fixed = left + row["draft_wer"] * scale, left + row["corrected_wer"] * scale
        parts += [
            text(left - 14, y + 4, BACKENDS[row["backend"]], 13, anchor="end"),
            f'<line x1="{fixed:.1f}" y1="{y}" x2="{draft:.1f}" y2="{y}" stroke="{{grid}}" '
            f'stroke-width="2" stroke-linecap="round"/>',
            f'<circle cx="{draft:.1f}" cy="{y}" r="6" fill="{{draft}}" stroke="{{surface}}" '
            f'stroke-width="2"/>',
            f'<circle cx="{fixed:.1f}" cy="{y}" r="6" fill="{{corrected}}" stroke="{{surface}}" '
            f'stroke-width="2"/>',
            text(draft + 12, y + 4, f"{row['draft_wer']:.1f}%", 12, "muted", halo=True),
            text(fixed - 12, y + 4, f"{row['corrected_wer']:.1f}%", 12, "ink", "end", 600, True),
        ]
    parts.append(
        text(0, height - 6, "Correction with GPT-6.1 Sol, the default. Voxmasq benchmark, "
             "October 2026.", 11, "muted")
    )
    return width, height, "Word error rate by speech backend, before and after correction", parts


def models_chart():
    models = [m for m in DATA["models"] if m["median_seconds"] is not None]
    models.sort(key=lambda m: (-m["pass"], m["median_seconds"]))
    width, label_w, gap = 860, 330, 40
    panel = (width - label_w - gap - 40) / 2
    top, step, thick = 92, 28, 14
    rows = len(models) + 1
    height = top + step * rows + 50
    pass_x, time_x = label_w, label_w + panel + gap
    pass_scale, time_scale = panel / 100, panel / 4
    parts = [
        text(0, 22, "Correction models compared", 17, weight=600),
        text(0, 42, "Same 455 drafts for every model; one correction each", 12, "muted"),
        text(pass_x, 74, "Dictations fully right", 12, "muted", weight=600),
        text(time_x, 74, "Seconds after you stop, median", 12, "muted", weight=600),
    ]
    bottom = top + step * rows - 6
    for tick in (0, 25, 50, 75, 100):
        x = pass_x + tick * pass_scale
        parts.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{bottom}" '
                     f'stroke="{{grid}}" stroke-width="1"/>')
        parts.append(text(x, bottom + 16, f"{tick}%", 11, "muted", "middle"))
    for tick in range(5):
        x = time_x + tick * time_scale
        parts.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{bottom}" '
                     f'stroke="{{grid}}" stroke-width="1"/>')
        parts.append(text(x, bottom + 16, f"{tick} s", 11, "muted", "middle"))
    rows = [*models, None]
    for i, m in enumerate(rows):
        y = top + i * step
        mid = y + thick / 2 + 4
        if m is None:
            score = DATA["no_correction"]["pass"]
            parts += [
                text(label_w - 14, mid, "No correction", 13, anchor="end", weight=600),
                bar(pass_x, y, score * pass_scale, thick, "draft"),
                text(pass_x + score * pass_scale + 6, mid, f"{score:.0f}%", 12, "muted", halo=True),
            ]
            continue
        name = f"{m['label']} · {m['access'].replace('OpenRouter API, ', 'OpenRouter, ')}"
        if m["id"] == "gpt-6.1-sol/low/fast":
            name += " (default)"
        seconds = m["median_seconds"]
        parts += [
            text(label_w - 14, mid, name, 13, anchor="end"),
            bar(pass_x, y, m["pass"] * pass_scale, thick, "corrected"),
            text(pass_x + m["pass"] * pass_scale + 6, mid, f"{m['pass']:.0f}%", 12, "muted",
                 halo=True),
            bar(time_x, y, seconds * time_scale, thick, "corrected"),
            text(time_x + seconds * time_scale + 6, mid, f"{seconds:.1f}", 12, "muted",
                 halo=True),
        ]
    parts.append(text(0, height - 6, "Differences under about 3 points are within noise. "
                      "Voxmasq benchmark, October 2026.", 11, "muted"))
    return width, height, "Correction models: accuracy and speed", parts


def streaming_chart():
    runs = DATA["streaming"]["runs"]
    width, left, right, top = 720, 130, 60, 84
    thick, pair, step = 14, 18, 56
    height = top + step * len(runs) + 40
    scale = (width - left - right) / 10
    bottom = top + step * len(runs) - 14
    parts = [
        text(0, 22, "Waiting for the transcript after you stop", 17, weight=600),
        text(0, 42, "qwen-local on an RX 7900 XT; the same model and GPU both ways", 12, "muted"),
        legend(0, 66, "Transcribed after you stop", "Transcribed while you speak, as in Voxmasq"),
    ]
    for tick in range(0, 11, 2):
        x = left + tick * scale
        parts.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{bottom}" '
                     f'stroke="{{grid}}" stroke-width="1"/>')
        parts.append(text(x, bottom + 16, f"{tick} s", 11, "muted", "middle"))
    for i, run in enumerate(runs):
        y = top + i * step
        parts.append(text(left - 14, y + pair / 2 + thick / 2 + 4,
                          f"{run['audio_seconds']} s dictation", 13, anchor="end"))
        for j, (key, fill) in enumerate((("after_recording", "draft"), ("streaming", "corrected"))):
            seconds = run[key]
            parts += [
                bar(left, y + j * pair, max(seconds * scale, 3), thick, fill),
                text(left + seconds * scale + 6, y + j * pair + thick / 2 + 4,
                     f"{seconds:.2f} s", 12, "muted", halo=True),
            ]
    parts.append(text(0, height - 6, "The public 11-second JFK sample repeated 1, 3, and 5 "
                      "times. Voxmasq benchmark, October 2026.", 11, "muted"))
    return width, height, "Waiting for the transcript after you stop, by dictation length", parts


def main():
    charts = (
        ("correction-backends", backends_chart),
        ("correction-models", models_chart),
        ("streaming-wait", streaming_chart),
    )
    for name, chart in charts:
        width, height, title, parts = chart()
        for theme, colors in THEMES.items():
            body = "".join(parts).format(**colors)
            (IMAGES / f"{name}-{theme}.svg").write_text(svg(width, height, title, body))


if __name__ == "__main__":
    main()
