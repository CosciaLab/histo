"""H&E: loading its QC, the whole-slide placement and GrandQC, and the per-store and per-slide sections."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from qc_html.fmt import esc, or_dash
from qc_html.images import ImageBudget
from qc_html.overview import core_label
from qc_html.page import CoreContext, SlideContext, Tab, details, figure, status_row, table, tile


def load_he(he_dir: Path) -> dict[str, Any]:
    """Read one store's H&E QC as the QC subworkflow stages it; registration_qc/ is absent when HE_REGISTER did not finish."""

    def read(name: str) -> dict[str, Any] | None:
        p = he_dir / name
        return json.loads(p.read_text()) if p.exists() else None

    images = {
        "overlay": he_dir / "he_qc" / "overlay.jpg",
        "overview": he_dir / "registration_qc" / "overview.jpg",
        "crops": he_dir / "registration_qc" / "crops.jpg",
        "placement": he_dir / "placement.jpg",
    }
    return {
        "grandqc": read("he_qc/he_qc.json"),
        "registration_qc": read("registration_qc/summary.json"),
        "warp": read("he_warp.json"),
        "placement": read("placement.json"),
        # Stub images are empty files.
        "images": {k: str(p) for k, p in images.items() if p.exists() and p.stat().st_size},
    }


def he_stage(he: dict[str, Any]) -> str:
    """The map the warped H&E went through, as a reader should see it."""
    stage = (he.get("warp") or {}).get("stage_used") or (he.get("registration_qc") or {}).get("stage_used")
    return "placement only" if stage == "placement" else str(stage or "unknown")


def he_status(he: dict[str, Any]) -> tuple[str, str | None]:
    """Registration status (ok, failed or did_not_finish) and its error."""
    reg = he.get("registration_qc") or {}
    return (he.get("warp") or {}).get("registration") or reg.get("status") or "unknown", reg.get("error")


def he_landmarks(he: dict[str, Any]) -> tuple[float | None, str | None]:
    """Auto-landmark median (µm) and "n of N" landmarks found at the stage used."""
    reg = he.get("registration_qc") or {}
    stage = reg.get("stage_used")
    return (reg.get("auto_landmark_median_um") or {}).get(stage), landmarks_found(reg, stage)


def landmarks_found(reg: dict[str, Any], stage: str | None) -> str | None:
    """Landmarks found of those tried at one stage, as "n of N"; None if not measured."""
    n = (reg.get("auto_landmark_n") or {}).get(stage)
    tried = (reg.get("auto_landmark_tried") or {}).get(stage)
    if n is None:
        return None
    return f"{n} of {tried}" if tried is not None else str(n)


def no_landmarks(he: dict[str, Any]) -> bool:
    """True when the stage used found no automatic landmark, so nothing checked the registration."""
    reg = he.get("registration_qc") or {}
    return (reg.get("auto_landmark_n") or {}).get(reg.get("stage_used")) == 0


def placement_section(jpg: Path, budget: ImageBudget) -> str:
    """The whole mIF slide placed on the whole H&E, the pose registration starts from.

    The gap is in the placement status row, so it is not repeated under the figure.
    """
    fig = figure(
        budget.add(jpg), "The H&amp;E with the placed mIF nuclei density in green, outlined in yellow"
    )
    return f"""
<section>
  <h2>Whole-slide placement</h2>
  <p class="note">Before registration, the whole mIF slide is placed on the whole H&amp;E by
  matching nuclei density at every rotation, with and without a mirror; registration starts
  from this pose. The gap is how far the next distinct pose scored below the best: a small gap
  means two poses fit almost equally well, so check that the green lies on the tissue it should.</p>
  <div class="gallery" style="max-width:560px">{fig}</div>
</section>
"""


def grandqc_section(gqc: dict[str, Any], overlay: Path | None, budget: ImageBudget) -> str:
    """GrandQC's tissue fraction and artefact classes over the whole H&E slide."""
    class_rows = [
        [esc(c["name"]), or_dash(c["area_percent_of_tissue"], ".1f", "%")] for c in gqc.get("classes", [])
    ]
    fig = (
        # Capped: a whole-slide overview, not a detail view.
        f'<div class="gallery" style="max-width:560px">'
        f"{figure(budget.add(overlay), 'GrandQC classes over the H&amp;E')}</div>"
        if overlay
        else ""
    )
    return f"""
<section>
  <h2>H&amp;E artefacts (GrandQC)</h2>
  <p class="note">Over the whole H&amp;E slide.
  Tissue covers {or_dash(gqc.get("tissue_fraction"), ".0%")} of the slide.
  Advisory only: GrandQC is not validated on Zeiss scans or post-mIF H&amp;E (a grey or tinted
  background inflates tissue and artefacts), so check the overlay; nothing is dropped on it.</p>
  {table(["Class", "Share of tissue"], class_rows)}
  {fig}
</section>
"""


