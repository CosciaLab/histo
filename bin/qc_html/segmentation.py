"""Segmentation crops and the per-core segmentation table."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qc_html.charts import hbar_chart
from qc_html.fmt import esc, thousands
from qc_html.overview import core_label
from qc_html.page import details, figure, inline_png, table


def crops_section(images: dict[str, Any], asset_dir: Path) -> str:
    """Render the segmentation crops, densest first."""
    crops = images.get("crops") or []
    if not crops:
        return ""
    total = crops[0].get("n_nonempty_windows", 0)
    figs = []
    for c in crops:
        path = asset_dir / c["file"]
        if not path.exists():
            continue
        figs.append(
            figure(
                inline_png(path),
                f"{esc(c['density_band'])} &middot; {thousands(c['n_cells'])} cells",
                f"({c['x0']:,}, {c['y0']:,}) &middot; {c['width']}&times;{c['height']} px "
                f"&middot; rank {c['density_rank']} of {total} "
                f"&middot; {c['n_outlines']} outlines drawn",
            )
        )
    if not figs:
        return ""
    first = crops[0]
    return f"""
<section>
  <h2>Segmentation overlay</h2>
  <p class="note">{first["width"]}&times;{first["height"]} px windows at full
  resolution, showing <strong>{esc(first["channel"])}</strong> in grey with the
  segmentation boundary drawn in
  <span style="color:#d03b3b"><strong>red</strong></span> at 80% opacity, outline only so
  the pixels under the mask stay visible. Click any crop to enlarge it in place. Windows are chosen across the density range rather than
  at random, because segmentation fails differently in packed tissue than at a sparse
  edge, and a random sample of a mostly-empty slide is mostly background. All crops
  share one display range, {thousands(first["display_min"])}&ndash;{thousands(first["display_max"])},
  so a dim region looks dim instead of being brightened to match. Outline counts exceed
  cell counts because a cell straddling the frame is still drawn, and a window at the
  image's right or bottom edge is clipped to what exists, so its stated size is smaller
  than the rest.</p>
  <div class="gallery">{"".join(figs)}</div>
</section>
"""


def cores_section(cores: list[dict[str, Any]], totals: dict[str, Any]) -> str:
    """Render cell count per core as a chart and table."""
    chart = hbar_chart(
        [(core_label(c), float(c["cells"]["n_cells"])) for c in cores],
        "cells",
        lambda v: thousands(v),
    )
    rows = []
    for c in cores:
        cells = c["cells"]
        patches = c.get("patches")
        share = cells["n_cells"] / totals["n_cells"] * 100 if totals["n_cells"] else 0.0
        _, h, w = c["image"]["shape_cyx"]
        rows.append(
            [
                esc(core_label(c)),
                thousands(cells["n_cells"]),
                f"{share:.1f}%",
                f"{w:,} × {h:,}",
                thousands(cells["n_below_min_cell_area"]),
                f"{patches['n_patches']} ({patches['n_empty_patches']} empty)" if patches else "not tiled",
            ]
        )
    return f"""
<section>
  <h2>Cells per core</h2>
  <p class="note">The slide holds {esc(thousands(totals["n_cells"]))} cells across
  {totals["n_cores"]} cores, a median of {esc(thousands(totals["median_cells_per_core"]))} each.
  A core well below its neighbours either lost tissue or failed segmentation; neither is
  visible from inside that core's own report, where the count has nothing to be small
  against. Each core's full report, with its crops, sits beside this file.</p>
  {chart}
  {
        details(
            "Show as table",
            table(
                ["Core", "Cells", "Share of slide", "Image", "Below min area", "Patches"],
                rows,
            ),
        )
    }
</section>
"""
