#!/usr/bin/env python3
"""Render the QC pictures from a SpatialData store.

Reads the store and optional marker sheets, pre-subtraction image and projection summary;
writes JPEGs (overview, segmentation crops, before/after background subtraction, projection
crops) and their index qc_images.json. Kept apart from qc_metrics.py because rasterising
polygons takes minutes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Saturated red cannot occur in the greyscale crop, so the mask never looks like data.
CROP_MASK_RGBA = (208, 59, 59, 204)
# Yellow, so the segmented region stands apart from the red cell outlines.
TARGET_MASK_RGB = (255, 214, 0)
REGION_KEY = "region_of_interest"  # tissue ROI from sopa, or the core's region on a TMA
JPEG_QUALITY = 85
OVERVIEW_MIN_SIDE = 1024
THUMB_SIDE = 512
ZOOM_SIDE = 400
DISPLAY_PERCENTILES = (1.0, 99.5)


def _sibling(name: str) -> Any:
    """Import a sibling script from bin/ as a module, adding bin/ to sys.path once."""
    import importlib

    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    return importlib.import_module(name)


def _qc_metrics():
    return _sibling("qc_metrics")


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
    colour: tuple[int, ...] = CROP_MASK_RGBA,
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


def save_jpeg(image: Any, path: Path) -> None:
    """Write a PIL image or uint8 array as a JPEG; JPEG holds no alpha, so RGBA is flattened."""
    from PIL import Image

    im = image if isinstance(image, Image.Image) else Image.fromarray(image)
    im = im if im.mode in ("RGB", "L") else im.convert("RGB")
    im.save(path, "JPEG", quality=JPEG_QUALITY)


def display_bounds(pixels: Any) -> tuple[float, float]:
    """The display range used for every greyscale picture: p1 to p99.5."""
    import numpy as np

    lo, hi = np.percentile(pixels, DISPLAY_PERCENTILES)
    return float(lo), float(hi)


def outlined(rgb: Any, boundaries: Any, x0: int, y0: int) -> tuple[Any, int]:
    """An RGB window at (x0, y0) as a PIL image with the cell outlines over it; and how many were drawn."""
    from PIL import Image

    height, width = rgb.shape[:2]
    img = Image.fromarray(rgb).convert("RGBA")
    hits = boundaries.sindex.query(_box(x0, y0, x0 + width, y0 + height))
    n_drawn = draw_outlines(img, boundaries.geometry.iloc[hits], x0, y0, CROP_MASK_RGBA)
    return img.convert("RGB"), n_drawn


def store_levels(sdata_path: Path, element: str) -> list[Any]:
    """The image element's pyramid as zarr arrays, finest first."""
    import zarr

    base = sdata_path / "images" / element
    levels = []
    while (base / f"s{len(levels)}").is_dir():
        levels.append(zarr.open_array(str(base / f"s{len(levels)}"), mode="r"))
    if not levels:
        raise FileNotFoundError(f"{base} has no s0 level, so '{element}' is not an image element")
    return levels


def region_polygons(sdata_path: Path, element: str) -> list[Any] | None:
    """`region_of_interest` in the image's full-resolution pixels; None when the store has none."""
    if not (sdata_path / "shapes" / REGION_KEY).is_dir():
        return None
    import spatialdata as sd

    # Read through spatialdata: sopa's tissue ROI is in coarse-level pixels with a scale to global.
    sdata = sd.read_zarr(sdata_path, selection=("images", "shapes"))
    return _sibling("virtues_stats").to_image_pixels(sdata.shapes[REGION_KEY], sdata.images[element])


