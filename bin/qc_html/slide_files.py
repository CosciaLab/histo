"""Report inputs given as file lists on the command line, or as the slide's directory."""

from __future__ import annotations

import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def pair_profiles(paths: list[Path]) -> list[tuple[Path, Path]]:
    """`dfp1 ffp1 dfp2 ffp2 ...` -> [(dfp1, ffp1), (dfp2, ffp2), ...], in cycle order."""
    if len(paths) % 2:
        raise ValueError(f"--basic takes dark and flat profiles in pairs; got {len(paths)} path(s)")
    return list(zip(paths[::2], paths[1::2], strict=True))


@dataclass
class SlideFiles:
    """The slide's dearray and H&E files from --slide-dir; each is None when absent."""

    sweep: list[dict[str, str]] | None = None  # rows of *_sweep.tsv
    sweep_png: Path | None = None  # *_sweep_overlays.png
    selection: dict[str, Any] | None = None  # *_selection.json
    regions_png: Path | None = None  # *_core_regions.png
    regions: dict[str, Any] | None = None  # *_core_regions.json
    placement_jpg: Path | None = None  # placement.jpg
    grandqc_overlay: Path | None = None  # he_qc/overlay.jpg
    grandqc: dict[str, Any] | None = None  # he_qc/he_qc.json


def _find(d: Path, pattern: str) -> Path | None:
    # Empty files are stub outputs: treat them as absent.
    hits = sorted(p for p in d.glob(pattern) if p.is_file() and p.stat().st_size)
    return hits[0] if hits else None


def _json(p: Path | None) -> dict[str, Any] | None:
    if p is None:
        return None
    try:
        return json.loads(p.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
        # One bad slide file costs its section, not the whole report.
        print(f"[qc_html] skipped unreadable JSON: {p} ({e})", file=sys.stderr)
        return None


def load_slide_files(d: Path | None) -> SlideFiles | None:
    """Glob the slide directory for each known file; missing or empty files are None."""
    if d is None:
        return None
    sweep = _find(d, "*_sweep.tsv")
    rows = None
    if sweep:
        with sweep.open(newline="") as f:
            rows = list(csv.DictReader(f, delimiter="\t")) or None
    return SlideFiles(
        sweep=rows,
        sweep_png=_find(d, "*_sweep_overlays.png"),
        selection=_json(_find(d, "*_selection.json")),
        regions_png=_find(d, "*_core_regions.png"),
        regions=_json(_find(d, "*_core_regions.json")),
        placement_jpg=_find(d, "placement.jpg"),
        grandqc_overlay=_find(d, "he_qc/overlay.jpg"),
        grandqc=_json(_find(d, "he_qc/he_qc.json")),
    )
