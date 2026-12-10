"""Background subtraction, before and after: per channel on a core, cores × channels on a slide."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qc_html.charts import density_heatmap, matrix_heatmap
from qc_html.fmt import compact, esc
from qc_html.images import ImageBudget
from qc_html.overview import core_label, core_report, rollup
from qc_html.page import CoreContext, SlideContext, Tab, details, error_row, figure, status_row, table

CHECK = "Background subtraction compared by channel name"

CELLS_NOTE = """Each cell's mean intensity inside its outline, before (across) and after (up)
  subtraction, on log axes; the stronger the colour, the more cells in a square. The dashed line is no change.
  Subtraction lowers values, so cells fall below the line; the bottom row is cells pushed to
  zero, whose signal was removed with the background."""


def zero_pixel_table(cores: list[dict[str, Any]]) -> str:
    """Zero-pixel fraction before and after subtraction, per channel per core; "" without "before"."""
    have = [c for c in cores if "before" in c]
    if not have:
        return ""
    names = [
        n
        for n in have[0]["channels"]["table_names"]
        if all("before" in c["channels"]["per_channel"].get(n, {}) for c in have)
    ]
    if not names:
        return ""
    rows = []
    for n in names:
        per_core = []
        for c in have:
            m = c["channels"]["per_channel"][n]
            per_core.append(f"{m['before']['fraction_zero'] * 100:.1f}% → {m['fraction_zero'] * 100:.1f}%")
        rows.append([esc(n), esc(have[0]["channels"]["per_channel"][n].get("role", "—")), *per_core])
    return f"""
  <p class="note">Zero-valued pixels before and after subtraction, per channel per core.
  Subtraction clips at zero, so pixels driven to zero are signal it removed. A channel
  used only as background is never subtracted and should not move at all. A channel
  driven almost entirely to zero has been subtracted away rather than corrected &mdash;
  and seeing that on every core at once is what separates a wrong exposure in the marker
  sheet from one bad core.</p>
  {table(["Channel", "Role", *[esc(core_label(c)) for c in have]], rows)}"""


def pct(fraction: float) -> str:
    return f"{fraction * 100:.1f}%"


def core_check(before: dict[str, Any]) -> str:
    if "error" in before:
        return status_row(CHECK, False, before["error"])
    if before.get("matched_by") == "position":
        return status_row(CHECK, False, "paired by position: no original marker sheet", warn=True)
    return status_row(CHECK, True, "paired by marker_name")


def channel_images(ch: dict[str, Any], asset_dir: Path, budget: ImageBudget) -> str:
    """Before on the top row, after below: the whole image, then each zoom."""
    cols = [("Whole image", ch["before"], ch["after"], "")] + [
        (f"Zoom {k + 1}", z["before"], z["after"], f"({z['x0']:,}, {z['y0']:,}) &middot; {z['size']} px")
        for k, z in enumerate(ch.get("zooms") or [])
    ]
    figs = [figure(budget.add(asset_dir / b), f"{name}, before", sub) for name, b, _, sub in cols]
    figs += [figure(budget.add(asset_dir / a), f"{name}, after", sub) for name, _, a, sub in cols]
    return (
        f'<div style="flex:1 1 420px;display:grid;grid-template-columns:repeat({len(cols)},1fr);'
        f'gap:10px;max-width:{len(cols) * 180}px">{"".join(figs)}</div>'
    )


def channel_block(
    name: str, cells: dict[str, Any] | None, ch: dict[str, Any] | None, ctx: CoreContext
) -> str:
    line = (
        f"median {compact(cells['median_before'])} → {compact(cells['median_after'])}; "
        f"{pct(cells['fraction_zero_after'])} of cells pushed to zero"
        if cells
        else "Per-cell comparison not measured"
    )
    shown = (
        f" Before and after share one display range, "
        f"{compact(ch['display_min'])}&ndash;{compact(ch['display_max'])}."
        if ch
        else ""
    )
    chart = (
        density_heatmap(cells["hist2d"], cells["log1p_upper"], "mean before", "mean after") if cells else ""
    )
    images = channel_images(ch, ctx.asset_dir, ctx.budget) if ch and ctx.asset_dir else ""
    return f"""
