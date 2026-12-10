#!/usr/bin/env python3
"""Render segmentation crops from a SpatialData store.

Reads the store and optional marker sheet; writes segmentation crops and qc_images.json.
Kept apart from qc_metrics.py because rasterising polygons takes minutes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Saturated red cannot occur in the greyscale crop, so the mask never looks like data.
CROP_MASK_RGBA = (208, 59, 59, 204)
MASK_RGB = (255, 255, 255)


def _qc_metrics():
    """Import the sibling qc_metrics module, adding bin/ to sys.path once."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import qc_metrics

    return qc_metrics


def select_nuclear_channels(
    channel_names: list[str],
    marker_rows: list[dict[str, Any]] | None,
    pattern: str | None = None,
) -> tuple[list[str], str]:
    """Return the store's nuclear channels and a description of how they were found.

    The sheet's nuclear rows are intersected with `channel_names` (in store order),
    since removed or subtracted channels are absent from the table. Returns an empty
    list rather than raising so the caller can name the route in its error.
    """
    qc_metrics = _qc_metrics()

    if marker_rows is None:
        chosen = pattern or qc_metrics.DEFAULT_NUCLEAR_PATTERN
        needle = chosen.lower()
        return (
            [c for c in channel_names if needle in c.lower()],
            f"name pattern {chosen!r} (no marker sheet given)",
        )

    nuclear_rows, how = qc_metrics.resolve_nuclear_rows(marker_rows, pattern)
    wanted = {r["marker_name"] for r in nuclear_rows}
    return [c for c in channel_names if c in wanted], how


def boundaries_name(regions: Any, table: str, shapes: Any) -> str:
    """The shapes element the table annotates (its region), which must exist in the store."""
    names = sorted({str(r) for r in regions})
    if len(names) != 1:
        raise ValueError(f"expected table '{table}' to annotate one shapes element, found {names}")
    if names[0] not in set(shapes):
        raise ValueError(
            f"table '{table}' annotates '{names[0]}', which is not in the store's shapes: {sorted(shapes)}"
        )
    return names[0]


def read_boundaries(sdata_path: Path, name: str) -> Any:
    """Read the segmentation polygons as a GeoDataFrame indexed like the table's rows."""
    import geopandas as gpd

    path = sdata_path / "shapes" / name / "shapes.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist, so there are no boundaries to draw")
    return gpd.read_parquet(path)


