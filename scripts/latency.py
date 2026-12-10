#!/usr/bin/env python3
"""Summarize what happens after stop, from the daemon's `timing` log lines.

Each dictation logs its steps in seconds after stop. Dictations are grouped by the
setup the daemon last logged (backend, correction engine, model), and each step gets
its median and p90.

    scripts/latency.py                      # the last 7 days of voxmasq.service
    scripts/latency.py --since "2 hours ago"
    journalctl --user -u voxmasq -o cat | scripts/latency.py -
"""

import argparse
import statistics
import subprocess
import sys
from collections import Counter

STEPS = (
    "audio_closed",
    "draft_final",
    "correction_sent",
    "first_token",
    "correction_done",
    "delivered",
)
CONTEXT = (
    "rest_characters",
    "input_tokens",
    "cached_tokens",
    "output_tokens",
    "reasoning_tokens",
    "audio_seconds",
)


def entries(lines):
    """`(setup, fields)` for each timing line, under the setup logged before it."""
    setup = "unknown setup"
    for line in lines:
        _, found, rest = line.rstrip("\n").partition("Voxmasq: ")
        if not found:
            continue
        if rest.startswith("dictation "):
            setup = rest
        elif rest.startswith("timing "):
            fields = dict(pair.split("=", 1) for pair in rest.split()[1:] if "=" in pair)
            yield setup, fields


def spread(values):
    if not values:
        return "—"
    median = statistics.median(values)
    if len(values) < 2:
        return f"{median:g}"
    p90 = statistics.quantiles(values, n=10, method="inclusive")[-1]
    return f"{median:g} / {p90:g}"


def numbers(rows, key):
    values = []
    for row in rows:
        try:
            values.append(float(row[key]))
        except (KeyError, ValueError):
            pass
    return [round(v, 3) for v in values]


def report(groups):
    for setup, rows in groups.items():
        print(f"{setup}\n  {len(rows)} dictations, median / p90")
        for key in (*STEPS, *CONTEXT):
            values = numbers(rows, key)
            if values:
                unit = " s" if key in STEPS or key == "audio_seconds" else ""
                print(f"  {key:<17} {spread(values)}{unit}  (n={len(values)})")
        waited = Counter(
            row.get("waited_for", "nothing") for row in rows if "correction_done" in row
        )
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
        sys.exit("No timing lines found; they appear once the daemon has finished a dictation.")
    report(groups)


if __name__ == "__main__":
    main()
