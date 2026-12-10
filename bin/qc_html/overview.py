"""Slide-level roll-ups: per-core labels, totals and integrity checks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from qc_html.fmt import thousands
from qc_html.page import status_row


def core_label(metrics: dict[str, Any]) -> str:
    """Return the core name used by its report and merged elements."""
    return str(metrics.get("sample") or metrics.get("image_element") or "unknown")


def read_cores(paths: list[Path]) -> list[dict[str, Any]]:
    """Load every core's metrics, sorted by core name so runs diff cleanly."""
    cores = []
    for p in paths:
        d = json.loads(p.read_text())
        # Skip stub JSON so -stub still exercises the wiring.
        if d.get("stub"):
            continue
        cores.append(d)
    if not cores:
        raise ValueError(
            f"none of the {len(paths)} metrics file(s) carried real measurements. "
            "A stub run produces stub JSON, which has no numbers to summarise."
        )
    cores.sort(key=core_label)
    return cores


def slide_totals(cores: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum per-core counts into slide totals."""
    n_cells = sum(c["cells"]["n_cells"] for c in cores)
    degenerate = sum(c["cells"]["n_below_min_cell_area"] for c in cores)
    patched = [c for c in cores if c.get("patches")]
    return {
        "n_cores": len(cores),
        "n_cells": n_cells,
        "n_below_min_cell_area": degenerate,
        "fraction_below_min_cell_area": degenerate / n_cells if n_cells else 0.0,
        "n_patches": sum(c["patches"]["n_patches"] for c in patched),
        "n_empty_patches": sum(c["patches"]["n_empty_patches"] for c in patched),
        "median_cells_per_core": sorted(c["cells"]["n_cells"] for c in cores)[len(cores) // 2],
    }


def channel_sets(cores: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Map each distinct channel list (joined with " | ") to the cores that carry it."""
    out: dict[str, list[str]] = {}
    for c in cores:
        key = " | ".join(c["channels"]["table_names"])
        out.setdefault(key, []).append(core_label(c))
    return out


def rollup(cores: list[dict[str, Any]], label: str, ok, detail_ok: str) -> str:
    """Render one status row that passes only if `ok` holds for every core."""
    failed = [core_label(c) for c in cores if not ok(c)]
    return status_row(
        label,
        not failed,
        detail_ok
        if not failed
        else f"{len(failed)} of {len(cores)}: {', '.join(failed[:4])}" + ("…" if len(failed) > 4 else ""),
    )


def integrity_section(cores: list[dict[str, Any]], totals: dict[str, Any]) -> str:
    rows = [
        rollup(
            cores,
            "Every core's table and image agree on channel names",
            lambda c: c["channels"]["table_matches_image"],
            f"all {len(cores)} cores",
        )
    ]

    sets = channel_sets(cores)
    rows.append(
        status_row(
            "Every core carries the same channels",
            len(sets) == 1,
            f"{len(next(iter(sets)).split(' | '))} channels, identical across cores"
            if len(sets) == 1
            else f"{len(sets)} different channel lists: "
            + "; ".join(f"[{', '.join(v)}]" for v in sets.values()),
        )
    )

    if any("matches_marker_sheet" in c["channels"] for c in cores):
        rows.append(
            rollup(
                cores,
                "Every core matches the marker sheet",
                lambda c: c["channels"].get("matches_marker_sheet", True),
                f"all {len(cores)} cores",
            )
        )

    if any("roles" in c["channels"] for c in cores):
        rows.append(
            rollup(
                cores,
                "Every core declares a nuclear stain",
                lambda c: bool((c["channels"].get("roles") or {}).get("dna")),
                f"all {len(cores)} cores",
            )
        )
        rows.append(
            rollup(
                cores,
                "Every channel has a channel_role",
                lambda c: not c["channels"].get("channels_without_role"),
                f"all {len(cores)} cores",
            )
        )

    if any(c.get("cycle_ratio") for c in cores):
        rows.append(
            rollup(
                cores,
                "The cross-cycle nuclear check ran on every core",
                lambda c: bool((c.get("cycle_ratio") or {}).get("available")),
                f"all {len(cores)} cores",
            )
        )

    if any(c.get("patches") for c in cores):
        rows.append(
            status_row(
                "Every patch on the slide produced cells",
                totals["n_empty_patches"] == 0,
                f"all {totals['n_patches']} patches"
                if totals["n_empty_patches"] == 0
                else f"{totals['n_empty_patches']} of {totals['n_patches']} empty",
            )
        )

    degenerate_ok = totals["n_below_min_cell_area"] == 0
    rows.append(
        status_row(
            "No degenerate cells anywhere on the slide",
            degenerate_ok,
            "none"
            if degenerate_ok
            else f"{thousands(totals['n_below_min_cell_area'])} cells "
            f"({totals['fraction_below_min_cell_area'] * 100:.3f}% of the slide)",
        )
    )
    return "".join(rows)