<section>
  <h2>{esc(name)}</h2>
  <p class="note">{esc(line)}.{shown}</p>
  <div style="display:flex;flex-wrap:wrap;gap:22px;align-items:flex-start">{chart}{images}</div>
</section>
"""


def cells_note(cells: dict[str, Any] | None) -> str:
    if cells is None:
        return "Per-cell comparison not measured."
    if "error" in cells:
        return f"Per-cell comparison not measured: {esc(cells['error'])}"
    return f"{cells['n_cells']:,} cells sampled in {cells['n_windows']} windows of {cells['window']} px."


def core(ctx: CoreContext) -> Tab | None:
    before = ctx.metrics.get("before")
    shown = (ctx.images or {}).get("backsub")
    if not before and not shown:
        return None
    cells = ctx.metrics.get("backsub_cells")
    per_cell = (cells or {}).get("per_channel") or {}
    per_image = {ch["name"]: ch for ch in (shown or {}).get("channels", [])}
    removed = (before or {}).get("removed")
    checks = [core_check(before)] if before else []
    if shown and "error" in shown:
        checks.append(error_row("Before and after images drawn", shown["error"]))
    summary = table(
        ["Channel", "Median before", "Median after", "Cells pushed to zero"],
        [
            [esc(n), compact(c["median_before"]), compact(c["median_after"]), pct(c["fraction_zero_after"])]
            for n, c in per_cell.items()
        ],
    )
    body = f"""
<section>
  <h2>Background subtraction, before and after</h2>
  <p class="note">{CELLS_NOTE}</p>
  {"".join(checks)}
  <p class="note">{cells_note(cells)}</p>
  {f'<p class="note">Removed by subtraction, so not compared: {esc(", ".join(removed))}.</p>' if removed else ""}
  {details("Show as table", summary) if per_cell else ""}
</section>
""" + "".join(
        channel_block(n, per_cell.get(n), per_image.get(n), ctx)
        for n in dict.fromkeys([*per_image, *per_cell])
    )
    return Tab("background", "Background", body, checks)


def slide(ctx: SlideContext) -> Tab | None:
    cores = [c for c in ctx.cores if "before" in c or "backsub_cells" in c]
    if not cores:
        return None
    labels = [core_label(c) for c in cores]
    per = [(c.get("backsub_cells") or {}).get("per_channel") or {} for c in cores]
    cols = list(dict.fromkeys(n for p in per for n in p))
    heat = ""
    failed = [
        f"{core_label(c)} ({c['backsub_cells']['error']})"
        for c in cores
        if "error" in c.get("backsub_cells", {})
    ]
    failed_note = (
        f'<p class="note">Per-cell comparison not measured on {esc("; ".join(failed))}.</p>' if failed else ""
    )
    if cols:
        values = [[p[n]["fraction_zero_after"] if n in p else None for n in cols] for p in per]
        twin = table(
            ["Core", *cols],
            [
                [esc(r), *("–" if v is None else pct(v) for v in row)]
                for r, row in zip(labels, values, strict=True)
            ],
        )
        heat = f"""
  <p class="note">Share of each core's cells whose mean, per channel, subtraction pushed to zero.
  A column strongly coloured on every core points at the channel's exposure in the marker
  sheet; a row strongly coloured across channels points at one core. The scale runs from 0
  to 100% on every slide. Each core links to its per-cell plots.</p>
  {matrix_heatmap(labels, cols, values, pct, [core_report(c) + "#background" for c in cores], upper=1.0)}
  {details("Show as table", twin)}"""
    zeros = zero_pixel_table(ctx.cores)
    with_before = [c for c in cores if "before" in c]
    # On a TMA one sheet serves every core, so a pairing error usually leaves nothing to chart.
    checks = (
        [rollup(with_before, CHECK, lambda c: "error" not in c["before"], f"{len(with_before)} cores")]
        if with_before
        else []
    )
    if not heat and not zeros and not checks:
        return None
    body = f"""
<section>
  <h2>Background subtraction, before and after</h2>
  {"".join(checks)}
  {heat}
  {failed_note}
  {details("Zero pixels per channel and core", zeros) if heat and zeros else zeros}
  {'<p class="note">Nothing to compare: no core paired its channels before and after.</p>' if not heat and not zeros else ""}
</section>
"""
    return Tab("background", "Background", body, checks)