def render_overview(sdata_path: Path, element: str, channel_index: int, out_dir: Path) -> dict[str, Any]:
    """The nuclear stain over the whole image, with `region_of_interest` outlined in yellow.

    `scale` is the downscale factor from full resolution; `region_area_px` is in full-resolution pixels.
    """
    import numpy as np
    from PIL import Image
    from shapely import affinity

    levels = store_levels(sdata_path, element)
    shapes = [tuple(a.shape[1:]) for a in levels]
    k = _sibling("project_channels").coarse_level(shapes, OVERVIEW_MIN_SIDE)
    plane = np.asarray(levels[k][channel_index])
    img = Image.fromarray(stretch(plane, *display_bounds(plane))).convert("RGB")
    fy, fx = shapes[0][0] / shapes[k][0], shapes[0][1] / shapes[k][1]

    region = region_polygons(sdata_path, element)
    if region is not None:
        small = [affinity.scale(g, 1 / fx, 1 / fy, origin=(0, 0)) for g in region]
        draw_outlines(img, small, 0, 0, TARGET_MASK_RGB, width=2)
    save_jpeg(img, out_dir / "overview.jpg")
    return {
        "file": "overview.jpg",
        "scale": round(fx),
        "region_area_px": None if region is None else float(sum(g.area for g in region)),
        "region_shapes": None if region is None else REGION_KEY,
    }


def zoom_origin(window: dict[str, Any], size: int) -> tuple[int, int]:
    """(x0, y0) of the central size x size square of a crop window."""
    return (
        int(window["x0"]) + (int(window["width"]) - size) // 2,
        int(window["y0"]) + (int(window["height"]) - size) // 2,
    )


def thumbnail(plane: Any, lo: float, hi: float, path: Path) -> None:
    """Write a greyscale plane, stretched to lo..hi, at most THUMB_SIDE on its long side."""
    from PIL import Image

    img = Image.fromarray(stretch(plane, lo, hi))
    img.thumbnail((THUMB_SIDE, THUMB_SIDE))
    save_jpeg(img, path)


