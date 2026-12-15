#!/usr/bin/env python3
"""Render one slide-level HTML QC summary for a dearrayed TMA.

Reads every core's `{core}_{method}_qc.json` from qc_metrics.py, one method per call, and
writes a single HTML file that compares cores side by side, with the same tabs and rendering
(qc_html) as each core's report. Sets no thresholds.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qc_html import background, dearray, features, he, overview, preprocessing, segmentation  # noqa: E402
from qc_html.fmt import esc, method_of  # noqa: E402
from qc_html.images import ImageBudget  # noqa: E402
from qc_html.overview import read_cores, slide_totals  # noqa: E402
from qc_html.page import SlideContext, guarded, render_page  # noqa: E402
from qc_html.preprocessing import load_registration  # noqa: E402
from qc_html.slide_files import SlideFiles, load_slide_files, pair_profiles  # noqa: E402


def build(
    slide: str,
    cores: list[dict[str, Any]],
    registration: dict[str, Any] | None = None,
    basic: tuple[tuple[Path, Path], ...] | list[tuple[Path, Path]] = (),
    files: SlideFiles | None = None,
    max_bytes: int = 20_000_000,
) -> str:
    budget = ImageBudget(max_bytes)
    ctx = SlideContext(slide, cores, registration, list(basic), files, budget)
    # Overview last: it lists the other tabs' checks. One failing tab costs only that tab.
    tabs = [
        t
        for t in (
            guarded("preprocessing", lambda: preprocessing.slide(ctx)),
            guarded("dearray", lambda: dearray.slide(ctx)),
            guarded("background", lambda: background.slide(ctx)),
            guarded("segmentation", lambda: segmentation.slide(ctx)),
            guarded("he", lambda: he.slide(ctx)),
            guarded("features", lambda: features.slide(ctx)),
        )
        if t
    ]
    checks = [row for t in tabs for row in t.checks]
    first = guarded("overview", lambda: overview.slide(ctx, checks), also=checks)

    # The method tells apart the reports of two methods; metrics from before 2.0 have none.
    methods = sorted({m for m in map(method_of, cores) if m})
    heading = " &middot; ".join(esc(part) for part in [slide, *methods])
    header = f"""<h1>Slide QC &middot; {heading}</h1>
    <div class="sub">{len(cores)} cores, dearrayed and processed independently,
      merged into one store<br>
      <code>{esc(slide)}_merged.zarr</code></div>"""
    footer = f"""Rendered by <code>bin/merge_report.py</code> from {len(cores)} per-core
metrics files. Core-specific detail &mdash; segmentation crops, per-channel
histograms, patch layout &mdash; stays in each core's own report rather than being
repeated here. Self-contained: no external scripts, fonts or network access."""
    return render_page(f"Slide QC &middot; {heading}", header, [first, *tabs], footer, budget)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--metrics",
        required=True,
        nargs="+",
        type=Path,
        help="every core's qc metrics JSON, as written by qc_metrics.py",
    )
    ap.add_argument("--out", required=True, type=Path, help="HTML file to write")
    ap.add_argument("--slide", required=True, help="slide name, used in the title")
    ap.add_argument(
        "--registration",
        type=Path,
        help="Ashlar --qc-output directory for the slide (Ashlar runs before dearraying).",
    )
    ap.add_argument(
        "--basic",
        nargs="+",
        type=Path,
        help="the slide's BaSiC profiles per cycle, in order: dfp1 ffp1 dfp2 ffp2 ...",
    )
    ap.add_argument("--slide-dir", type=Path, help="the slide's dearray and H&E files")
    ap.add_argument("--max-bytes", type=int, default=20_000_000, help="page size limit; images shrink to fit")
    args = ap.parse_args()

    cores = read_cores(args.metrics)
    registration = load_registration(args.registration) if args.registration else None
    basic = pair_profiles(args.basic) if args.basic else []
    files = load_slide_files(args.slide_dir)
    args.out.write_text(build(args.slide, cores, registration, basic, files, args.max_bytes))

    totals = slide_totals(cores)
    print(f"[merge_report] {args.slide}: {totals['n_cores']} cores, {totals['n_cells']:,} cells")
    print(f"  written    : {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
