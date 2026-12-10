"""The Segmentation tab: cell area, cells per patch, crops, overview, projection, and cells per core on a slide."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qc_html.charts import column_chart, hbar_chart, heat_legend, patch_heatmap
from qc_html.fmt import compact, esc, thousands
from qc_html.images import ImageBudget
from qc_html.overview import core_label, slide_totals
from qc_html.page import CoreContext, SlideContext, Tab, details, error_row, figure, status_row, table


def crops_section(images: dict[str, Any], asset_dir: Path, budget: ImageBudget) -> str:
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
                budget.add(path),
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


def area_section(cells: dict[str, Any]) -> str:
    """Cell area histogram up to p99, with its percentiles as the table twin."""
    chart = column_chart(cells["histogram"], cells["histogram_bin_width"], "cell area (px²)", "cells")
    note = (
        f"Binned to p99 ({cells['histogram_upper']:,.0f} px&sup2;). "
        f"{thousands(cells['n_above_histogram_upper'])} cells fall above that and are not drawn; "
        f"the largest is {cells['max']:,.0f} px&sup2;."
    )
    stats = table(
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
    return f"""
<section>
  <h2>Cell area distribution</h2>
  <p class="note">{note}</p>
  {chart}
  {details("Show as table", stats)}
</section>
"""


def patch_section(patches: dict[str, Any] | None) -> str:
    """Cells per patch laid out as the tiling grid; empty without per-patch counts."""
    if not patches or not patches.get("cells_per_patch"):
        return ""
    counts = patches["cells_per_patch"]
    ilocs = patches.get("ilocs")
    rows = []
    for i, n in enumerate(counts):
        pos = f"({ilocs[i][0]}, {ilocs[i][1]})" if ilocs else str(i)
        rows.append([pos, thousands(n)])
    return f"""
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


OVERVIEW_DRAWN = "Whole image drawn"
PROJECTION_DRAWN = "Projection rebuilt in the crop windows"


def overview_section(
    ov: dict[str, Any] | None, shape_cyx: list[int], asset_dir: Path, budget: ImageBudget
) -> str:
    """The whole image with the region segmented outlined, and that region's area."""
    if ov and "error" in ov:
        return f"<section><h2>Whole image</h2>{error_row(OVERVIEW_DRAWN, ov['error'])}</section>"
    if not ov or not (asset_dir / ov["file"]).exists():
        return ""
    area = ov.get("region_area_px")
    _, h, w = shape_cyx
    note = (
        f"Region segmented: {area:,.0f} px² ({area / (h * w) * 100:.0f}% of the image), outlined in yellow."
        if area is not None
        else "No tissue region in the store, so nothing is outlined."
    )
    fig = figure(budget.add(asset_dir / ov["file"]), "The whole image, nuclear stain", f"1:{ov['scale']}")
    return f"""
<section>
  <h2>Whole image</h2>
  <p class="note">{note}</p>
  <div class="gallery" style="max-width:560px">{fig}</div>
</section>
"""


def dominant_warning(d: dict[str, Any]) -> str:
    """project_channels.py's warning, pointing at the preview here instead of its file."""
    return (
        f"{d['marker']} is the brightest marker in {d['win_share']:.0%} of '{d['channel']}' pixels, "
        f"so that channel is mostly {d['marker']}. Check the projection preview; the marker sheet's "
        "segmentation column can leave it out."
    )


def projection_checks(summary: dict[str, Any]) -> list[str]:
    return [
        status_row(f"No marker dominates the {d['channel']} channel", False, dominant_warning(d), warn=True)
        for d in summary.get("dominant") or []
    ]


