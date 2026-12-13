"""Render Voxmasq's benchmark SVG scorecards into docs/images/.

    python3 docs/benchmarks/charts.py

Reads the aggregate benchmark JSON files beside this script and writes light and
dark SVG variants for GitHub <picture> elements.
"""

import json
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
OCT09 = json.loads((HERE / "results-2026-10-09.json").read_text())
OCT20 = json.loads((HERE / "results-2026-10-20.json").read_text())
QWEN06 = json.loads((HERE / "qwen-0.6b-2026-10-31.json").read_text())
NOV29 = json.loads((HERE / "results-2026-11-29.json").read_text())
DEC10 = json.loads((HERE / "results-2026-12-10.json").read_text())
DEC11 = json.loads((HERE / "results-2026-12-11.json").read_text())
BACKENDS = json.loads((HERE / "backends-2026-12-11.json").read_text())
ASTRA = json.loads((HERE / "astra-2026-12-11.json").read_text())
IMAGES = HERE.parent / "images"

FONT = 'font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"'

THEMES = {
    "light": {
        "surface": "#ffffff",
        "border": "#d0d7de",
        "row_rule": "#e8edf2",
        "grid": "#e2e8f0",
        "ink": "#1f2328",
        "muted": "#59636e",
        "green": "#1a7f37",
        "green_bg": "#dafbe1",
        "red": "#cf222e",
        "red_bg": "#ffebe9",
        "blue": "#0969da",
        "blue_soft": "#a8cdf8",
        "blue_bg": "#ddf4ff",
        "orange": "#e16f24",
        "amber": "#9a6700",
        "amber_bg": "#fff8c5",
        "slate": "#6e7781",
        "track": "#eaeef2",
    },
    "dark": {
        "surface": "#0d1117",
        "border": "#30363d",
        "row_rule": "#21262d",
        "grid": "#262c36",
        "ink": "#f0f6fc",
        "muted": "#8b949e",
        "green": "#3fb950",
        "green_bg": "#153620",
        "red": "#f85149",
        "red_bg": "#45171b",
        "blue": "#58a6ff",
        "blue_soft": "#224673",
        "blue_bg": "#132c4c",
        "orange": "#f0883e",
        "amber": "#d29922",
        "amber_bg": "#3b2c0d",
        "slate": "#8b949e",
        "track": "#21262d",
    },
}


def txt(x, y, value, size=12, fill="ink", anchor="start", weight=400, halo=False):
    ring = ' stroke="{surface}" stroke-width="3.5" paint-order="stroke"' if halo else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{{{fill}}}" '
        f'text-anchor="{anchor}" font-weight="{weight}"{ring}>{escape(str(value))}</text>'
    )


def rrect(x, y, w, h, rx=3, fill=None, stroke=None, sw=1.2):
    attrs = [f'x="{x:.1f}"', f'y="{y:.1f}"', f'width="{max(w, 0):.1f}"', f'height="{h:.1f}"', f'rx="{rx}"']
    if fill:
        attrs.append(f'fill="{{{fill}}}"')
    else:
        attrs.append('fill="none"')
    if stroke:
        attrs.append(f'stroke="{{{stroke}}}" stroke-width="{sw}"')
    return f"<rect {' '.join(attrs)}/>"


def pill(x, y, label, fg, bg, w=None, h=19, size=11, weight=600):
    pw = w if w is not None else max(22, len(label) * 6.4 + 12)
    return (
        rrect(x, y, pw, h, rx=h / 2, fill=bg)
        + txt(x + pw / 2, y + h / 2 + size * 0.35, label, size=size, fill=fg, anchor="middle", weight=weight)
    )


def card_svg(width, height, title, body):
    frame = (
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" '
        f'fill="{{surface}}" stroke="{{border}}" stroke-width="1"/>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" {FONT}><title>{escape(title)}</title>'
        f"{frame}{body}</svg>\n"
    )


def one_pass_rows():
    """The Responses timing run predates the revised accuracy run."""

    def row(backend, speed, scores, timing, price):
        return {
            "label": f"{backend} · {speed.title()}",
            "model": f"GPT-6.3 Astra · {scores['n']} clips",
            "price": price,
            "corrected_wer": scores["wer_percent"],
            "corrected_pass": 100 * scores["passed"] / scores["n"],
            "terms_spelled": (scores["terms_correct"], scores["terms_n"]),
            "text_ready_seconds": timing["median"] / 1000,
        }

    api = ASTRA["responses"]
    for speed in ("standard", "fast"):
        price = api["without_warmup"][f"{speed}_usd_per_1000"]
        yield row(
            api["backend"],
            speed,
            api["revised_prompt"][speed]["matched"],
            api["initial_prompt"][f"{speed}_ms"],
            f"~${price:.2f} / 1k",
        )
    codex = ASTRA["codex"]
    for speed in ("standard", "fast"):
        scores = codex[speed]
        yield row(codex["backend"], speed, scores, scores["stop_ms"], "ChatGPT plan")


