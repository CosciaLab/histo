#!/usr/bin/env python3
"""Proposed resource requests per process and size tier, from Nextflow execution traces.

Recalibrating conf/sizes.config: run this on a large run's traces, then edit the numbers by hand.
Rules (docs/superpowers/specs/2026-12-11-automatic-size-tiers-design.md, "Requests"):
memory = peak x 1.25 (slide tiers: highest peak per input GB x tier top x 1.25), whole GB, >= 2;
CPUs = p95 used x 1.25, rounded up, >= 1; time = 2 x max runtime (slide tiers: scaled to the tier
top first), rounded up to 30 min, >= 1 h. tiny and huge get no proposal: they keep today's values.
Trace parsing adapted from HISTO/test19_full_slides/.../resource_report/scripts/resource_report.py.

Usage:
    tools/resource_report.py --trace TRACE [--trace ...] (--sample NAME=GB ... | --log .nextflow.log ...) [--out TSV]
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1, "ms": 0.001}
# Nextflow reports memory in 1024 units.
GIB = {"B": 1 / 1024**3, "KB": 1 / 1024**2, "MB": 1 / 1024, "GB": 1, "TB": 1024, "PB": 1024**2, "EB": 1024**3}
# Upper bounds in decimal GB; must match sizeTierBounds() in modules/local/utils.nf.
TIER_BOUNDS = {"tiny": 1, "small": 50, "medium": 200}
# Slide tiers whose proposals are scaled to the tier's top; tiny and huge keep today's values.
SCALED = {"small": 50, "medium": 200}
# Not sized by tier: a native task with no trace values, and segmentation (sized by patches).
SKIP = re.compile(r"^(PUBLISH_SPATIALDATA|SEGMENT_PATCHES)")
LOG_LINE = re.compile(r"(\S+): inputs ([\d.]+) GB -> size tier (\w+)")
COLUMNS = [
    "process",
    "tier",
    "n",
    "max_peak_gb",
    "peak_gb_per_input_gb",
    "p95_cpus",
    "max_runtime_h",
    "runtime_h_per_input_gb",
    "proposed_cpus",
    "proposed_memory_gb",
    "proposed_time_h",
]


def parse_duration(s: str) -> float | None:
    """Seconds from a trace duration such as '1h 2m 3s', '45.3s' or '500ms'; None for '-'."""
    if s in ("-", "", None):
        return None
    return sum(float(v) * SECONDS[u] for v, u in re.findall(r"([\d.]+)(ms|d|h|m|s)", s))


def parse_memory(s: str) -> float | None:
    """GiB from a trace memory such as '3.5 GB'; None for '-'."""
    if s in ("-", "", None):
        return None
    parts = s.split()
    return float(parts[0]) * GIB[parts[1]] if len(parts) == 2 else float(parts[0]) / 1024**3


def parse_cpu(s: str) -> float | None:
    """CPUs used from a trace %cpu such as '130%'; None for '-'."""
    return None if s in ("-", "", None) else float(s.rstrip("%")) / 100


def quantile(values: list[float], f: float) -> float | None:
    """Nearest-rank quantile, as the test19 report computed it."""
    values = sorted(values)
    return values[min(len(values) - 1, round(f * (len(values) - 1)))] if values else None


def round_up(x: float, step: float) -> float:
    """x rounded up to a multiple of step; the epsilon keeps float noise from adding a step."""
    return math.ceil(x / step - 1e-9) * step


def sample_of(tag: str, samples: list[str]) -> str | None:
    """The longest sample name that prefixes the task tag, so K10a_Subset1 wins over K10a.
    The name must end the tag or be followed by a separator the pipeline's tags use ('_', ':', ' '),
    so TMA1 does not claim TMA10_core001."""
    matches = [s for s in samples if tag == s or (tag.startswith(s) and tag[len(s)] in "_: ")]
    return max(matches, key=len) if matches else None


def tier_of(task_name: str, sample_tier: str) -> str:
    """'core' for a dearrayed core's task (tag {slide}_coreNNN), else the sample's tier."""
    return "core" if re.search(r"_core\d{3}", task_name) else sample_tier


def tier_from_gb(gb: float) -> str:
    """The tier of an input of this many decimal GB; same bounds as sizeTierBounds()."""
    return next((tier for tier, bound in TIER_BOUNDS.items() if gb < bound), "huge")


def parse_log(text: str) -> dict[str, tuple[float, str]]:
    """(input GB, tier) per sample from the pipeline's '<sample>: inputs <GB> GB -> size tier <tier>' lines.
    The tier is taken as logged: the GB is rounded to 1 decimal and may sit on the other side of a bound."""
    return {m.group(1): (float(m.group(2)), m.group(3)) for m in LOG_LINE.finditer(text)}


def read_trace(path: Path) -> list[dict]:
    """Completed tasks only: failed and aborted ones did not finish, and cached ones are counted in the
    run that ran them."""
    tasks = []
    with path.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["status"] != "COMPLETED":
                continue
            process = r["name"].split(" (")[0].split(":")[-1]
            if SKIP.match(process):
                continue
            tag = r["name"].split(" (", 1)[1].rstrip(")") if " (" in r["name"] else ""
            tasks.append(
                {
                    "name": r["name"],
                    "process": process,
                    "tag": tag,
                    "peak_gb": parse_memory(r["peak_rss"]),
                    "cpus_used": parse_cpu(r["%cpu"]),
                    "runtime_s": parse_duration(r["realtime"]),
                }
            )
    return tasks


def propose(tasks: list[dict], tier: str, input_gb: dict[str, float]) -> dict:
    """One output row from one process's tasks at one tier."""
    peaks = [t["peak_gb"] for t in tasks if t["peak_gb"] is not None]
    runtimes = [t["runtime_s"] for t in tasks if t["runtime_s"] is not None]
    cpus = [t["cpus_used"] for t in tasks if t["cpus_used"] is not None]
    row = dict.fromkeys(COLUMNS)
    row.update(
        n=len(tasks),
        max_peak_gb=max(peaks) if peaks else None,
        p95_cpus=quantile(cpus, 0.95),
        max_runtime_h=max(runtimes) / 3600 if runtimes else None,
    )
    if tier in SCALED and peaks and runtimes:
        top = SCALED[tier]
        row["peak_gb_per_input_gb"] = max(
            t["peak_gb"] / input_gb[t["sample"]] for t in tasks if t["peak_gb"] is not None
        )
        row["runtime_h_per_input_gb"] = max(
            t["runtime_s"] / 3600 / input_gb[t["sample"]] for t in tasks if t["runtime_s"] is not None
        )
        memory = row["peak_gb_per_input_gb"] * top * 1.25
        time_h = row["runtime_h_per_input_gb"] * top * 2
    elif tier == "core" and peaks and runtimes:
        memory = row["max_peak_gb"] * 1.25
        time_h = row["max_runtime_h"] * 2
    else:
        return row
    row["proposed_cpus"] = max(1, int(round_up((row["p95_cpus"] or 0) * 1.25, 1)))
    row["proposed_memory_gb"] = max(2, int(round_up(memory, 1)))
    row["proposed_time_h"] = max(1.0, round_up(time_h, 0.5))
    return row