def projection_section(proj: dict[str, Any], asset_dir: Path, budget: ImageBudget) -> str:
    """The two-channel image Cellpose segmented: how it was built, its preview and crops."""
    if "error" in proj:
        return (
            f"<section><h2>Projection for Cellpose</h2>{error_row(PROJECTION_DRAWN, proj['error'])}</section>"
        )
    s = proj["summary"]
    figs = []
    if proj.get("preview") and (asset_dir / proj["preview"]).exists():
        figs.append(
            figure(
                budget.add(asset_dir / proj["preview"]),
                "Projection, whole image",
                "nuclear magenta &middot; cell green",
            )
        )
    for c in proj.get("crops") or []:
        if (asset_dir / c["file"]).exists():
            figs.append(
                figure(
                    budget.add(asset_dir / c["file"]),
                    f"({c['x0']:,}, {c['y0']:,})",
                    f"{c['width']}&times;{c['height']} px &middot; cell outlines in red",
                )
            )
    tables = [
        table(
            ["Marker", "lo", "hi", "Brightest in"],
            [[esc(c["marker"]), f"{c['lo']:,.1f}", f"{c['hi']:,.1f}", f"{c['win_share']:.0%}"] for c in used],
            caption=ch,
        )
        for ch, used in s["channels"].items()
    ]
    smooth = f", smoothed with a Gaussian of sigma {s['sigma']:g} px" if s.get("sigma") else ""
    where = ", inside the tissue" if s.get("tissue_masked") else ""
    dropped = s.get("dropped_constant") or []
    left_out = f" Left out as constant: {esc(', '.join(dropped))}." if dropped else ""
    return f"""
<section>
  <h2>Projection for Cellpose</h2>
  <p class="note">Cellpose segmented a two-channel projection, not the stored image. Each
  marker is rescaled to [0, 1] between its p{s["low_percentile"]:g} and p{s["high_percentile"]:g}
  (lo and hi below, measured on pyramid level {s["percentile_level"]}{where}){smooth}, then
  each channel's markers are combined by {esc(s["method"])}. Markers chosen by
  {esc(s["selected_by"])}.{left_out} "Brightest in" is the share of pixels where the marker
  is the brightest of its channel; one marker above half decides that channel alone. The crops
  rebuild the projection in the segmentation overlay's windows at full resolution.</p>
  {"".join(projection_checks(s))}
  {"".join(tables)}
  <div class="gallery">{"".join(figs)}</div>
</section>
"""


def core_checks(cells: dict[str, Any], patches: dict[str, Any] | None) -> list[str]:
    degenerate_ok = cells["n_below_min_cell_area"] == 0
    rows = [
        status_row(
            f"No cells below {compact(cells['min_cell_area'])} px²",
            degenerate_ok,
            "none"
            if degenerate_ok
            else f"{thousands(cells['n_below_min_cell_area'])} cells "
            f"({cells['fraction_below_min_cell_area'] * 100:.3f}%), smallest {cells['min']:.1f} px²",
        )
    ]
    if patches:
        empty_ok = patches["n_empty_patches"] == 0
        rows.append(
            status_row(
                "Every patch produced cells",
                empty_ok,
                "all "
                + thousands(patches["n_patches"])
                + " patches"
                + ("" if empty_ok else f"; {patches['n_empty_patches']} empty"),
            )
        )
    return rows


def core(ctx: CoreContext) -> Tab:
    cells, patches = ctx.metrics["cells"], ctx.metrics.get("patches")
    images, asset_dir = (ctx.images or {}), ctx.asset_dir
    crops = crops_section(images, asset_dir, ctx.budget) if images and asset_dir else ""
    # On a TMA core the Dearray tab shows the overview, over the core's crop.
    overview = (
        overview_section(images.get("overview"), ctx.metrics["image"]["shape_cyx"], asset_dir, ctx.budget)
        if asset_dir and not ctx.metrics.get("region")
        else ""
    )
    proj = images.get("projection")
    projection = projection_section(proj, asset_dir, ctx.budget) if proj and asset_dir else ""
    comparison = (
        f"""
<section>
  <h2>Cellpose and InstanSeg compared</h2>
  <p class="note">Both methods segmented cells here; their agreement, cell by cell, is in
  <a href="{esc(ctx.comparison)}">{esc(ctx.comparison)}</a>.</p>
</section>
"""
        if ctx.comparison
        else ""
    )
    body = area_section(cells) + patch_section(patches) + overview + crops + projection + comparison
    checks = core_checks(cells, patches)
    ov = images.get("overview")
    if overview and ov and "error" in ov:
        checks.append(error_row(OVERVIEW_DRAWN, ov["error"]))
    if proj:
        checks += (
            [error_row(PROJECTION_DRAWN, proj["error"])]
            if "error" in proj
            else projection_checks(proj["summary"])
        )
    return Tab("segmentation", "Segmentation", body, checks)


def slide(ctx: SlideContext) -> Tab:
    return Tab("segmentation", "Segmentation", cores_section(ctx.cores, slide_totals(ctx.cores)))