def he_checks(he: dict[str, Any]) -> list[str]:
    """One store's registration status rows; shown in the tab and in Overview's integrity list."""
    place = he.get("placement") or {}
    images = he.get("images") or {}
    stage = he_stage(he)
    status, error = he_status(he)

    status_detail = {
        "ok": "finished",
        "failed": f"failed: {error or 'no error recorded'}; the stages that finished are kept",
        "did_not_finish": "did not finish (killed or crashed; see the HE_REGISTER task log)",
    }.get(status, status)
    rows = [
        status_row("H&E registration finished", status == "ok", status_detail),
        status_row(
            "H&E registered to this image, not only placed",
            stage != "placement only",
            f"finest map used: {stage}"
            if stage != "placement only"
            else "placement only: the H&E follows the coarse whole-slide placement, with no correction for this image",
            warn=True,
        ),
    ]
    if place:
        ambiguous = bool(place.get("ambiguous"))
        rows.append(
            status_row(
                "H&E placement is unambiguous",
                not ambiguous,
                f"gap {place['gap']:.2f}: the next distinct pose scored {place['gap']:.0%} below the best"
                + ("; ambiguous" if ambiguous else "")
                + (", check the registration overview" if ambiguous and "overview" in images else ""),
                warn=True,
            )
        )

    if no_landmarks(he):
        rows.append(
            status_row(
                "Automatic landmarks found at the stage used",
                False,
                f"{he_landmarks(he)[1]}: the registration could not be checked automatically; look at the crops",
                warn=True,
            )
        )
    return rows


def he_section(he: dict[str, Any] | None, budget: ImageBudget, grandqc: bool = True) -> str:
    """Render the H&E: GrandQC (when `grandqc`), coarse placement, registration and its automatic QC."""
    if he is None:
        return ""
    reg = he.get("registration_qc") or {}
    gqc = he.get("grandqc") if grandqc else None
    images = he.get("images") or {}
    stage = he_stage(he)
    rows = he_checks(he)
    median, n = he_landmarks(he)
    tiles_html = [
        tile("Map used", stage, "finest stage available"),
        tile(
            "Auto-landmark median",
            or_dash(median, unit=" µm"),
            f"{n} landmarks found" if n is not None else "not measured",
        ),
        tile("Round trip p95", or_dash(reg.get("round_trip_p95_um"), unit=" µm"), "mIF → H&E → mIF"),
        tile(
            "Folded tissue", or_dash(reg.get("folded_tissue_percent"), unit="%"), "where the map folds over"
        ),
    ]
    landmark_rows = [
        [esc(s), or_dash(v, unit=" µm"), landmarks_found(reg, s) or "–"]
        for s, v in (reg.get("auto_landmark_median_um") or {}).items()
    ]
    landmark_table = (
        details(
            "Auto-landmark median per stage", table(["Stage", "Median", "Landmarks found"], landmark_rows)
        )
        if landmark_rows
        else ""
    )
    figs = []
    if "overview" in images:
        figs.append(
            figure(
                budget.add(Path(images["overview"])),
                "mIF DNA (inverted) &middot; H&amp;E on the mIF grid &middot; checkerboard of the two",
                "edges should run on across the squares",
            )
        )
    if "crops" in images:
        figs.append(
            figure(
                budget.add(Path(images["crops"])), "160 µm windows at full resolution", "same three panels"
            )
        )
    gallery = f'<div class="gallery">{"".join(figs)}</div>' if figs else ""

    overlay = Path(images["overlay"]) if "overlay" in images else None
    grandqc = grandqc_section(gqc, overlay, budget) if gqc else ""

    return f"""
<section>
  <h2>H&amp;E registration</h2>
  <p class="note">The H&amp;E is placed on the whole mIF slide, then VALIS registers it to
  this image in stages (rigid, non-rigid, and micro on a whole slide); the warped H&amp;E in the store uses the
  finest stage that finished. Automatic landmarks match mIF nuclei to hematoxylin and cannot
  see errors larger than their search window, so these numbers are indicators; only
  hand-drawn landmarks (<code>tools/he_landmark_error.py</code>) measure accuracy.</p>
  <div class="tiles">{"".join(tiles_html)}</div>
  {"".join(rows)}
  {landmark_table}
  {gallery}
</section>
{grandqc}
"""