def render_backsub(
    before_tif: Path,
    sdata_path: Path,
    element: str,
    pairs: list[tuple[str, int, int]],
    windows: list[dict[str, Any]],
    out_dir: Path,
) -> dict[str, Any]:
    """Before and after background subtraction for `pairs` of (name, before channel, store channel).

    Per channel: whole-image thumbnails and full-resolution zooms in the first and middle crop
    windows. Before and after share display bounds, so what subtraction removed shows as darker.
    """
    import numpy as np
    import tifffile
    import zarr

    coarse_level = _sibling("project_channels").coarse_level
    after = store_levels(sdata_path, element)
    after_k = coarse_level([tuple(a.shape[1:]) for a in after], THUMB_SIDE)
    with tifffile.TiffFile(before_tif) as tf:
        series = tf.series[0]
        before = [zarr.open(series.aszarr(level=k), mode="r") for k in range(len(series.levels))]
        before_k = coarse_level([tuple(a.shape[1:]) for a in before], THUMB_SIDE)

        picks = [windows[i] for i in sorted({0, len(windows) // 2})] if windows else []
        if tuple(before[0].shape[1:]) != tuple(after[0].shape[1:]):
            print(
                f"[qc_images] the pre-subtraction image is {list(before[0].shape[1:])} (y, x) and the store "
                f"image {list(after[0].shape[1:])}; no zooms, as the windows do not fit both"
            )
            picks = []
        zooms_at = []
        for w in picks:
            size = min(ZOOM_SIDE, int(w["width"]), int(w["height"]))
            zooms_at.append((*zoom_origin(w, size), size))

        channels = []
        for i, (name, bc, ac) in enumerate(pairs):
            before_zooms = [np.asarray(before[0][bc, y : y + n, x : x + n]) for x, y, n in zooms_at]
            before_thumb = np.asarray(before[before_k][bc])
            pooled = np.concatenate([z.ravel() for z in before_zooms]) if before_zooms else before_thumb
            lo, hi = display_bounds(pooled)

            thumbnail(before_thumb, lo, hi, out_dir / f"bs_{i}_before.jpg")
            thumbnail(np.asarray(after[after_k][ac]), lo, hi, out_dir / f"bs_{i}_after.jpg")
            zooms = []
            for j, ((x, y, n), b) in enumerate(zip(zooms_at, before_zooms, strict=True)):
                files = {"before": f"bs_{i}_zoom{j}_before.jpg", "after": f"bs_{i}_zoom{j}_after.jpg"}
                save_jpeg(stretch(b, lo, hi), out_dir / files["before"])
                save_jpeg(
                    stretch(np.asarray(after[0][ac, y : y + n, x : x + n]), lo, hi), out_dir / files["after"]
                )
                zooms.append({**files, "x0": x, "y0": y, "size": n})
            channels.append(
                {
                    "name": name,
                    "before": f"bs_{i}_before.jpg",
                    "after": f"bs_{i}_after.jpg",
                    "display_min": lo,
                    "display_max": hi,
                    "zooms": zooms,
                }
            )
    return {"channels": channels}


def project_window(
    image: Any, summary: dict[str, Any], channel_names: list[str], x0: int, y0: int, width: int, height: int
) -> tuple[Any, Any]:
    """project_channels' nuclear and cell planes inside one window of `image` (c, y, x), as 0..1 floats.

    Reads the window grown by the filter's reach, so smoothing matches the whole-image result.
    """
    import math

    import numpy as np
    from scipy.ndimage import gaussian_filter

    pc = _sibling("project_channels")
    sigma = float(summary["sigma"])
    reach = math.ceil(4 * sigma) if sigma > 0 else 0
    _, im_h, im_w = image.shape
    gx0, gy0 = max(0, x0 - reach), max(0, y0 - reach)
    gx1, gy1 = min(im_w, x0 + width + reach), min(im_h, y0 + height + reach)

    planes = []
    for ch in pc.OUTPUT_CHANNELS:
        stack = []
        for c in summary["channels"][ch]:
            if c["marker"] not in channel_names:
                raise ValueError(
                    f"the projection summary uses '{c['marker']}', which the image does not have: {channel_names}"
                )
            x = pc.rescale(
                np.asarray(image[channel_names.index(c["marker"]), gy0:gy1, gx0:gx1]), c["lo"], c["hi"]
            )
            if sigma > 0:
                x = gaussian_filter(x, sigma=sigma)
            stack.append(x[y0 - gy0 : y0 - gy0 + height, x0 - gx0 : x0 - gx0 + width])
        planes.append(pc.combine(np.stack(stack), summary["method"]))
    return planes[0], planes[1]


def render_projection(
    sdata_path: Path,
    element: str,
    summary: dict[str, Any],
    channel_names: list[str],
    windows: list[dict[str, Any]],
    boundaries: Any,
    out_dir: Path,
    preview_png: Path | None = None,
) -> dict[str, Any]:
    """The projection rebuilt inside each crop window, with cell outlines; the projected image itself is gone."""
    import zarr
    from PIL import Image

    pc = _sibling("project_channels")
    image = zarr.open_array(str(sdata_path / "images" / element / "s0"), mode="r")
    crops = []
    for w in windows:
        x0, y0, width, height = (int(w[k]) for k in ("x0", "y0", "width", "height"))
        nuclear, cell = project_window(image, summary, channel_names, x0, y0, width, height)
        img, _ = outlined(pc.preview_rgb(nuclear, cell), boundaries, x0, y0)
        name = f"proj_{w['density_band']}_{w['grid_x']}_{w['grid_y']}.jpg"
        save_jpeg(img, out_dir / name)
        crops.append({"file": name, "x0": x0, "y0": y0, "width": width, "height": height})

    out: dict[str, Any] = {"preview": None, "summary": summary, "crops": crops}
    if preview_png is not None:
        with Image.open(preview_png) as im:
            save_jpeg(im, out_dir / "projection_preview.jpg")
        out["preview"] = "projection_preview.jpg"
    return out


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
    """Segmentation crops across the density range, one JPEG each."""
    import numpy as np
    import zarr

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

    out = []
    for pick, x0, y0, plane in planes:
        rgb = composite([(stretch(plane, lo, hi), (1.0, 1.0, 1.0))])
        img, n_drawn = outlined(rgb, boundaries, x0, y0)
        name = f"crop_{pick['density_band']}_{pick['grid_x']}_{pick['grid_y']}.jpg"
        save_jpeg(img, out_dir / name)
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
    ap.add_argument(
        "--before-image",
        type=Path,
        help="the pre-background-subtraction OME-TIFF; adds before/after images of each subtracted "
        "channel. Needs --original-markers to name its channels.",
    )
    ap.add_argument(
        "--original-markers",
        type=Path,
        help="the marker sheet before background subtraction removed channels: row i names "
        "--before-image channel i, and its `background` column picks the subtracted channels",
    )
    ap.add_argument(
        "--projection-json",
        type=Path,
        help="{sample}_projection.json from project_channels.py; rebuilds the projection in the crop windows",
    )
    ap.add_argument(
        "--projection-png", type=Path, help="{sample}_projection.png, the whole-image projection preview"
    )
    args = ap.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import numpy as np
    from qc_metrics import (
        backsub_pairs,
        compartments_by_channel,
        image_channel_labels,
        mean_columns,
        open_table,
        read_column,
        read_marker_cycles,
        section_error,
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
        "crop_mask_colour": "red",
    }

    # Pixel indices come from the image's own labels, which can differ from the table's columns.
    image_labels = image_channel_labels(args.sdata, element)
    if nuclear_channel not in image_labels:
        raise ValueError(
            f"the nuclear stain '{nuclear_channel}' is a table column but not an image channel: {image_labels}"
        )
    nuclear_index = image_labels.index(nuclear_channel)

    print(f"[qc_images] {args.sdata} :: {element}")
    index["crops"] = render_crops(
        args.sdata,
        element,
        nuclear_index,
        nuclear_channel,
        centroids,
        boundaries,
        args.out_dir,
        window=args.window,
        n_windows=args.n_windows,
    )
    print(f"  crops      : {len(index['crops'])} of {args.window}x{args.window} px")

    # The overview, backsub and projection are optional: a failure is recorded, never fatal.
    try:
        index["overview"] = render_overview(args.sdata, element, nuclear_index, args.out_dir)
        print(f"  overview   : 1:{index['overview']['scale']}, region {index['overview']['region_shapes']}")
    except Exception as e:
        index["overview"] = section_error("qc_images", "overview", e)

    if args.before_image and not args.original_markers:
        print("  backsub    : skipped, --before-image needs --original-markers to name its channels")
    elif args.before_image:
        try:
            import tifffile

            original = read_marker_cycles(args.original_markers)
            with tifffile.TiffFile(args.before_image) as tf:
                n_before = tf.series[0].shape[0]
            if n_before != len(original):
                print(
                    f"  backsub    : skipped, the original marker sheet has {len(original)} rows and the "
                    f"pre-subtraction image {n_before} channels"
                )
            elif pairs := backsub_pairs(original, image_labels):
                index["backsub"] = render_backsub(
                    args.before_image, args.sdata, element, pairs, index["crops"], args.out_dir
                )
                print(f"  backsub    : {len(pairs)} subtracted channels")
            else:
                print("  backsub    : no subtracted channel left in the image")
        except Exception as e:
            index["backsub"] = section_error("qc_images", "backsub", e)

    if args.projection_json:
        try:
            index["projection"] = render_projection(
                args.sdata,
                element,
                json.loads(args.projection_json.read_text()),
                image_labels,
                index["crops"],
                boundaries,
                args.out_dir,
                preview_png=args.projection_png,
            )
            print(f"  projection : {len(index['projection']['crops'])} crops")
        except Exception as e:
            index["projection"] = section_error("qc_images", "projection", e)

    out_json = args.out_dir / "qc_images.json"
    out_json.write_text(json.dumps(index, indent=2) + "\n")
    print(f"  written    : {out_json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