def window_counts(centroids: Any, shape_yx: tuple[int, int], window: int) -> Any:
    """Count cells per non-overlapping window; returns a (ny, nx) array.

    `centroids` is (n, 2) in x, y order; `shape_yx` is (height, width) in pixels.
    """
    import numpy as np

    height, width = shape_yx
    nx = max(1, int(np.ceil(width / window)))
    ny = max(1, int(np.ceil(height / window)))
    ix = np.clip((centroids[:, 0] // window).astype(int), 0, nx - 1)
    iy = np.clip((centroids[:, 1] // window).astype(int), 0, ny - 1)
    counts = np.zeros((ny, nx), dtype=np.int64)
    np.add.at(counts, (iy, ix), 1)
    return counts


def pick_windows(counts: Any, n: int = 6) -> list[dict[str, Any]]:
    """Pick n non-empty windows evenly across the density ranking, labelled dense/medium/sparse.

    Not random: segmentation fails differently in packed and sparse tissue, and a
    random draw from a mostly empty slide is mostly background.
    """
    import numpy as np

    ys, xs = np.nonzero(counts)
    if len(ys) == 0:
        return []
    values = counts[ys, xs]
    order = np.argsort(values)[::-1]
    n = min(n, len(order))
    picks = np.linspace(0, len(order) - 1, n).round().astype(int)

    out = []
    for rank_position in picks:
        i = order[rank_position]
        fraction = rank_position / max(1, len(order) - 1)
        if fraction <= 0.25:
            band = "dense"
        elif fraction <= 0.75:
            band = "medium"
        else:
            band = "sparse"
        out.append(
            {
                "grid_x": int(xs[i]),
                "grid_y": int(ys[i]),
                "n_cells": int(counts[ys[i], xs[i]]),
                "density_band": band,
                "density_rank": int(rank_position) + 1,
                "n_nonempty_windows": int(len(order)),
            }
        )
    return out


def stretch(plane: Any, lo: float, hi: float) -> Any:
    """Linearly map intensities between lo and hi onto uint8 0..255."""
    import numpy as np

    if hi <= lo:
        hi = lo + 1.0
    scaled = (np.asarray(plane, dtype=np.float32) - lo) / (hi - lo)
    return (np.clip(scaled, 0.0, 1.0) * 255.0).astype(np.uint8)


def composite(planes: list[tuple[Any, tuple[float, float, float]]]) -> Any:
    """Additively combine 8-bit planes, each through its own RGB weight."""
    import numpy as np

    height, width = planes[0][0].shape
    rgb = np.zeros((height, width, 3), dtype=np.float32)
    for plane, weight in planes:
        for i, w in enumerate(weight):
            if w:
                rgb[:, :, i] += np.asarray(plane, dtype=np.float32) * w
    return np.clip(rgb, 0, 255).astype(np.uint8)


def draw_outlines(
    image: Any,
    geometries: Any,
    x0: int,
    y0: int,
    colour: tuple[int, ...] = MASK_RGB,
    width: int = 1,
) -> int:
    """Draw polygon outlines over a PIL image offset by (x0, y0); returns the number drawn.

    Polygons are shifted, not clipped; PIL discards what falls outside the frame.
    """
    from PIL import ImageDraw

    draw = ImageDraw.Draw(image, "RGBA" if len(colour) == 4 else None)
    drawn = 0
    for geom in geometries:
        if geom is None or geom.is_empty:
            continue
        parts = geom.geoms if geom.geom_type.startswith("Multi") else [geom]
        for part in parts:
            if not hasattr(part, "exterior") or part.exterior is None:
                continue
            points = [(x - x0, y - y0) for x, y in part.exterior.coords]
            if len(points) < 2:
                continue
            draw.line(points + [points[0]], fill=colour, width=width)
            drawn += 1
    return drawn


def render_crops(
    sdata_path: Path,
    element: str,
    channel_index: int,
    channel_name: str,
    centroids: Any,
    boundaries: Any,
    out_dir: Path,
    window: int = 1000,
    n_windows: int = 6,
) -> list[dict[str, Any]]:
    """Segmentation crops across the density range, one PNG each."""
    import numpy as np
    import zarr
    from PIL import Image

    image = zarr.open_array(str(sdata_path / "images" / element / "s0"), mode="r")
    _, height, width = image.shape
    counts = window_counts(centroids, (height, width), window)
    picks = pick_windows(counts, n_windows)
    if not picks:
        return []

    # One pair of display bounds for the whole set so the crops are comparable.
    planes = []
    for pick in picks:
        x0, y0 = pick["grid_x"] * window, pick["grid_y"] * window
        x1, y1 = min(x0 + window, width), min(y0 + window, height)
        planes.append((pick, x0, y0, np.asarray(image[channel_index, y0:y1, x0:x1])))
    pooled = np.concatenate([p[3].ravel() for p in planes])
    lo, hi = (float(np.percentile(pooled, 1.0)), float(np.percentile(pooled, 99.5)))

    sindex = boundaries.sindex
    out = []
    for pick, x0, y0, plane in planes:
        rgb = composite([(stretch(plane, lo, hi), (1.0, 1.0, 1.0))])
        img = Image.fromarray(rgb, mode="RGB")
        hits = sindex.query(_box(x0, y0, x0 + plane.shape[1], y0 + plane.shape[0]))
        img = img.convert("RGBA")
        n_drawn = draw_outlines(img, boundaries.geometry.iloc[hits], x0, y0, CROP_MASK_RGBA)
        img = img.convert("RGB")
        name = f"crop_{pick['density_band']}_{pick['grid_x']}_{pick['grid_y']}.png"
        img.save(out_dir / name, optimize=True)
        out.append(
            {
                **pick,
                "file": name,
                "x0": int(x0),
                "y0": int(y0),
                "width": int(plane.shape[1]),
                "height": int(plane.shape[0]),
                "channel": channel_name,
                "display_min": lo,
                "display_max": hi,
                "n_outlines": int(n_drawn),
            }
        )
    return out


def _box(x0: float, y0: float, x1: float, y1: float) -> Any:
    from shapely.geometry import box

    return box(x0, y0, x1, y1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sdata", required=True, type=Path, help="SpatialData .zarr store")
    ap.add_argument("--out-dir", required=True, type=Path, help="directory for the PNGs and index")
    ap.add_argument(
        "--markers",
        type=Path,
        help="marker sheet CSV. Supplies channel_role, which identifies the nuclear stain.",
    )
    ap.add_argument(
        "--nuclear-pattern",
        default=None,
        help="override: name the nuclear stain by substring instead of reading "
        "channel_role == 'dna' from the marker sheet. Needed only for a sheet with no "
        "channel_role column, or to override a wrong one.",
    )
    ap.add_argument("--table", required=True, help="name of the table under tables/, e.g. cellpose_table")
    ap.add_argument("--window", type=int, default=1000, help="crop size in pixels (default: 1000)")
    ap.add_argument("--n-windows", type=int, default=6, help="how many crops (default: 6)")
    args = ap.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import numpy as np
    from qc_metrics import (
        compartments_by_channel,
        mean_columns,
        open_table,
        read_column,
        read_marker_cycles,
        segmentation_image_element,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    element = segmentation_image_element(args.sdata)
    table = open_table(args.sdata, args.table)
    channel_names, _ = mean_columns(table)
    centroids = np.asarray(table["obsm"]["spatial"][:])
    shapes_dir = args.sdata / "shapes"
    shapes = [p.name for p in shapes_dir.glob("*")] if shapes_dir.is_dir() else []
    region = boundaries_name(read_column(table["obs"]["region"]), args.table, shapes)
    boundaries = read_boundaries(args.sdata, region)

    marker_rows = read_marker_cycles(args.markers) if args.markers else None
    nuclear, nuclear_how = select_nuclear_channels(channel_names, marker_rows, args.nuclear_pattern)
    if not nuclear:
        raise ValueError(
            f"no nuclear channel identified by {nuclear_how}. "
            f"Channels present: {channel_names}. "
            "Set channel_role = 'dna' on the nuclear rows of the marker sheet, or pass "
            "--nuclear-pattern to name the stain by substring."
        )
    nuclear_channel = nuclear[0]
    compartments = compartments_by_channel(marker_rows) if marker_rows else {}
    print(f"[qc_images] nuclear stain: {nuclear_channel} (by {nuclear_how})")

    index: dict[str, Any] = {
        "sample": args.sdata.stem,
        "image_element": element,
        "nuclear_channel": nuclear_channel,
        "nuclear_selected_by": nuclear_how,
        "channel_compartments": compartments,
        "crop_mask_colour": "cyan",
    }

    print(f"[qc_images] {args.sdata} :: {element}")
    index["crops"] = render_crops(
        args.sdata,
        element,
        channel_names.index(nuclear_channel),
        nuclear_channel,
        centroids,
        boundaries,
        args.out_dir,
        window=args.window,
        n_windows=args.n_windows,
    )
    print(f"  crops      : {len(index['crops'])} of {args.window}x{args.window} px")

    out_json = args.out_dir / "qc_images.json"
    out_json.write_text(json.dumps(index, indent=2) + "\n")
    print(f"  written    : {out_json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