def he_cores_checks(cores: list[dict[str, Any]]) -> list[str]:
    """The slide's roll-up of each core's registration; shown in the tab and in Overview."""
    have = [c for c in cores if c.get("he")]
    if not have:
        return []
    placed = [core_label(c) for c in have if he_stage(c["he"]) == "placement only"]
    unfinished = [core_label(c) for c in have if he_status(c["he"])[0] != "ok"]
    place = have[0]["he"].get("placement") or {}
    checks = [
        status_row(
            "Every core's H&E registration finished",
            not unfinished,
            f"all {len(have)} cores"
            if not unfinished
            else f"{len(unfinished)} of {len(have)}: {', '.join(unfinished)}",
        ),
        status_row(
            "Every core's H&E registered, not only placed",
            not placed,
            f"all {len(have)} cores"
            if not placed
            else f"placement only on {len(placed)}: {', '.join(placed)}",
            warn=True,
        ),
    ]
    blind = [core_label(c) for c in have if no_landmarks(c["he"])]
    if blind:
        checks.append(
            status_row(
                "Every core found automatic landmarks",
                False,
                f"none found on {len(blind)}: {', '.join(blind)}; look at their crops",
                warn=True,
            )
        )
    if place:
        checks.append(
            status_row(
                "The slide's H&E placement is unambiguous",
                not place.get("ambiguous"),
                f"gap {place['gap']:.2f}" + ("; ambiguous" if place.get("ambiguous") else ""),
                warn=True,
            )
        )
    return checks


def he_cores_section(cores: list[dict[str, Any]]) -> str:
    """Render each core's H&E registration, from the `he` block of its metrics."""
    have = [c for c in cores if c.get("he")]
    if not have:
        return ""
    rows = []
    for c in have:
        he = c["he"]
        reg = he.get("registration_qc") or {}
        status, error = he_status(he)
        median, n = he_landmarks(he)
        rows.append(
            [
                esc(core_label(c)),
                esc(he_stage(he)),
                esc(status.replace("_", " ") + (f": {error}" if error else "")),
                or_dash(median, unit=" µm") + (f" ({n})" if n is not None else ""),
                or_dash(reg.get("round_trip_p95_um"), unit=" µm"),
                or_dash(reg.get("folded_tissue_percent"), unit="%"),
            ]
        )
    return f"""
<section>
  <h2>H&amp;E registration per core</h2>
  <p class="note">The map each core's warped H&amp;E went through, finest first:
  micro (whole slides only), non-rigid, rigid, then placement only. Automatic landmarks (found of tried, in brackets) are
  indicators; only hand-drawn landmarks (<code>tools/he_landmark_error.py</code>) measure
  accuracy. Each core's registration images are in its own report.</p>
  {"".join(he_cores_checks(have))}
  {table(["Core", "Map used", "Registration", "Auto-landmark median", "Round trip p95", "Folded tissue"], rows)}
</section>
"""


def core(ctx: CoreContext) -> Tab | None:
    # Placement and GrandQC cover the whole H&E slide, so on a TMA the slide report draws them once.
    whole_slide = ctx.slide_report is None
    placement = ((ctx.he or {}).get("images") or {}).get("placement") if whole_slide else None
    body = placement_section(Path(placement), ctx.budget) if placement else ""
    body += he_section(ctx.he, ctx.budget, grandqc=whole_slide)
    return Tab("he", "H&E", body, he_checks(ctx.he) if ctx.he else []) if body else None


def slide(ctx: SlideContext) -> Tab | None:
    files = ctx.files
    body = ""
    if files and files.placement_jpg:
        body += placement_section(files.placement_jpg, ctx.budget)
    if files and files.grandqc:
        body += grandqc_section(files.grandqc, files.grandqc_overlay, ctx.budget)
    body += he_cores_section(ctx.cores)
    return Tab("he", "H&E", body, he_cores_checks(ctx.cores)) if body else None