def report(
    trace_paths: list[Path], input_gb: dict[str, float], sample_tiers: dict[str, str] | None = None
) -> list[dict]:
    """One row per process x tier over all traces; tasks of no listed sample are left out, with a note.
    sample_tiers (from --log) overrides the tier derived from input_gb."""
    sample_tiers = sample_tiers or {}
    groups = defaultdict(list)
    unmatched = defaultdict(int)
    for path in trace_paths:
        for task in read_trace(Path(path)):
            sample = sample_of(task["tag"], list(input_gb))
            if sample is None:
                unmatched[task["process"]] += 1
                continue
            task["sample"] = sample
            sample_tier = sample_tiers.get(sample) or tier_from_gb(input_gb[sample])
            groups[(task["process"], tier_of(task["name"], sample_tier))].append(task)
    for process, n in sorted(unmatched.items()):
        print(f"note: {n} {process} task(s) match no --sample; left out", file=sys.stderr)
    return [
        propose(tasks, tier, input_gb) | {"process": p, "tier": tier}
        for (p, tier), tasks in sorted(groups.items())
    ]


def write_tsv(rows: list[dict], fh) -> None:
    writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow(
            {k: "" if v is None else f"{v:.2f}" if isinstance(v, float) else v for k, v in r.items()}
        )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--trace", action="append", required=True, type=Path, help="execution_trace_*.txt")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--sample", action="append", help="NAME=GB: a sample's raw input size in decimal GB")
    inputs.add_argument("--log", action="append", type=Path, help=".nextflow.log with the size tier lines")
    parser.add_argument("--out", type=Path, help="TSV to write; stdout if omitted")
    args = parser.parse_args(argv)

    sample_tiers = {}
    if args.sample:
        input_gb = {name: float(gb) for name, gb in (s.split("=", 1) for s in args.sample)}
    else:
        input_gb = {}
        for log in args.log:
            for name, (gb, tier) in parse_log(log.read_text()).items():
                input_gb[name] = gb
                sample_tiers[name] = tier
    if not input_gb:
        parser.error("no sample sizes: give --sample NAME=GB, or a --log with size tier lines")

    rows = report(args.trace, input_gb, sample_tiers)
    if args.out:
        with args.out.open("w") as fh:
            write_tsv(rows, fh)
    else:
        write_tsv(rows, sys.stdout)


if __name__ == "__main__":
    main()
