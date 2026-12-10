#!/usr/bin/env python3
"""Render a qc_metrics.py JSON (plus optional crop PNGs) as one self-contained HTML page.

Standard library only, inline SVG, no network resources. Colour never identifies a
channel; every chart has a table twin.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qc_html.charts import column_chart, heat_legend, patch_heatmap  # noqa: E402
from qc_html.features import (  # noqa: E402
    channel_section,
    cycle_ratio_section,
    linking_section,
    nimbus_section,
    virtues_section,
)
from qc_html.fmt import compact, esc, method_of, thousands  # noqa: E402
from qc_html.he import he_section, load_he  # noqa: E402
from qc_html.page import JS, css, details, status_row, table, tile  # noqa: E402
from qc_html.preprocessing import load_registration, registration_section  # noqa: E402
from qc_html.segmentation import crops_section  # noqa: E402


def build(
    metrics: dict[str, Any],
    images: dict[str, Any] | None = None,
    asset_dir: Path | None = None,
    registration: dict[str, Any] | None = None,
    he: dict[str, Any] | None = None,
) -> str:
    img = metrics["image"]
    cells = metrics["cells"]
    channels = metrics["channels"]
    patches = metrics.get("patches")
    c, h, w = img["shape_cyx"]
    # The method tells apart the reports of two methods.
    heading = " &middot; ".join(esc(part) for part in (metrics["sample"], method_of(metrics)) if part)

    integrity = [
        status_row(
            "Table and image agree on channel names",
            channels["table_matches_image"],
            "identical" if channels["table_matches_image"] else "they differ, so intensities are ambiguous",
        )
    ]
    if "matches_marker_sheet" in channels:
        integrity.append(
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
        integrity.append(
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
        integrity.append(
            status_row(
                "A nuclear stain is declared",
                bool(dna),
                f"{len(dna)} channel(s): {', '.join(dna[:4])}"
                if dna
                else "no channel_role 'dna'; the cross-cycle check falls back to matching a channel name",
            )
        )
    degenerate_ok = cells["n_below_min_cell_area"] == 0
    integrity.append(
        status_row(
            f"No cells below {compact(cells['min_cell_area'])} px²",
            degenerate_ok,
            "none"
            if degenerate_ok
            else f"{thousands(cells['n_below_min_cell_area'])} cells "
            f"({cells['fraction_below_min_cell_area'] * 100:.3f}%), smallest {cells['min']:.1f} px²",
        )
    )
    if patches:
        empty_ok = patches["n_empty_patches"] == 0
        integrity.append(
            status_row(
                "Every patch produced cells",
                empty_ok,
                "all "
                + thousands(patches["n_patches"])
                + " patches"
                + ("" if empty_ok else f"; {patches['n_empty_patches']} empty"),
            )
        )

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
            tile(
                "Patches",
                thousands(patches["n_patches"]),
                f"{patches['n_empty_patches']} with no cells",
            )
        )

    area_chart = column_chart(
        cells["histogram"],
        cells["histogram_bin_width"],
        "cell area (px²)",
        "cells",
    )
    area_note = (
        f"Binned to p99 ({cells['histogram_upper']:,.0f} px&sup2;). "
        f"{thousands(cells['n_above_histogram_upper'])} cells fall above that and are not drawn; "
        f"the largest is {cells['max']:,.0f} px&sup2;."
    )
    area_table = table(
        ["Statistic", "px²"],
        [
            ["Minimum", f"{cells['min']:,.1f}"],
            ["p1", f"{cells['p1']:,.0f}"],
            ["p25", f"{cells['p25']:,.0f}"],
            ["Median", f"{cells['p50']:,.0f}"],
            ["p75", f"{cells['p75']:,.0f}"],
            ["p99", f"{cells['p99']:,.0f}"],
            ["p99.9", f"{cells['p99_9']:,.0f}"],
            ["Maximum", f"{cells['max']:,.0f}"],
            ["Mean", f"{cells['mean']:,.0f}"],
        ],
    )

    patch_block = ""
    if patches and patches.get("cells_per_patch"):
        counts = patches["cells_per_patch"]
        ilocs = patches.get("ilocs")
        rows = []
        for i, n in enumerate(counts):
            pos = f"({ilocs[i][0]}, {ilocs[i][1]})" if ilocs else str(i)
            rows.append([pos, thousands(n)])
        patch_block = f"""
