#!/usr/bin/env python3
"""Cut the H&E window of one mIF core (TMA) or of the whole slide, with a margin.

The core's box on the slide comes from Coreograph's centroid and the core image's shape. The box
is mapped onto the H&E through the coarse placement (placement.json), widened by the margin and
cut from the H&E at full resolution in whole pixels: no resampling.

Coreograph (UNetCoreograph 2.4.6) cuts a core as a box of a fixed diameter D centred on the
centroid, x0 = round(cx - D/2), then clips the box to the slide. The clipped core image's shape
and the centroid give the box back: centre a box of that shape on the centroid, then shift it into
the slide. Centroids are (y, x) in full-resolution slide pixels, one row per core, core n on row n.

Positions follow he_frames.py: µm = full-resolution pixel index × pixel size, (x, y), y down.
"""

import argparse
import json
import re
from pathlib import Path

import numpy as np
import tifffile
from he_frames import affine_apply

PYRAMID_MAX_PX = 512  # halve until the smallest level fits this


def read_centroid(path, core_number: int) -> tuple[float, float]:
    """(x, y) of core core_number (1-based) from Coreograph's centroids file, slide pixels."""
    rows = np.loadtxt(path, ndmin=2)
    if not 1 <= core_number <= len(rows):
        raise SystemExit(f"{Path(path).name}: no row for core {core_number}; it has {len(rows)} rows")
    y, x = rows[core_number - 1]
    return float(x), float(y)


def core_box(centroid_xy, core_wh, slide_wh) -> list[int]:
    """[x, y, w, h] of the core on the slide, in slide pixels. No centroid: the whole slide."""
    if centroid_xy is None:
        return [0, 0, int(core_wh[0]), int(core_wh[1])]
    start = []
    for c, size, slide in zip(centroid_xy, core_wh, slide_wh, strict=True):
        if size > slide:
            raise SystemExit(f"core is {size} px wide on an axis where the slide has {slide} px")
        # Python's round() rounds half to even, as Coreograph's does.
        start.append(min(max(round(c - size / 2), 0), slide - size))
    return [int(start[0]), int(start[1]), int(core_wh[0]), int(core_wh[1])]


def crop_window(box, placement, mif_um, he_um, margin_um, he_wh) -> tuple[list[int], list[int]]:
    """H&E pixel window (origin [x, y], size [w, h]) holding the mapped box plus the margin.

    The window is the smallest set of whole H&E pixels (pixel i spans i ± 0.5) that covers the
    mapped box edges plus margin_um, clipped to the H&E. Mapped wholly outside the H&E: size
    [0, 0], with the origin at the nearest H&E pixel.
    """
    x, y, w, h = box
    edges = np.array([[x, y], [x + w, y], [x, y + h], [x + w, y + h]], float) - 0.5
    mapped = affine_apply(placement, edges * mif_um) / he_um
    margin = margin_um / he_um
    # Rounding to 6 decimals keeps float noise from adding a pixel at exact edges.
    first = np.floor(np.round(mapped.min(0) - margin + 0.5, 6)).astype(int)
    last = np.ceil(np.round(mapped.max(0) + margin - 0.5, 6)).astype(int)
    limit = np.array(he_wh) - 1
    lo, hi = np.clip(first, 0, limit), np.clip(last, 0, limit)
    if (last < 0).any() or (first > limit).any():
        return lo.tolist(), [0, 0]
    return lo.tolist(), (hi - lo + 1).tolist()


def core_to_crop(box, placement, mif_um, he_um, origin) -> np.ndarray:
    """3 × 3 map from mIF core µm to H&E crop µm: shift to the slide, place, shift to the crop."""
    to_slide, to_crop = np.eye(3), np.eye(3)
    to_slide[:2, 2] = np.array(box[:2], float) * mif_um
    to_crop[:2, 2] = -np.array(origin, float) * he_um
    return to_crop @ np.asarray(placement, float) @ to_slide


def read_window(path, frame: dict, origin, size) -> np.ndarray:
    """The H&E window at level 0 of series frame["series_index"], as YXS uint8.

    Only the tiles or strips that touch the window are read: a whole H&E can be tens of GB.
    """
    path = Path(path)
    (x0, y0), (w, h) = origin, size
    with tifffile.TiffFile(path) as tif:
        index = frame["series_index"]
        if not 0 <= index < len(tif.series):
            raise SystemExit(f"{path.name}: no series {index}; it has {len(tif.series)}")
        level = tif.series[index].levels[0]
        if level.axes not in ("YXS", "SYX") or len(level.pages) != 1:
            raise SystemExit(f"{path.name}: expected one RGB page, YXS or SYX; got axes {level.axes}")
        page = level.pages[0]
        if (page.imagewidth, page.imagelength) != (frame["width_px"], frame["height_px"]):
            raise SystemExit(
                f"{path.name}: level 0 is {page.imagewidth} x {page.imagelength} px, he_frame.json says "
                f"{frame['width_px']} x {frame['height_px']}"
            )
        if page.dtype != np.uint8:
            raise SystemExit(f"{path.name}: expected uint8 RGB, got {page.dtype}")
        # Normalised shape (separate sample, depth, length, width, contiguous sample), as tifffile's.
        out = np.zeros((page.shaped[0], h, w, page.shaped[4]), np.uint8)
        fh = tif.filehandle
        for i, (offset, count) in enumerate(zip(page.dataoffsets, page.databytecounts, strict=True)):
            _, (s, _, sy, sx, _), shape = page.decode(None, i)  # position only, nothing decoded
            ya, yb = max(sy, y0), min(sy + shape[1], y0 + h, page.imagelength)
            xa, xb = max(sx, x0), min(sx + shape[2], x0 + w, page.imagewidth)
            if ya >= yb or xa >= xb or not count:
                continue
            fh.seek(offset)
            segment = page.decode(fh.read(count), i, jpegtables=page.jpegtables)[0]
            out[s, ya - y0 : yb - y0, xa - x0 : xb - x0] = segment[0, ya - sy : yb - sy, xa - sx : xb - sx]
    # (3, h, w, 1) for SYX, (1, h, w, 3) for YXS: both become (h, w, 3).
    return np.ascontiguousarray(np.moveaxis(out, 0, -2).reshape(h, w, -1))


