#!/usr/bin/env python3
"""Summarize what happens after stop, from the daemon's `done` log lines.

Each completed dictation logs its models and per-step durations after stop as one
self-contained `key=value` line. Dictations are grouped by `(asr, corr)`, and each
step gets its median and p90.

    scripts/latency.py                      # the last 7 days of voxmasq.service
    scripts/latency.py --since "2 hours ago"
    journalctl --user -u voxmasq -o cat | scripts/latency.py -
"""

import argparse
import statistics
import subprocess
import sys
from collections import Counter

STEPS = ("close", "draft", "wait", "ttft", "gen", "turn", "deliver", "total")
CONTEXT = (
    ("audio", " s", 2),
    ("rest", " ch", 0),
    ("input_tokens", "", 0),
    ("cached_tokens", "", 0),
    ("output_tokens", "", 0),
    ("reasoning_tokens", "", 0),
)
TOKEN_PARTS = (
    ("out", "output_tokens"),
    ("in", "input_tokens"),
    ("c", "cached_tokens"),
    ("r", "reasoning_tokens"),
)


def parse_tokens(raw):
    counts = {}
    for part in raw.split("/"):
        for suffix, name in TOKEN_PARTS:
            if part.endswith(suffix):
                try:
                    counts[name] = int(part[: -len(suffix)])
                except ValueError:
                    pass
                break
    return counts


def parse_number(raw, suffix):
    if suffix and not raw.endswith(suffix):
        return None
    text = raw[: -len(suffix)] if suffix else raw
    try:
        return float(text)
    except ValueError:
        return None


def parse_row(fields):
    row = {}
    for key in STEPS:
        if key in fields and (value := parse_number(fields[key], "ms")) is not None:
            row[key] = value
    if "audio" in fields and (value := parse_number(fields["audio"], "s")) is not None:
        row["audio"] = value
    if "rest" in fields and (value := parse_number(fields["rest"], "ch")) is not None:
        row["rest"] = value
    if "waited" in fields:
        row["waited"] = fields["waited"]
    if "tok" in fields:
        row.update(parse_tokens(fields["tok"]))
    return row


def entries(lines):
    """`(setup, fields)` for each `Voxmasq: done ...` line."""
    for line in lines:
        _, found, rest = line.rstrip("\n").partition("Voxmasq: done ")
        if not found:
            continue
        raw = dict(pair.split("=", 1) for pair in rest.split() if "=" in pair)
        asr = raw.get("asr", "unknown")
        corr = raw.get("corr", "unknown")
        yield f"asr={asr}  corr={corr}", parse_row(raw)


def fmt(value, places):
    if not places:
        return str(round(value))
    return f"{round(value, places):.{places}f}".rstrip("0").rstrip(".") or "0"


def spread(values, places=0):
    if not values:
        return "—"
    median = statistics.median(values)
    if len(values) < 2:
        return fmt(median, places)
    p90 = statistics.quantiles(values, n=10, method="inclusive")[-1]
    return f"{fmt(median, places)} / {fmt(p90, places)}"


def report(groups):
    for setup, rows in groups.items():
        print(f"{setup}\n  {len(rows)} dictations, median / p90")
        for key in STEPS:
            values = [row[key] for row in rows if key in row]
            if values:
                print(f"  {key:<17} {spread(values)} ms  (n={len(values)})")
        for key, unit, places in CONTEXT:
            values = [row[key] for row in rows if key in row]
            if values:
                print(f"  {key:<17} {spread(values, places)}{unit}  (n={len(values)})")
        waited = Counter(row.get("waited", "nothing") for row in rows if "wait" in row)
        if waited:
            shares = ", ".join(f"{name} {count}" for name, count in waited.most_common())
            print(f"  waited at stop    {shares}")
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", nargs="?", help="'-' reads log lines from stdin")
    parser.add_argument("--since", default="7 days ago", help="passed to journalctl")
    parser.add_argument("--unit", default="voxmasq.service")
    args = parser.parse_args()
    if args.source == "-":
        lines = sys.stdin
    else:
        command = ["journalctl", "--user", "-u", args.unit, "-o", "cat", "--since", args.since]
        lines = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        lines = lines.splitlines()
    groups = {}
    for setup, fields in entries(lines):
        groups.setdefault(setup, []).append(fields)
    if not groups:
        sys.exit("No done lines found; they appear once the daemon has finished a dictation.")
    report(groups)


if __name__ == "__main__":
    main()
