#!/usr/bin/env python3
"""Render a qc_metrics.py JSON (plus optional crop PNGs) as one self-contained HTML page.

One tab per pipeline step, inline SVG and JPEG images, no network resources. Colour never
identifies a channel; every chart has a table twin.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qc_html import background, dearray, features, overview, preprocessing, segmentation  # noqa: E402

# Aliased: build's `he` argument would shadow the module.
from qc_html import he as he_tab  # noqa: E402
from qc_html.fmt import esc, method_of  # noqa: E402
from qc_html.he import load_he  # noqa: E402
from qc_html.images import ImageBudget  # noqa: E402
from qc_html.page import CoreContext, guarded, render_page  # noqa: E402
from qc_html.preprocessing import load_registration  # noqa: E402
from qc_html.slide_files import pair_profiles  # noqa: E402


def build(
    metrics: dict[str, Any],
    images: dict[str, Any] | None = None,
    asset_dir: Path | None = None,
    registration: dict[str, Any] | None = None,
    he: dict[str, Any] | None = None,
    basic: tuple[tuple[Path, Path], ...] | list[tuple[Path, Path]] = (),
    slide_report: str | None = None,
    comparison: str | None = None,
    max_bytes: int = 20_000_000,
) -> str:
    budget = ImageBudget(max_bytes)
    ctx = CoreContext(
        metrics, images, asset_dir, registration, he, list(basic), slide_report, comparison, budget
    )
    # Overview last: it lists the other tabs' checks. One failing tab costs only that tab.
    tabs = [
        t
        for t in (
            guarded("preprocessing", lambda: preprocessing.core(ctx)),
            guarded("dearray", lambda: dearray.core(ctx)),
            guarded("background", lambda: background.core(ctx)),
            guarded("segmentation", lambda: segmentation.core(ctx)),
            guarded("he", lambda: he_tab.core(ctx)),
            guarded("features", lambda: features.core(ctx)),
        )
        if t
    ]
    checks = [row for t in tabs for row in t.checks]
    first = guarded("overview", lambda: overview.core(ctx, checks), also=checks)

    c, h, w = metrics["image"]["shape_cyx"]
    # The method tells apart the reports of two methods.
    heading = " &middot; ".join(esc(part) for part in (metrics["sample"], method_of(metrics)) if part)
    header = f"""<h1>QC report &middot; {heading}</h1>
    <div class="sub">Image element <strong>{esc(metrics["image_element"])}</strong>,
      {c} channels, {w:,} &times; {h:,} px<br>
      <code>{esc(metrics["store"])}</code></div>"""
    footer = f"""Rendered by <code>bin/qc_report.py</code> from
<code>{esc(metrics["sample"])}</code> metrics. Self-contained: no external scripts,
fonts or network access."""
    return render_page(f"QC report &middot; {heading}", header, [first, *tabs], footer, budget)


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
    ap.add_argument(
        "--basic",
        nargs="+",
        type=Path,
        help="BaSiC profiles per cycle, in order: dfp1 ffp1 dfp2 ffp2 ...",
    )
    ap.add_argument("--slide-report", help="href of this core's slide report (TMA cores only)")
    ap.add_argument("--comparison", help="href of the sample's segmentation comparison page")
    ap.add_argument("--max-bytes", type=int, default=20_000_000, help="page size limit; images shrink to fit")
    args = ap.parse_args()

    metrics = json.loads(args.metrics.read_text())
    images = json.loads(args.images.read_text()) if args.images else None
    asset_dir = args.images.parent if args.images else None
    registration = load_registration(args.registration) if args.registration else None
    he = load_he(args.he) if args.he else None
    basic = pair_profiles(args.basic) if args.basic else []
    page = build(
        metrics,
        images,
        asset_dir,
        registration,
        he,
        basic,
        args.slide_report,
        args.comparison,
        args.max_bytes,
    )
    args.out.write_text(page)

    print(f"[qc_report] {args.out} ({len(page.encode()) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
