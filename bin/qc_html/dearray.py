"""The Dearray tab: Coreograph's sweep and choice, the core regions, and each core's crop."""

from __future__ import annotations

from typing import Any

from qc_html.fmt import esc
from qc_html.overview import core_label, core_report
from qc_html.page import CoreContext, SlideContext, Tab, error_row, figure, status_row, table

CORE_HEADERS = ["Core", "Crop h × w (px)", "Clipped", "Other cores in the crop"]

TMA_MAP_NOTE = """<code>tma_map</code> in <code>preprocessing/dearray/</code> is Coreograph's
  per-core refinement, not the sweep's detection; outlines differ."""


def core_row(region: dict[str, Any], name: str, names: dict[int, str]) -> list[str]:
    """One core's crop size, clipping and the other cores whose centre lies in its crop."""
    h, w = region["crop_hw"]
    others = [names.get(n, f"core {n}") for n in region.get("other_cores_in_crop") or []]
    return [
        name,
        f"{h:,} × {w:,}",
        "yes" if region["clipped"] else "no",
        esc(", ".join(others)) if others else "none",
    ]


def selection_check(sel: dict[str, Any] | None) -> list[str]:
    """The sweep's choice as a status row: its warning, or the factor and buffer chosen."""
    if not sel:
        return []
    return [
        status_row(
            "The chosen factor finds the expected cores at the expected size",
            not sel.get("warning"),
            sel.get("warning") or f"chosen k={sel.get('downsample_factor')}, buffer {sel.get('buffer')}",
            warn=True,
        )
    ]


def sweep_section(files: Any, budget: Any) -> str:
    rows = files.sweep
    if not rows:
        return ""
    cols = [c for c in rows[0] if c != "warning"]

    def cell(v: str | None, bold: bool) -> str:
        v = esc(v) if v else "–"
        return f"<strong>{v}</strong>" if bold else v

    body = [[cell(r.get(c), r.get("selected") == "true") for c in cols] for r in rows]
    status = "".join(selection_check(files.selection))
    fig = (
        figure(budget.add(files.sweep_png), "Cores detected at each downsample factor k", "one panel per k")
        if files.sweep_png
        else ""
    )
    return f"""
<section>
  <h2>Coreograph sweep</h2>
  <p class="note">Coreograph ran at each downsample factor k; the row in bold is the one the
  pipeline chose, with the lowest score (count error weighs three times the diameter error
  and the size spread). Its buffer sets Coreograph's crop size. {TMA_MAP_NOTE}</p>
  {status}
  {table(cols, body)}
  <div class="gallery">{fig}</div>
</section>
"""


def region_checks(cores: list[dict[str, Any]], names: dict[int, str]) -> list[str]:
    with_region = [c for c in cores if c.get("region")]
    clipped = [core_label(c) for c in with_region if c["region"]["clipped"]]
    crowded = [
        f"{core_label(c)} holds "
        + ", ".join(names.get(n, f"core {n}") for n in c["region"]["other_cores_in_crop"])
        for c in with_region
        if c["region"].get("other_cores_in_crop")
    ]
    n = len(with_region)
    return [
        status_row(
            "No core clipped by its crop",
            not clipped,
            f"all {n} cores inside their crop"
            if not clipped
            else f"{len(clipped)} of {n}: {', '.join(clipped)}; cells at their edges are lost",
            warn=True,
        ),
        status_row(
            "No crop holds another core's centre",
            not crowded,
            f"all {n} crops" if not crowded else f"{len(crowded)} of {n}: {'; '.join(crowded)}",
            warn=True,
        ),
    ]


def regions_section(files: Any, cores: list[dict[str, Any]], names: dict[int, str], budget: Any) -> str:
    summary = files.regions or {}
    facts = []
    if summary.get("crop_px"):
        facts.append(f"Crops are {summary['crop_px']:,} px square at full resolution")
    if summary.get("median_diameter_px"):
        facts.append(f"the median core is {summary['median_diameter_px']:,.0f} px across")
    fact_line = ("; ".join(facts) + ".") if facts else ""
    fig = (
        figure(
            budget.add(files.regions_png),
            "Core regions over the slide",
            "red: each detected core &middot; cyan: the region segmented for it &middot; yellow: its crop",
        )
        if files.regions_png
        else ""
    )
    rows = [
        core_row(c["region"], f'<a href="{esc(core_report(c))}#dearray">{esc(core_label(c))}</a>', names)
        for c in cores
        if c.get("region")
    ]
    return f"""
<section>
  <h2>Core regions</h2>
  <p class="note">Each core is segmented inside its own region, within the crop Coreograph
  cut around it. A clipped core lost tissue at the crop's edge; another core's centre inside
  a crop means the crop holds a neighbour too. {fact_line}</p>
  <div class="gallery">{fig}</div>
  {table(CORE_HEADERS, rows) if rows else ""}
</section>
"""


def slide(ctx: SlideContext) -> Tab | None:
    files = ctx.files
    if not files or not (files.regions or files.sweep):
        return None
    names = {c["region"]["core"]: core_label(c) for c in ctx.cores if c.get("region")}
    body = sweep_section(files, ctx.budget)
    if files.regions or files.regions_png or names:
        body += regions_section(files, ctx.cores, names, ctx.budget)
    checks = (selection_check(files.selection) if files.sweep else []) + (
        region_checks(ctx.cores, names) if names else []
    )
    return Tab("dearray", "Dearray", body, checks)


def core(ctx: CoreContext) -> Tab | None:
    region = ctx.metrics.get("region")
    if not region:
        return None
    name = core_label(ctx.metrics)
    row = core_row(region, esc(name), {region["core"]: name})
    ov = (ctx.images or {}).get("overview")
    fig, checks = "", []
    if ov and "error" in ov:
        checks = [error_row("This core's crop drawn", ov["error"])]
        fig = checks[0]
    elif ov and ctx.asset_dir:
        h, w = region["crop_hw"]
        area = ov.get("region_area_px")
        sub = f"1:{ov['scale']}" + (
            f" &middot; region {area:,.0f} px² ({area / (h * w) * 100:.0f}% of the crop)" if area else ""
        )
        fig = figure(
            ctx.budget.add(ctx.asset_dir / ov["file"]),
            "This core's crop, nuclear stain, with its region outlined in yellow",
            sub,
        )
    link = (
        f'<p class="note">The sweep and every core\'s region are in the '
        f'<a href="{esc(ctx.slide_report)}#dearray">slide report</a>.</p>'
        if ctx.slide_report
        else ""
    )
    body = f"""
<section>
  <h2>This core's crop</h2>
  <p class="note">Coreograph cut this crop around the core; segmentation ran inside the
  core's own region. A clipped core lost tissue at the crop's edge.</p>
  {link}
  {table(CORE_HEADERS, [row])}
  <div class="gallery" style="max-width:560px">{fig}</div>
</section>
"""
    return Tab("dearray", "Dearray", body, checks)