def backends_chart():
    rows = [*BACKENDS["backends"], *one_pass_rows()]
    width, pad = 1040, 24
    col_name = pad
    col_wer = 250
    wer_w = 186
    col_pass = 478
    pass_w = 110
    col_terms = 642
    terms_w = 46
    col_wait = 742
    wait_w = 110
    col_price = width - pad

    head_y = 122
    row_h = 44
    start_y = 136
    footer_y = start_y + len(rows) * row_h + 26
    height = footer_y + 48

    summary = BACKENDS["summary"]
    parts = [
        txt(pad, 36, "Speech backends", 18, weight=700),
        txt(
            pad,
            57,
            f"{BACKENDS['correction_label']} cuts WER from {summary['draft_wer']:.1f}% to "
            f"{summary['corrected_wer']:.1f}% across seven live-draft backends. "
            "GPT-6.3 Astra returns finished text in one pass on Standard and Fast.",
            12,
            "muted",
        ),
        f'<circle cx="{pad + 5}" cy="80" r="4.5" fill="{{orange}}"/>',
        txt(pad + 15, 84, "Draft WER", 11.5, "muted"),
        f'<circle cx="{pad + 96}" cy="80" r="4.5" fill="{{blue}}"/>',
        txt(pad + 106, 84, "Final WER", 11.5, "muted"),
        f'<circle cx="{pad + 216}" cy="80" r="4.5" fill="{{green}}"/>',
        txt(pad + 226, 84, "Dictations fully right (70–100% scale)", 11.5, "muted"),
        rrect(pad + 450, 75, 11, 10, rx=2.5, fill="blue_soft"),
        txt(pad + 466, 84, "Draft ready", 11.5, "muted"),
        rrect(pad + 560, 75, 11, 10, rx=2.5, fill="blue"),
        txt(pad + 576, 84, "Finished text after stop (median)", 11.5, "muted"),
        txt(col_name, head_y, "Backend", 11.5, "muted", weight=600),
        txt(col_wer, head_y, "WER · draft → final", 11.5, "muted", weight=600),
        txt(col_pass, head_y, "Fully right", 11.5, "muted", weight=600),
        txt(col_terms, head_y, "Terms", 11.5, "muted", weight=600),
        txt(col_wait, head_y, "Text ready after stop", 11.5, "muted", weight=600),
        txt(col_price, head_y, "Speech price", 11.5, "muted", anchor="end", weight=600),
        (
            f'<line x1="{pad}" y1="{start_y - 4}" x2="{width - pad}" y2="{start_y - 4}" '
            f'stroke="{{border}}" stroke-width="1"/>'
        ),
    ]

    bottom = start_y + len(rows) * row_h - 4
    wer_scale = wer_w / 12.0
    for tick in (0, 4, 8, 12):
        gx = col_wer + tick * wer_scale
        parts.append(
            f'<line x1="{gx:.1f}" y1="{start_y - 3}" x2="{gx:.1f}" y2="{bottom}" '
            f'stroke="{{grid}}" stroke-width="1"/>'
        )
        parts.append(txt(gx, bottom + 14, f"{tick}%", 10, "muted", "middle"))
    pass_min, pass_max = 70.0, 100.0
    pass_scale = pass_w / (pass_max - pass_min)
    for tick in (70, 80, 90, 100):
        gx = col_pass + (tick - pass_min) * pass_scale
        parts.append(
            f'<line x1="{gx:.1f}" y1="{start_y - 3}" x2="{gx:.1f}" y2="{bottom}" '
            f'stroke="{{grid}}" stroke-width="1"/>'
        )
        parts.append(txt(gx, bottom + 14, f"{tick}%", 10, "muted", "middle"))
    wait_max = 3.5
    for tick in (0, 1, 2, 3):
        gx = col_wait + tick / wait_max * wait_w
        parts.append(
            f'<line x1="{gx:.1f}" y1="{start_y - 3}" x2="{gx:.1f}" y2="{bottom}" '
            f'stroke="{{grid}}" stroke-width="1"/>'
        )
        parts.append(txt(gx, bottom + 14, f"{tick} s", 10, "muted", "middle"))

    for i, row in enumerate(rows):
        y0 = start_y + i * row_h
        cy = y0 + row_h / 2
        separate = row.get("separate", False) or i == len(BACKENDS["backends"])
        if i > 0:
            stroke = "border" if separate else "row_rule"
            dash = ' stroke-dasharray="4 3"' if separate else ""
            parts.append(
                f'<line x1="{pad}" y1="{y0}" x2="{width - pad}" y2="{y0}" '
                f'stroke="{{{stroke}}}" stroke-width="1"{dash}/>'
            )
        parts.append(txt(col_name, cy - 3, row["label"], 12.5, "ink", weight=600))
        parts.append(txt(col_name, cy + 12, row["model"], 11, "muted"))

        # WER dumbbell
        cx_w = col_wer + row["corrected_wer"] * wer_scale
        if "draft_wer" in row:
            dx = col_wer + row["draft_wer"] * wer_scale
            parts.append(
                f'<line x1="{cx_w:.1f}" y1="{cy:.1f}" x2="{dx:.1f}" y2="{cy:.1f}" '
                f'stroke="{{blue_soft}}" stroke-width="3" stroke-linecap="round"/>'
            )
            parts.append(
                f'<circle cx="{dx:.1f}" cy="{cy:.1f}" r="5" fill="{{orange}}" '
                f'stroke="{{surface}}" stroke-width="1.5"/>'
            )
            parts.append(txt(dx + 8, cy + 4, f"{row['draft_wer']:.1f}%", 10.5, "muted", halo=True))
        parts.append(
            f'<circle cx="{cx_w:.1f}" cy="{cy:.1f}" r="5.5" fill="{{blue}}" '
            f'stroke="{{surface}}" stroke-width="1.5"/>'
        )
        parts.append(
            txt(cx_w - 8, cy + 4, f"{row['corrected_wer']:.1f}%", 11, "ink", "end", 600, halo=True)
        )

        # Fully right after correction
        pct = row["corrected_pass"]
        px = col_pass + max(pct - pass_min, 0.0) * pass_scale
        parts.append(
            f'<line x1="{col_pass:.1f}" y1="{cy:.1f}" x2="{col_pass + pass_w:.1f}" y2="{cy:.1f}" '
            f'stroke="{{track}}" stroke-width="2.5" stroke-linecap="round"/>'
        )
        parts.append(
            f'<line x1="{col_pass:.1f}" y1="{cy:.1f}" x2="{px:.1f}" y2="{cy:.1f}" '
            f'stroke="{{green}}" stroke-width="3" stroke-linecap="round" opacity="0.45"/>'
        )
        parts.append(
            f'<circle cx="{px:.1f}" cy="{cy:.1f}" r="5.2" fill="{{green}}" '
            f'stroke="{{surface}}" stroke-width="1.5"/>'
        )
        parts.append(txt(col_pass + pass_w + 10, cy + 4, f"{pct:.0f}%", 12, "ink", weight=600))

        # Terms spelled
        bar_y = cy - 6
        hit, total = row["terms_spelled"]
        parts.append(rrect(col_terms, bar_y + 2, terms_w, 8, rx=2.5, fill="track"))
        parts.append(rrect(col_terms, bar_y + 2, terms_w * (hit / total), 8, rx=2.5, fill="green"))
        parts.append(txt(col_terms + terms_w + 6, cy + 4, f"{hit}/{total}", 11, "muted"))

        # The lighter segment marks the draft within the full wait for finished text.
        ready = row["text_ready_seconds"]
        scale = wait_w / wait_max
        parts.append(rrect(col_wait, bar_y + 1, ready * scale, 10, rx=2.5, fill="blue"))
        if "final_draft_seconds" in row:
            draft = row["final_draft_seconds"]
            parts.append(rrect(col_wait, bar_y + 1, draft * scale, 10, rx=2, fill="blue_soft"))
        parts.append(txt(col_wait + wait_w + 8, cy + 4, f"{ready:.2f} s", 11.5, "ink"))

        size = 11 if row["price"] == "Local" else 11.5
        parts.append(txt(col_price, cy + 4, row["price"], size, "muted", "end", 400))

    parts.append(txt(pad, footer_y + 14, BACKENDS["footnote"], 10.5, "muted"))
    parts.append(
        txt(
            pad,
            footer_y + 31,
            "Earlier runs used WAV for Codex and prompt warmup for Responses (12 timed clips per speed). "
            "API estimates exclude warmup and cover 1,000 dictations.",
            10.5,
            "muted",
        )
    )
    return (
        width,
        height,
        "Speech backends: WER, accuracy, vocabulary, latency, and price",
        "".join(parts),
    )


