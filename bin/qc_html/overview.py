"""The Overview tab: hero number, tiles and integrity checks, plus the slide-level roll-ups."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from qc_html.fmt import compact, esc, method_of, thousands
from qc_html.page import CoreContext, SlideContext, Tab, status_row, table, tile

INTEGRITY_NOTE = """Observations, not a verdict. This report sets no thresholds and
  returns no exit code: the numbers that would justify a threshold need more than
  one dataset behind them."""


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


def channel_checks(channels: dict[str, Any]) -> list[str]:
    """One core's channel-name and channel-role checks."""
    rows = [
        status_row(
            "Table and image agree on channel names",
            channels["table_matches_image"],
            "identical" if channels["table_matches_image"] else "they differ, so intensities are ambiguous",
        )
    ]
    if "matches_marker_sheet" in channels:
        rows.append(
            status_row(
                "Image matches the marker sheet",
                channels["matches_marker_sheet"],
                "identical"
                if channels["matches_marker_sheet"]
                else f"sheet says {', '.join(channels['marker_sheet_names'][:4])}…",
            )
        )
    # Skipped, not passed, when the sheet has no roles.
    if "roles" in channels:
        unroled = channels.get("channels_without_role") or []
        rows.append(
            status_row(
                "Every channel has a channel_role",
                not unroled,
                "all declared"
                if not unroled
                else f"{len(unroled)} without one: {', '.join(unroled[:4])}"
                + ("…" if len(unroled) > 4 else ""),
            )
        )
        dna = channels["roles"].get("dna") or []
        rows.append(
            status_row(
                "A nuclear stain is declared",
                bool(dna),
                f"{len(dna)} channel(s): {', '.join(dna[:4])}"
                if dna
                else "no channel_role 'dna'; the cross-cycle check falls back to matching a channel name",
            )
        )
    return rows


def core(ctx: CoreContext, checks: list[str]) -> Tab:
    """Hero, tiles and integrity checks of one core or whole-slide image."""
    metrics = ctx.metrics
    img, cells, channels, patches = (
        metrics["image"],
        metrics["cells"],
        metrics["channels"],
        metrics.get("patches"),
    )
    _, h, w = img["shape_cyx"]
    tiles = [
        tile("Channels", str(channels["n_channels"]), f"{img['dtype']}, {img['n_pyramid_levels']} levels"),
        tile("Image", f"{w:,} × {h:,}", f"{w * h / 1e6:,.0f} megapixels per channel"),
        tile(
            "Median cell area",
            f"{cells['p50']:,.0f} px²",
            f"p1 {cells['p1']:,.0f} · p99 {cells['p99']:,.0f}",
        ),
        tile(
            "Below min area",
            thousands(cells["n_below_min_cell_area"]),
            f"under {compact(cells['min_cell_area'])} px²",
        ),
    ]
    if patches:
        tiles.append(
            tile("Patches", thousands(patches["n_patches"]), f"{patches['n_empty_patches']} with no cells")
        )
    slide_link = (
        f'<p class="note">One core of a dearrayed slide: the slide-wide view is in the '
        f'<a href="{esc(ctx.slide_report)}">slide report</a>.</p>'
        if ctx.slide_report
        else ""
    )
    body = f"""
<section>
  {slide_link}
  <div class="herolabel">Cells segmented</div>
  <div class="hero">{esc(thousands(cells["n_cells"]))}</div>
  <div class="tiles">{"".join(tiles)}</div>
</section>

<section>
  <h2>Integrity checks</h2>
  <p class="note">{INTEGRITY_NOTE}</p>
  {"".join(channel_checks(channels) + checks)}
</section>
"""
    return Tab("overview", "Overview", body)


def core_report(c: dict[str, Any]) -> str:
    """The file name of a core's report; reports publish flat to qc/, so it is also the href."""
    return "_".join(p for p in (core_label(c), method_of(c)) if p) + "_qc_report.html"


def slide(ctx: SlideContext, checks: list[str]) -> Tab:
    """Slide totals, the integrity roll-up and a link to every core's report."""
    cores = ctx.cores
    totals = slide_totals(cores)
    tiles = [
        tile("Cores", str(totals["n_cores"]), "merged into one store"),
        tile("Median per core", compact(totals["median_cells_per_core"]), "cells"),
        tile("Channels", str(cores[0]["channels"]["n_channels"]), "per core"),
        tile(
            "Patches",
            str(totals["n_patches"]),
            f"{totals['n_empty_patches']} with no cells" if totals["n_patches"] else "not tiled",
        ),
    ]
    rows = [
        [
            f'<a href="{esc(core_report(c))}">{esc(core_label(c))}</a>',
            thousands(c["cells"]["n_cells"]),
            f"{c['cells']['n_cells'] / totals['n_cells'] * 100:.1f}%" if totals["n_cells"] else "–",
        ]
        for c in cores
    ]
    body = f"""
<section>
  <div class="herolabel">Cells on the slide</div>
  <div class="hero">{esc(thousands(totals["n_cells"]))}</div>
  <div class="tiles">{"".join(tiles)}</div>
</section>

<section>
  <h2>Integrity checks</h2>
  <p class="note">Rolled up across every core: a check passes only when all of them pass,
  and the cores that did not are named. A slide is not partly sound &mdash; one core
  disagreeing about its channels is a fact about the slide. Observations, not a verdict:
  this report sets no thresholds and returns no exit code.</p>
  {integrity_section(cores, totals)}{"".join(checks)}
</section>

<section>
  <h2>Cores</h2>
  <p class="note">Each core's own report, with its crops and per-channel detail, sits beside
  this file.</p>
  {table(["Core", "Cells", "Share of slide"], rows)}
</section>
"""
    return Tab("overview", "Overview", body)
