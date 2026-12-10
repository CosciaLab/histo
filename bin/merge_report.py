#!/usr/bin/env python3
"""Render one slide-level HTML QC summary for a dearrayed TMA.

Reads every core's `{core}_{method}_qc.json` from qc_metrics.py, one method per call, and
writes a single HTML file that compares cores side by side, reusing qc_report.py's
rendering. Sets no thresholds.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qc_html.background import backsub_section  # noqa: E402
from qc_html.features import channel_comparison_section, cycle_section  # noqa: E402
from qc_html.fmt import compact, esc, method_of, thousands  # noqa: E402
from qc_html.he import he_cores_section  # noqa: E402
from qc_html.overview import integrity_section, read_cores, slide_totals  # noqa: E402
from qc_html.page import JS, css, tile  # noqa: E402
from qc_html.preprocessing import load_registration, registration_section  # noqa: E402
from qc_html.segmentation import cores_section  # noqa: E402


def build(slide: str, cores: list[dict[str, Any]], registration: dict[str, Any] | None = None) -> str:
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
    # The method tells apart the reports of two methods; metrics from before 2.0 have none.
    methods = sorted({m for m in map(method_of, cores) if m})
    heading = " &middot; ".join(esc(part) for part in [slide, *methods])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Slide QC &middot; {heading}</title>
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
    <h1>Slide QC &middot; {heading}</h1>
    <div class="sub">{totals["n_cores"]} cores, dearrayed and processed independently,
      merged into one store<br>
      <code>{esc(slide)}_merged.zarr</code></div>
  </div>
  <button id="theme" type="button">Toggle theme</button>
</header>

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
  {integrity_section(cores, totals)}
</section>

{cores_section(cores, totals)}

{channel_comparison_section(cores)}

{cycle_section(cores)}

{backsub_section(cores)}

{registration_section(registration)}{he_cores_section(cores)}

<footer>Rendered by <code>bin/merge_report.py</code> from {totals["n_cores"]} per-core
metrics files. Core-specific detail &mdash; segmentation crops, per-channel
histograms, patch layout &mdash; stays in each core's own report rather than being
repeated here. Self-contained: no external scripts, fonts or network access.</footer>
</div>
<script>{JS}</script>
</body>
</html>
"""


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
    args = ap.parse_args()

    cores = read_cores(args.metrics)
    registration = load_registration(args.registration) if args.registration else None
    args.out.write_text(build(args.slide, cores, registration))

    totals = slide_totals(cores)
    print(f"[merge_report] {args.slide}: {totals['n_cores']} cores, {totals['n_cells']:,} cells")
    print(f"  written    : {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