def models_chart():
    oct09 = {m["id"]: m for m in OCT09["models"]}
    nov_corr = {m["id"]: m for m in NOV29["correction_models"]}
    nov_spd = {r["id"]: r for r in NOV29["speed_2026_11_29"]["rows"]}
    gem4 = NOV29["qwen_local_models"]["rows"][0]
    tx = next(
        m
        for m in OCT20["correction_models_previous_prompt"]["models"]
        if m["id"] == "deepseek-v4.1-flash-1017/high@tensorx"
    )
    dec_corr = {m["id"]: m for m in DEC10["correction_models"]}
    dec_spd = {r["id"]: r for r in DEC10["speed"]["2026-12-10T00:14"]}
    dec_spd |= {
        r["id"]: r for r in DEC10["speed"]["2026-12-09T23:54"] if r["id"].startswith("qwen4")
    }

    dec_corr |= {m["id"]: m for m in DEC11["correction_models"]}
    dec_spd |= {r["id"]: r for r in DEC11["speed"]["2026-12-11T02:32"]}

    def december(model_id, name, sub, tier, cost_sub):
        m, speed = dec_corr[model_id], dec_spd[model_id]
        return {
            "name": name,
            "sub": sub,
            "tier": tier,
            "pass": m["pass"],
            "wer": m["wer"],
            "instr": m["instructions"],
            "false": m["false_instructions"],
            "errors": m["errors"],
            "med": speed["median_seconds"],
            "p90": speed["p90_seconds"],
            "cost": speed["cost_per_1000"],
            "cost_label": f"${speed['cost_per_1000']:.2f}",
            "cost_sub": cost_sub,
        }

    rows = [
        {
            "name": "GPT-6.2 Sol",
            "sub": "OpenAI API or ChatGPT plan · Fast",
            "tier": "S",
            "pass": nov_corr["gpt-6.2-sol/low/fast"]["pass"],
            "wer": nov_corr["gpt-6.2-sol/low/fast"]["wer"],
            "instr": nov_corr["gpt-6.2-sol/low/fast"]["instructions"],
            "false": nov_corr["gpt-6.2-sol/low/fast"]["false_instructions"],
            "errors": 0,
            "med": nov_spd["gpt-6.2-sol/low/fast"]["median_seconds"],
            "p90": nov_spd["gpt-6.2-sol/low/fast"]["p90_seconds"],
            "cost": 7.37,
            "cost_label": "$7.37",
            "cost_sub": "$3.34 std · or plan",
        },
        {
            "name": "GPT-6.1 Terra (default)",
            "sub": "OpenAI API or ChatGPT plan · Fast",
            "tier": "S",
            "pass": nov_corr["gpt-6.1-terra/low/fast"]["pass"],
            "wer": nov_corr["gpt-6.1-terra/low/fast"]["wer"],
            "instr": nov_corr["gpt-6.1-terra/low/fast"]["instructions"],
            "false": nov_corr["gpt-6.1-terra/low/fast"]["false_instructions"],
            "errors": 0,
            "med": nov_spd["gpt-6.1-terra/low/fast"]["median_seconds"],
            "p90": nov_spd["gpt-6.1-terra/low/fast"]["p90_seconds"],
            "cost": 1.95,
            "cost_label": "$1.95",
            "cost_sub": "$0.77 std · or plan",
        },
        {
            "name": "Sonnet 5.5",
            "sub": "Anthropic API or Claude plan",
            "tier": "S",
            "pass": oct09["sonnet-5.5/low"]["pass"],
            "wer": oct09["sonnet-5.5/low"]["wer"],
            "instr": oct09["sonnet-5.5/low"]["instructions"],
            "false": oct09["sonnet-5.5/low"]["false_instructions"],
            "errors": 0,
            "med": nov_spd["sonnet-5.5/low"]["median_seconds"],
            "p90": nov_spd["sonnet-5.5/low"]["p90_seconds"],
            "cost": 1.24,
            "cost_label": "$1.24",
            "cost_sub": "or Claude plan",
        },
        december(
            "deepseek-v4.1-flash-ultra-fast/low@fireworks",
            "DeepSeek V4.1 Flash Ultra Fast",
            "Fireworks API · Dec 11 speed",
            "S",
            None,
        ),
        {
            "name": "DeepSeek V4.1 Flash",
            "sub": "OpenRouter · CoreWeave",
            "tier": "S",
            "pass": oct09["deepseek-v4.1-flash/low@or-coreweave"]["pass"],
            "wer": oct09["deepseek-v4.1-flash/low@or-coreweave"]["wer"],
            "instr": oct09["deepseek-v4.1-flash/low@or-coreweave"]["instructions"],
            "false": oct09["deepseek-v4.1-flash/low@or-coreweave"]["false_instructions"],
            "errors": oct09["deepseek-v4.1-flash/low@or-coreweave"]["errors"],
            "med": nov_spd["deepseek-v4.1-flash/low@or-coreweave"]["median_seconds"],
            "p90": nov_spd["deepseek-v4.1-flash/low@or-coreweave"]["p90_seconds"],
            "cost": 0.15,
            "cost_label": "$0.15",
            "cost_sub": None,
        },
        {
            "name": "DeepSeek V4.1 Flash",
            "sub": "OpenRouter · Together",
            "tier": "S",
            "pass": oct09["deepseek-v4.1-flash/low@or-together"]["pass"],
            "wer": oct09["deepseek-v4.1-flash/low@or-together"]["wer"],
            "instr": oct09["deepseek-v4.1-flash/low@or-together"]["instructions"],
            "false": oct09["deepseek-v4.1-flash/low@or-together"]["false_instructions"],
            "errors": 0,
            "med": nov_spd["deepseek-v4.1-flash/low@or-together"]["median_seconds"],
            "p90": nov_spd["deepseek-v4.1-flash/low@or-together"]["p90_seconds"],
            "cost": 0.26,
            "cost_label": "$0.26",
            "cost_sub": None,
        },
        {
            "name": "DeepSeek V4.1 Flash",
            "sub": "TensorX EU · high †",
            "tier": "S",
            "pass": tx["pass"],
            "wer": tx["wer"],
            "instr": tx["instructions"],
            "false": tx["false_instructions"],
            "errors": 0,
            "med": nov_spd["deepseek-v4.1-flash-1017/high@tensorx"]["median_seconds"],
            "p90": nov_spd["deepseek-v4.1-flash-1017/high@tensorx"]["p90_seconds"],
            "cost": 0.82,
            "cost_label": "$0.82",
            "cost_sub": None,
        },
        {
            "name": "Opus 5.5",
            "sub": "Anthropic API or plan · Oct 9 speed",
            "tier": "A",
            "pass": oct09["opus-5.5/low"]["pass"],
            "wer": oct09["opus-5.5/low"]["wer"],
            "instr": oct09["opus-5.5/low"]["instructions"],
            "false": oct09["opus-5.5/low"]["false_instructions"],
            "errors": 0,
            "med": oct09["opus-5.5/low"]["median_seconds"],
            "p90": oct09["opus-5.5/low"]["p90_seconds"],
            "cost": 3.07,
            "cost_label": "$3.07",
            "cost_sub": "or Claude plan",
        },
        {
            "name": "Grok 4.5",
            "sub": "xAI API or plan · Oct 9 speed",
            "tier": "A",
            "pass": oct09["grok-4.5/low"]["pass"],
            "wer": oct09["grok-4.5/low"]["wer"],
            "instr": oct09["grok-4.5/low"]["instructions"],
            "false": oct09["grok-4.5/low"]["false_instructions"],
            "errors": 0,
            "med": oct09["grok-4.5/low"]["median_seconds"],
            "p90": oct09["grok-4.5/low"]["p90_seconds"],
            "cost": 2.74,
            "cost_label": "$2.74",
            "cost_sub": "or xAI plan",
        },
        december(
            "muse-ember-1.1/low@meta",
            "Muse Ember 1.1",
            "Meta API · Dec 10 speed",
            "A",
            "free until Dec 15",
        ),
        {
            "name": "Gemini 4 Neon",
            "sub": "OpenCode API · qwen-local *",
            "tier": "A",
            "pass": gem4["pass"],
            "wer": gem4["wer"],
            "instr": gem4["instructions"],
            "false": gem4["false_instructions"],
            "errors": 0,
            "med": nov_spd["gemini-4-neon/low@opencode"]["median_seconds"],
            "p90": nov_spd["gemini-4-neon/low@opencode"]["p90_seconds"],
            "cost": 13.0,
            "cost_label": "$13.00",
            "cost_sub": "0% cache hits",
        },
        {
            "name": "GPT-6 Luna",
            "sub": "OpenAI API or plan · medium",
            "tier": "B",
            "pass": oct09["gpt-6-luna/medium/fast"]["pass"],
            "wer": oct09["gpt-6-luna/medium/fast"]["wer"],
            "instr": oct09["gpt-6-luna/medium/fast"]["instructions"],
            "false": oct09["gpt-6-luna/medium/fast"]["false_instructions"],
            "errors": 0,
            "med": oct09["gpt-6-luna/medium/fast"]["median_seconds"],
            "p90": oct09["gpt-6-luna/medium/fast"]["p90_seconds"],
            "cost": 0.83,
            "cost_label": "$0.83",
            "cost_sub": "$0.43 std · or plan",
        },
        december(
            "qwen4-35b-a3b/low@tensorx",
            "Qwen4 35B-A3B",
            "TensorX EU · Dec 9 speed",
            "B",
            None,
        ),
        {
            "name": "Haiku 5.5",
            "sub": "Anthropic API · low",
            "tier": "D",
            "pass": oct09["haiku-5.5/low@pi"]["pass"],
            "wer": oct09["haiku-5.5/low@pi"]["wer"],
            "instr": oct09["haiku-5.5/low@pi"]["instructions"],
            "false": oct09["haiku-5.5/low@pi"]["false_instructions"],
            "errors": 0,
            "med": oct09["haiku-5.5/low@pi"]["median_seconds"],
            "p90": oct09["haiku-5.5/low@pi"]["p90_seconds"],
            "cost": 0.08,
            "cost_label": "$0.08",
            "cost_sub": "or Claude plan",
        },
        {
            "name": "No correction",
            "sub": "Raw draft + exact phrase match",
            "tier": None,
            "pass": OCT09["no_correction"]["pass"],
            "wer": OCT09["no_correction"]["wer"],
            "instr": OCT09["no_correction"]["instructions"],
            "false": OCT09["no_correction"]["false_instructions"],
            "errors": 0,
            "med": None,
            "p90": None,
            "cost": None,
            "cost_label": "—",
            "cost_sub": None,
        },
    ]

    tier_style = {
        "S": ("green", "green_bg"),
        "A": ("blue", "blue_bg"),
        "B": ("amber", "amber_bg"),
        "D": ("red", "red_bg"),
    }

    width, pad = 960, 24
    col_name = pad
    col_tier = 236
    col_pass = 274
    pass_w = 128
    col_wer = 476
    col_safe = 492
    col_wait = 602
    wait_w = 114
    col_cost = width - pad

    head_y = 122
    row_h = 41
    start_y = 136
    footer_y = start_y + len(rows) * row_h + 26
    height = footer_y + 38

    parts = [
        txt(pad, 36, "Correction models", 18, weight=700),
        txt(
            pad,
            57,
            "455 drafts across 5 speech backends. Speed measured side by side on 30 drafts (Nov 29 cohort unless marked).",
            12,
            "muted",
        ),
        # Legend
        f'<circle cx="{pad + 5}" cy="80" r="4.5" fill="{{green}}"/>',
        txt(pad + 15, 84, "Fully right (60–100% scale)", 11.5, "muted"),
        rrect(pad + 178, 75, 11, 10, rx=2.5, fill="blue"),
        txt(pad + 194, 84, "Median wait", 11.5, "muted"),
        rrect(pad + 280, 75, 11, 10, rx=2.5, fill="blue_soft"),
        txt(pad + 296, 84, "p90 tail (capped at 5 s)", 11.5, "muted"),
        rrect(pad + 448, 75, 11, 10, rx=2.5, fill="red_bg", stroke="red", sw=0.8),
        txt(pad + 464, 84, "Invented instructions (e.g. false Enter)", 11.5, "muted"),
        # Headers
        txt(col_name, head_y, "Model & access", 11.5, "muted", weight=600),
        txt(col_tier + 12, head_y, "Tier", 11.5, "muted", "middle", weight=600),
        txt(col_pass, head_y, "Fully right", 11.5, "muted", weight=600),
        txt(col_wer, head_y, "WER", 11.5, "muted", "end", weight=600),
        txt(col_safe, head_y, "Instructions", 11.5, "muted", weight=600),
        txt(col_wait, head_y, "Wait after stop (med / p90)", 11.5, "muted", weight=600),
        txt(col_cost, head_y, "API / 1k", 11.5, "muted", "end", weight=600),
        (
            f'<line x1="{pad}" y1="{start_y - 4}" x2="{width - pad}" y2="{start_y - 4}" '
            f'stroke="{{border}}" stroke-width="1"/>'
        ),
    ]

    # Subtle Fully right gridlines (60% to 100%)
    pass_min, pass_max = 60.0, 100.0
    pass_scale = pass_w / (pass_max - pass_min)
    for tick in (60, 70, 80, 90, 100):
        gx = col_pass + (tick - pass_min) * pass_scale
        parts.append(
            f'<line x1="{gx:.1f}" y1="{start_y - 3}" x2="{gx:.1f}" '
            f'y2="{start_y + len(rows) * row_h - 4}" stroke="{{grid}}" stroke-width="1"/>'
        )
        parts.append(txt(gx, start_y + len(rows) * row_h + 10, f"{tick}%", 10, "muted", "middle"))

    max_wait = 5.0
    wait_scale = wait_w / max_wait

    for i, r in enumerate(rows):
        y0 = start_y + i * row_h
        cy = y0 + row_h / 2
        if i > 0:
            is_sep = r["tier"] is None
            stroke = "border" if is_sep else "row_rule"
            dash = ' stroke-dasharray="4 3"' if is_sep else ""
            parts.append(
                f'<line x1="{pad}" y1="{y0}" x2="{width - pad}" y2="{y0}" '
                f'stroke="{{{stroke}}}" stroke-width="1"{dash}/>'
            )

        # Model + subtitle
        parts.append(txt(col_name, cy - 3, r["name"], 12.5, "ink", weight=600))
        parts.append(txt(col_name, cy + 12, r["sub"], 10.5, "muted"))

        # Tier pill
        if r["tier"]:
            fg, bg = tier_style[r["tier"]]
            parts.append(pill(col_tier, cy - 9.5, r["tier"], fg, bg, w=24, h=19))
        else:
            parts.append(txt(col_tier + 12, cy + 4, "—", 12, "muted", "middle"))

        # Fully right zoomed lollipop (60% to 100%)
        dot_col = "orange" if r["tier"] is None else ("red" if r["tier"] == "D" else "green")
        px = col_pass + max(r["pass"] - pass_min, 0.0) * pass_scale
        parts.append(
            f'<line x1="{col_pass:.1f}" y1="{cy:.1f}" x2="{col_pass + pass_w:.1f}" y2="{cy:.1f}" '
            f'stroke="{{track}}" stroke-width="2.5" stroke-linecap="round"/>'
        )
        parts.append(
            f'<line x1="{col_pass:.1f}" y1="{cy:.1f}" x2="{px:.1f}" y2="{cy:.1f}" '
            f'stroke="{{{dot_col}}}" stroke-width="3" stroke-linecap="round" opacity="0.45"/>'
        )
        parts.append(
            f'<circle cx="{px:.1f}" cy="{cy:.1f}" r="5.2" fill="{{{dot_col}}}" '
            f'stroke="{{surface}}" stroke-width="1.5"/>'
        )
        parts.append(txt(col_pass + pass_w + 10, cy + 4, f"{r['pass']:.0f}%", 12, "ink", weight=600))

        # WER
        parts.append(txt(col_wer, cy + 4, f"{r['wer']:.1f}%", 11.5, "ink" if r["wer"] < 3.5 else "muted", "end"))

        # Instructions safety
        if r["false"] >= 5:
            parts.append(pill(col_safe, cy - 9.5, f"{r['false']} false!", "red", "red_bg", w=62, h=19, size=10.5))
            parts.append(txt(col_safe + 68, cy + 4, f"{r['instr']:.0f}%", 10.5, "muted"))
        elif r["false"] == 0:
            parts.append(txt(col_safe, cy + 4, f"{r['instr']:.0f}%", 11.5, "green", weight=600))
            parts.append(txt(col_safe + 36, cy + 4, "0 false", 10.5, "muted"))
        else:
            parts.append(txt(col_safe, cy + 4, f"{r['instr']:.0f}%", 11.5, "ink", weight=500))
            parts.append(txt(col_safe + 36, cy + 4, f"{r['false']} false", 10.5, "muted"))

        # Wait bar (p90 light blue + median solid blue)
        bar_y = cy - 6
        if r["med"] is not None:
            p90_w = min(r["p90"], max_wait) * wait_scale
            med_w = min(r["med"], max_wait) * wait_scale
            parts.append(rrect(col_wait, bar_y + 1, max(p90_w, 3), 10, rx=2.5, fill="blue_soft"))
            parts.append(rrect(col_wait, bar_y + 1, max(med_w, 3), 10, rx=2.5, fill="blue"))
            parts.append(txt(col_wait + wait_w + 7, cy + 4, f"{r['med']:.1f} s", 11.5, "ink", weight=600))
            parts.append(txt(col_wait + wait_w + 43, cy + 4, f"/ {r['p90']:.1f} s", 10.5, "muted"))
        else:
            parts.append(txt(col_wait, cy + 4, "live typing", 11, "muted"))

        # API cost / 1k dictations
        cost_col = "red" if (r["cost"] is not None and r["cost"] >= 10.0) else "ink"
        cost_weight = 600 if cost_col == "red" else 500
        if r["cost_sub"]:
            parts.append(txt(col_cost, cy - 3, r["cost_label"], 11.5, cost_col, "end", cost_weight))
            parts.append(txt(col_cost, cy + 11, r["cost_sub"], 9.8, "muted", "end"))
        else:
            parts.append(
                txt(
                    col_cost,
                    cy + 4,
                    r["cost_label"],
                    11.5,
                    "muted" if r["cost"] is None else cost_col,
                    "end",
                    400 if r["cost"] is None else cost_weight,
                )
            )

    parts.append(
        txt(
            pad,
            footer_y + 10,
            "API / 1k uses measured warmup + correction tokens (OpenAI rows show Fast tier, std shown below). "
            "* Gemini 4 Neon on 91 qwen-local drafts. † TensorX accuracy from Oct 18.",
            10.2,
            "muted",
        )
    )
    parts.append(
        txt(
            pad,
            footer_y + 26,
            "Differences under ~3 percentage points are within noise. "
            "S-tier speeds measured side by side on 2026-11-29 08:15 CET unless marked (0 errors, 0 timeouts).",
            10.2,
            "muted",
        )
    )
    return width, height, "Correction models: accuracy, safety, speed, and API cost", "".join(parts)