def write_crop(path, rgb: np.ndarray, um: float) -> None:
    """Pyramidal OME-TIFF, YXS uint8, levels in SubIFDs halved down to PYRAMID_MAX_PX."""
    levels = [rgb]
    while max(levels[-1].shape[:2]) > PYRAMID_MAX_PX:
        a = levels[-1]
        a = np.pad(a, ((0, a.shape[0] % 2), (0, a.shape[1] % 2), (0, 0)), mode="edge")
        levels.append(
            a.reshape(a.shape[0] // 2, 2, a.shape[1] // 2, 2, 3).mean((1, 3)).round().astype(np.uint8)
        )
    kw = {"photometric": "rgb", "tile": (512, 512), "compression": "zlib"}
    meta = {
        "axes": "YXS",
        "PhysicalSizeX": um,
        "PhysicalSizeY": um,
        "PhysicalSizeXUnit": "µm",
        "PhysicalSizeYUnit": "µm",
    }
    with tifffile.TiffWriter(path, ome=True, bigtiff=True) as tif:
        tif.write(levels[0], subifds=len(levels) - 1, metadata=meta, **kw)
        for level in levels[1:]:
            tif.write(level, subfiletype=1, **kw)


def core_number(path) -> int:
    # Last match: the core id ends in _core###; BACKSUB appends _backsub after it.
    matches = re.findall(r"_core(\d{3})(?=[._])", Path(path).name)
    if not matches:
        raise SystemExit(
            f"{Path(path).name}: not a Coreograph core ({{slide}}_core###); give no --centroids for a whole slide"
        )
    return int(matches[-1])


def image_wh(path) -> tuple[int, int]:
    with tifffile.TiffFile(path) as tif:
        series = tif.series[0]
        return series.shape[series.axes.index("X")], series.shape[series.axes.index("Y")]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--core", required=True, help="mIF core OME-TIFF ({slide}_core###), or the stitched slide"
    )
    ap.add_argument(
        "--slide-wh", type=int, nargs=2, required=True, metavar=("W", "H"), help="stitched slide, px"
    )
    ap.add_argument("--mif-um", type=float, required=True, help="mIF pixel size, µm")
    ap.add_argument("--centroids", help="Coreograph's {slide}_centroids.txt; omit for a whole slide")
    ap.add_argument("--placement", required=True, help="placement.json from he_place.py")
    ap.add_argument("--he", required=True, help="H&E OME-TIFF")
    ap.add_argument("--frame", required=True, help="he_frame.json from he_describe.py")
    ap.add_argument("--margin-um", type=float, default=500.0)
    ap.add_argument("--out", default=".", help="directory for he_crop.ome.tif and crop.json")
    args = ap.parse_args(argv)

    frame = json.loads(Path(args.frame).read_text())
    placement = np.array(json.loads(Path(args.placement).read_text())["reference_um_to_moving_um"], float)
    he_um = frame["um_per_px"]
    centroid = read_centroid(args.centroids, core_number(args.core)) if args.centroids else None
    box = core_box(centroid, image_wh(args.core), args.slide_wh)
    he_wh = (frame["width_px"], frame["height_px"])
    origin, size = crop_window(box, placement, args.mif_um, he_um, args.margin_um, he_wh)
    outside = size == [0, 0]
    if outside:
        # Registration then fails and is recorded; the warp falls back to the placement (white).
        print(f"WARNING: {Path(args.core).name} maps outside the H&E; writing one H&E pixel", flush=True)
        size = [1, 1]
    rgb = read_window(args.he, frame, origin, size)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_crop(out / "he_crop.ome.tif", rgb, he_um)
    crop = {
        "core_box_slide_px": box,
        "he_origin_px": origin,
        "he_size_px": size,
        "mif_core_to_he_crop_um": core_to_crop(box, placement, args.mif_um, he_um, origin).tolist(),
        "mif_um": args.mif_um,
        "he_um": he_um,
        "margin_um": args.margin_um,
        "outside_he": outside,
    }
    (out / "crop.json").write_text(json.dumps(crop, indent=2) + "\n")
    print(json.dumps(crop), flush=True)


if __name__ == "__main__":
    main()