<section>
  <h2>Cells per patch</h2>
  <p class="note">Laid out as the tiling grid, so an empty patch can be read against
  its neighbours: at the slide's edge that is background, in the middle of tissue it
  is a failure. Patches overlap by design, so the counts sum to
  {thousands(patches["centroid_assignments"])} against
  {thousands(patches["n_cells"])} cells &mdash; a cell in an overlap is counted by both
  patches it lands in.</p>
  {heat_legend(max(counts))}
  {patch_heatmap(counts, ilocs)}
  {details("Show as table", table(["Patch (x, y)", "Cells"], rows))}
</section>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QC report &middot; {heading}</title>
<style>{css()}</style>
</head>
<body>
<div id="tip" role="status" aria-live="polite"></div>
<div id="lightbox" role="dialog" aria-label="Enlarged image">
  <button id="lbclose" type="button" aria-label="Close">&times;</button>
  <img alt=""><figcaption></figcaption>
</div>
<div class="wrap">
<header>
  <div>
    <h1>QC report &middot; {heading}</h1>
    <div class="sub">Image element <strong>{esc(metrics["image_element"])}</strong>,
      {c} channels, {w:,} &times; {h:,} px<br>
      <code>{esc(metrics["store"])}</code></div>
  </div>
  <button id="theme" type="button">Toggle theme</button>
</header>

<section>
  <div class="herolabel">Cells segmented</div>
  <div class="hero">{esc(thousands(cells["n_cells"]))}</div>
  <div class="tiles">{"".join(tiles)}</div>
</section>

<section>
  <h2>Integrity checks</h2>
  <p class="note">Observations, not a verdict. This report sets no thresholds and
  returns no exit code: the numbers that would justify a threshold need more than
  one dataset behind them.</p>
  {"".join(integrity)}
</section>

{channel_section(channels)}

{cycle_ratio_section(metrics["cycle_ratio"]) if metrics.get("cycle_ratio") else ""}

{registration_section(registration)}{he_section(he)}

<section>
  <h2>Cell area distribution</h2>
  <p class="note">{area_note}</p>
  {area_chart}
  {details("Show as table", area_table)}
</section>

{linking_section(metrics["linking"]) if metrics.get("linking") else ""}

{nimbus_section(metrics["nimbus"]) if "nimbus" in metrics else ""}
{virtues_section(metrics["virtues"]) if "virtues" in metrics else ""}

{patch_block}

{crops_section(images, asset_dir) if images and asset_dir else ""}

<footer>Rendered by <code>bin/qc_report.py</code> from
<code>{esc(metrics["sample"])}</code> metrics. Self-contained: no external scripts,
fonts or network access.</footer>
</div>
<script>{JS}</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--metrics", required=True, type=Path, help="qc metrics JSON")
    ap.add_argument("--out", required=True, type=Path, help="HTML file to write")
    ap.add_argument(
        "--images",
        type=Path,
        help="qc_images.json from qc_images.py. Its PNGs are read from the same directory "
        "and inlined as base64, so the output stays a single self-contained file.",
    )
    ap.add_argument(
        "--registration",
        type=Path,
        help="Ashlar --qc-output directory; its overlays are inlined like the crops.",
    )
    ap.add_argument(
        "--he",
        type=Path,
        help="the store's H&E QC: he_qc/, registration_qc/ (absent when HE_REGISTER did not finish), he_warp.json, placement.json.",
    )
    args = ap.parse_args()

    metrics = json.loads(args.metrics.read_text())
    images = json.loads(args.images.read_text()) if args.images else None
    asset_dir = args.images.parent if args.images else None
    registration = load_registration(args.registration) if args.registration else None
    he = load_he(args.he) if args.he else None
    page = build(metrics, images, asset_dir, registration, he)
    args.out.write_text(page)

    print(f"[qc_report] {args.out} ({len(page.encode()) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