def correction_chart():
    """Local GPU results, with one square per dictation and a shared time axis."""
    row = next(r for r in BACKENDS["backends"] if r["label"] == "qwen-local (GPU)")
    count = BACKENDS["recordings"]
    before = round(count * row["draft_pass"] / 100)
    after = round(count * row["corrected_pass"] / 100)
    columns = 13
    grid_height = 15 * ((count + columns - 1) // columns)
    divider = 106 + grid_height
    width = 760
    parts = [
        txt(24, 35, f"Correction got {after - before} more dictations right", 22, weight=700),
        txt(24, 60, "Each square is one dictation. Color means the text and actions were both right.", 16, "muted"),
    ]
    for x, label, passed, wer, color in (
        (24, "Draft", before, row["draft_wer"], "blue"),
        (396, "Corrected", after, row["corrected_wer"], "green"),
    ):
        for i in range(count):
            y, col = divmod(i, columns)
            parts.append(rrect(x + col * 15, 83 + y * 15, 12, 12, 3, color if i < passed else "track"))
        parts.extend(
            [
                txt(x + 210, 99, label, 17, weight=600),
                txt(x + 208, 137, passed, 34, color, weight=700),
                txt(x + 256, 137, f"of {count}", 17, "muted"),
                txt(x + 210, 170, f"{wer:.1f}% word error rate", 14),
            ]
        )

    left, span = 32, width - 64
    y = divider + 98
    parts.extend(
        [
            rrect(24, divider, width - 48, 1, 0, "border"),
            txt(24, divider + 34, "After you release the key", 19, weight=700),
            txt(width - 24, divider + 34, "Median of 62 replays", 15, "muted", "end"),
            rrect(left, y - 4, span, 8, 4, "track"),
            rrect(left, y - 4, span * row["text_ready_seconds"], 8, 4, "green"),
            rrect(left, y - 4, span * row["final_draft_seconds"], 8, 4, "blue"),
        ]
    )
    for label, seconds, color in (
        ("Draft ready", row["final_draft_seconds"], "blue"),
        ("Text and actions ready", row["text_ready_seconds"], "green"),
    ):
        x = left + seconds * span
        parts.append(txt(x, y - 22, f"{label} · {seconds:.2f} s", 16, color, "middle", 650))
        parts.append(rrect(x - 8, y - 8, 16, 16, 8, color, "surface", 3))
    for i in range(5):
        x = left + span * i / 4
        parts.append(rrect(x, y + 9, 1, 6, 0, "border"))
        parts.append(txt(x, y + 33, f"{i / 4:g} s", 13, "muted", "middle"))
    return width, y + 54, "Local GPU transcription before and after correction", "".join(parts)


def streaming_chart():
    runs = OCT09["streaming"]["runs"]
    width, pad = 760, 24
    left, right = 132, 68
    top = 104
    thick, pair, step = 14, 18, 54
    bottom = top + step * len(runs) - 14
    height = bottom + 56
    scale = (width - left - right) / 10.0

    parts = [
        txt(pad, 36, "Waiting for the transcript after you stop", 18, weight=700),
        txt(pad, 57, "Local transcription on an RX 7900 XT with correction off. Both runs use the same model.", 12, "muted"),
        rrect(pad, 73, 11, 10, rx=2.5, fill="orange"),
        txt(pad + 16, 82, "Start transcribing after you stop", 11.5, "muted"),
        rrect(pad + 232, 73, 11, 10, rx=2.5, fill="blue"),
        txt(pad + 248, 82, "Transcribe while you speak", 11.5, "muted"),
    ]
    for tick in range(0, 11, 2):
        x = left + tick * scale
        parts.append(
            f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{bottom}" '
            f'stroke="{{grid}}" stroke-width="1"/>'
        )
        parts.append(txt(x, bottom + 15, f"{tick} s", 11, "muted", "middle"))

    for i, run in enumerate(runs):
        y = top + i * step
        parts.append(txt(left - 14, y + pair / 2 + thick / 2 + 4, f"{run['audio_seconds']} s speech", 12.5, "ink", "end", 600))
        for j, (key, fill) in enumerate((("after_recording", "orange"), ("streaming", "blue"))):
            seconds = run[key]
            parts.append(rrect(left, y + j * pair, max(seconds * scale, 4), thick, rx=3.5, fill=fill))
            parts.append(
                txt(
                    left + seconds * scale + 7,
                    y + j * pair + thick / 2 + 4,
                    f"{seconds:.2f} s",
                    11.5,
                    "ink" if fill == "blue" else "muted",
                    weight=600 if fill == "blue" else 400,
                    halo=True,
                )
            )
    parts.append(
        txt(
            pad,
            height - 14,
            "Public 11-second JFK sample repeated 1, 3, and 5 times. Voxmasq benchmark, October 2026.",
            10.5,
            "muted",
        )
    )
    return width, height, "Waiting for the transcript after you stop, by dictation length", "".join(parts)


def main():
    charts = (
        ("correction-impact", correction_chart),
        ("correction-backends", backends_chart),
        ("correction-models", models_chart),
        ("streaming-wait", streaming_chart),
    )
    for name, chart in charts:
        width, height, title, body = chart()
        for theme, colors in THEMES.items():
            svg_text = card_svg(width, height, title, body).format(**colors)
            (IMAGES / f"{name}-{theme}.svg").write_text(svg_text)


if __name__ == "__main__":
    main()
