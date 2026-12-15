"""Before and after per setup from check-ab.sh's results.

ab-report.py RESULTS_DIR

For each setup: the median and p90 wait from the end of the audio to the final text
(`draft_final` of `voxmasq demo`), the summed inference time, how many transcripts match
between the two builds, and the texts of those that differ. p90 of a handful of runs is
close to the slowest run.
"""

import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

NAME = re.compile(r"(.+)\.(base|new)\.(.+)\.r(\d+)\.err$")


def p90(values):
    ordered = sorted(values)
    return ordered[max(0, round(0.9 * len(ordered)) - 1)]


def load(root):
    runs = defaultdict(lambda: defaultdict(dict))  # setup -> build -> (sample, pass) -> run
    for path in sorted(root.glob("*.err")):
        match = NAME.match(path.name)
        if not match:
            continue
        setup, build, sample, rep = match.groups()
        lines = [
            line
            for line in path.read_text(errors="replace").splitlines()
            if line.startswith('{"audio_seconds')
        ]
        if not lines:
            print(f"no result in {path.name}")
            continue
        summary = json.loads(lines[-1])
        text = path.with_suffix(".txt").read_text(errors="replace").strip()
        runs[setup][build][(sample, rep)] = (
            summary["timeline"]["draft_final"],
            summary["inference_seconds"],
            text,
        )
    return runs


def main():
    runs = load(Path(sys.argv[1]))
    print(
        f"{'setup':20} {'runs':>4}  {'median before → after':>22} {'p90 before → after':>20}  {'compute':>8}  same text"
    )
    for setup in sorted(runs):
        base, new = runs[setup]["base"], runs[setup]["new"]
        keys = sorted(base.keys() & new.keys())
        if not keys:
            continue
        wait_b = [base[k][0] for k in keys]
        wait_n = [new[k][0] for k in keys]
        compute_b = sum(base[k][1] for k in keys)
        compute_n = sum(new[k][1] for k in keys)
        med_b, med_n = statistics.median(wait_b), statistics.median(wait_n)
        same = sum(base[k][2] == new[k][2] for k in keys)
        print(
            f"{setup:20} {len(keys):4}  {med_b:7.3f} → {med_n:.3f} s {100 * (med_n / med_b - 1):+5.1f}%"
            f" {p90(wait_b):7.3f} → {p90(wait_n):.3f} s  {100 * (compute_n / compute_b - 1):+7.1f}%  {same}/{len(keys)}"
        )
        for k in keys:
            if base[k][2] != new[k][2]:
                print(
                    f"  {k[0]} pass {k[1]} differs\n    before: {base[k][2]}\n    after:  {new[k][2]}"
                )


if __name__ == "__main__":
    main()
