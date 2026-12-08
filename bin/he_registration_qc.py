#!/usr/bin/env python3
# Adapted from Levente's valis_pipeline (scripts/qc.py and scripts/landmarks.py), commit 6df4c18.
"""Registration QC for one core, without manual landmarks: auto landmarks, folds, round trip, JPEGs.

Writes registration_qc/: summary.json (stage_used, status, error, auto_landmark_median_um,
auto_landmark_n and auto_landmark_tried per stage, folded_tissue_percent, round_trip_p95_um),
overview.jpg and crops.jpg.
Folds and round trip are for stage_used, the finest stage (he_frames.choose_map), over the mIF
tissue. Images show the mIF DNA (inverted grey), the H&E pulled onto the mIF grid through
stage_used, and a checkerboard of the two.

Frames (he_frames.py): "mif" µm = mIF core pixel index × mif_um; "he" µm = H&E crop pixel index ×
he_um. Every image is sampled at µm points, so one grid serves both sides.
"""

import argparse
import json
from functools import partial
from pathlib import Path

import numpy as np
import tifffile
from he_frames import AFFINE_STAGES, STAGES, PointMap, affine_apply, black_to_white, choose_map
from PIL import Image
from scipy.ndimage import distance_transform_edt, gaussian_filter, map_coordinates
from skimage.color import rgb2hed
from skimage.feature import match_template
from skimage.filters import threshold_otsu

OVERVIEW_UM = 8.0  # Levente's overview pixel, changed only to keep a panel PANEL_PX long
PANEL_PX = (400, 640)
CROP_UM = 160.0  # Levente's full-resolution crop width
CROP_MAX_PX = 320
N_CROPS = 4
CHECKER_TILES = 8  # along the longer side of a panel
MATCH_UM = 2.77  # Levente's "fine" landmark tier: matching pixel, µm ...
BACK_TOL_UM = 5.0  # ... and back-search tolerance, µm
TEMPLATE_UM = 90.0  # mIF patch matched around each landmark
REACH_UM = 30.0  # largest residual a landmark can measure
LANDMARK_UM = 100.0  # landmark grid spacing over the tissue
MAX_LANDMARKS = 400
MIN_NCC = 0.2
FOLD_STEP_UM = 1.0  # finite-difference step for the map's Jacobian (point-map nodes are 5 µm apart)
UM_PER_UNIT = {"µm": 1.0, "um": 1.0, "nm": 1e-3, "mm": 1e3}


class Plane:
    """An image read at one level: bilinear samples at (n, 2) µm points, (n,) or (n, 3), NaN outside."""

    def __init__(self, array, px_um: float, origin_um):
        self.array, self.px_um = array, float(px_um)
        self.origin_um = np.asarray(origin_um, float)  # x, y of array pixel [0, 0]'s centre

    def __call__(self, points_um):
        points_um = np.asarray(points_um, float).reshape(-1, 2)
        where = [
            (points_um[:, 1] - self.origin_um[1]) / self.px_um,
            (points_um[:, 0] - self.origin_um[0]) / self.px_um,
        ]
        planes = [self.array] if self.array.ndim == 2 else np.moveaxis(self.array, -1, 0)
        sample = partial(map_coordinates, order=1, mode="constant", cval=np.nan, output=np.float64)
        out = np.stack([sample(p, where) for p in planes], axis=-1)
        return out[:, 0] if self.array.ndim == 2 else out


def level_scale(w0: int, w: int) -> float:
    """Level-0 pixels per level pixel: 2**k for a halved pyramid level, else the width ratio."""
    k = round(np.log2(w0 / w))
    return 2.0**k if w in (w0 // 2**k, -(-w0 // 2**k)) else w0 / w


def read_window(tif, page, x0: int, y0: int, w: int, h: int, fill: int = 0) -> np.ndarray:
    """Pixels [y0:y0+h, x0:x0+w] of a page, YX or YXS; only the tiles or strips that touch it are read.

    Sparse (zero-byte) tiles read as fill.
    """
    out = np.full((h, w, page.shaped[0] * page.shaped[4]), fill, page.dtype)
    for i, (offset, count) in enumerate(zip(page.dataoffsets, page.databytecounts, strict=True)):
        _, (s, _, sy, sx, _), shape = page.decode(None, i)  # position only, nothing decoded
        ya, yb = max(sy, y0), min(sy + shape[1], y0 + h, page.imagelength)
        xa, xb = max(sx, x0), min(sx + shape[2], x0 + w, page.imagewidth)
        if ya >= yb or xa >= xb or not count:
            continue
        tif.filehandle.seek(offset)
        segment = page.decode(tif.filehandle.read(count), i, jpegtables=page.jpegtables)[0]
        part = segment[0, ya - sy : yb - sy, xa - sx : xb - sx]
        out[ya - y0 : yb - y0, xa - x0 : xb - x0, s : s + part.shape[-1]] = part
    return out[..., 0] if out.shape[-1] == 1 else out


def read_plane(path, channel, um: float, step_um: float, box_um=None) -> Plane:
    """Channel `channel` of a CYX/YX image (None: an RGB YXS image) for sampling every step_um.

    Reads the coarsest level not coarser than step_um, only the window over box_um = (x0, y0, x1,
    y1) µm (None: all), then averages blocks of pixels up to step_um.
    """
    path = Path(path)
    with tifffile.TiffFile(path) as tif:
        levels = tif.series[0].levels
        w0 = levels[0].shape[levels[0].axes.index("X")]
        scales = [level_scale(w0, lv.shape[lv.axes.index("X")]) for lv in levels]
        fit = [i for i, k in enumerate(scales) if k * um <= step_um * (1 + 1e-6)]
        index = max(fit, key=lambda i: scales[i]) if fit else 0
        level, k = levels[index], scales[index]
        expected = ("YXS",) if channel is None else ("CYX", "YX")
        if level.axes not in expected:
            raise SystemExit(f"{path.name}: expected axes {' or '.join(expected)}, got {level.axes}")
        if channel is not None and not 0 <= channel < len(level.pages):
            raise SystemExit(f"{path.name}: no channel {channel}; it has {len(level.pages)}")
        page = level.pages[channel or 0].aspage()
        level_um = k * um
        offset_um = (level_um - um) / 2  # a level pixel is the mean of a k × k block
        x0, y0, x1, y1 = 0, 0, page.imagewidth, page.imagelength
        if box_um is not None:
            lo = np.floor((np.asarray(box_um[:2]) - offset_um) / level_um).astype(int) - 2
            hi = np.ceil((np.asarray(box_um[2:]) - offset_um) / level_um).astype(int) + 3
            # At least one pixel, inside the image: points beyond it then sample NaN, not a black pad.
            x0, y0 = np.clip(lo, 0, [x1 - 1, y1 - 1])
            x1, y1 = np.maximum(np.minimum(hi, [x1, y1]), [x0 + 1, y0 + 1])
        if channel is None:  # H&E: sparse tiles and unscanned (pure black) areas are background
            array = black_to_white(read_window(tif, page, x0, y0, x1 - x0, y1 - y0, fill=255))
        else:
            array = read_window(tif, page, x0, y0, x1 - x0, y1 - y0)
    b = max(1, min(int(step_um / level_um + 1e-6), *array.shape[:2]))
    if b > 1:
        h, w = array.shape[0] // b * b, array.shape[1] // b * b
        blocks = array[:h, :w].astype(np.float32).reshape(h // b, b, w // b, b, *array.shape[2:])
        array = blocks.mean((1, 3))
    origin = np.array([x0, y0]) * level_um + offset_um + (b - 1) / 2 * level_um
    return Plane(array, level_um * b, origin)


def pixel_um(path) -> float:
    """PhysicalSizeX in µm from the OME-XML of the first image."""
    with tifffile.TiffFile(path) as tif:
        xml = tif.ome_metadata
    image = tifffile.xml2dict(xml).get("OME", {}).get("Image", {}) if xml else {}
    pixels = (image[0] if isinstance(image, list) else image).get("Pixels", {})
    unit = pixels.get("PhysicalSizeXUnit", "µm")
    if "PhysicalSizeX" not in pixels or unit not in UM_PER_UNIT:
        raise SystemExit(f"{Path(path).name}: no PhysicalSizeX in µm in the OME-XML")
    return float(pixels["PhysicalSizeX"]) * UM_PER_UNIT[unit]


def load_stage(maps_dir, stage: str, a: str, b: str):
    """The stage's a -> b map as a function of (n, 2) µm points, or None if it is absent."""
    if stage in AFFINE_STAGES:
        file = Path(maps_dir) / stage / f"{a}_to_{b}.json"
        if file.exists():
            return partial(affine_apply, np.array(json.loads(file.read_text())["matrix_um"], float))
        return None
    file = Path(maps_dir) / stage / f"{a}_to_{b}.npz"
    return PointMap.load(file) if file.exists() else None


def grid(extent_um, step_um: float):
    """Points every step_um over [0, extent_um] (x, y), as ((ny * nx, 2), (ny, nx))."""
    xs = np.arange(0.0, extent_um[0] + 1e-9, step_um)
    ys = np.arange(0.0, extent_um[1] + 1e-9, step_um)
    gy, gx = np.meshgrid(ys, xs, indexing="ij")
    return np.c_[gx.ravel(), gy.ravel()], gx.shape


def tissue_mask(dna: np.ndarray, step_um: float) -> np.ndarray:
    """Otsu on the DNA smoothed over OVERVIEW_UM (nuclei and the gaps between them are both tissue); nothing where it is uniform."""
    finite = np.isfinite(dna)
    if not finite.any() or np.ptp(dna[finite]) == 0:
        return np.zeros(dna.shape, bool)
    smooth = gaussian_filter(np.where(finite, dna, 0.0), max(1.0, OVERVIEW_UM / step_um))
    return finite & (smooth > threshold_otsu(smooth[finite]))


def folds(mapping, points_um, step_um: float = FOLD_STEP_UM):
    """% of points where the map folds: its Jacobian determinant has the opposite sign to (or is 0 against) its global affine's.

    A mirror has a negative determinant everywhere, so a mirrored map that does not fold gives 0.
    NaN points are left out; None without finite points.
    """
    p = np.asarray(points_um, float).reshape(-1, 2)
    if not len(p):
        return None
    f0, fx, fy = (mapping(p + d) for d in ([0, 0], [step_um, 0], [0, step_um]))
    jx, jy = (fx - f0) / step_um, (fy - f0) / step_um
    det = jx[:, 0] * jy[:, 1] - jy[:, 0] * jx[:, 1]
    ok = np.isfinite(det) & np.isfinite(f0).all(1)
    if ok.sum() < 3:
        return None
    affine = np.linalg.lstsq(np.c_[p[ok], np.ones(ok.sum())], f0[ok], rcond=None)[0]
    sign = 1.0 if np.linalg.det(affine[:2].T) >= 0 else -1.0
    return round(float(100 * np.mean(det[ok] * sign <= 0)), 3)


def round_trip(forward, backward, points_um):
    """95th percentile of |backward(forward(p)) - p| in µm over the points, NaN-safe; None if none is finite."""
    p = np.asarray(points_um, float).reshape(-1, 2)
    if not len(p):
        return None
    error = np.linalg.norm(backward(forward(p)) - p, axis=1)
    error = error[np.isfinite(error)]
    return round(float(np.percentile(error, 95)), 4) if len(error) else None


def hematoxylin(rgb: np.ndarray) -> np.ndarray:
    """Hematoxylin optical density of (n, 3) RGB samples (0..255); NaN rows stay NaN."""
    out = np.full(len(rgb), np.nan)
    ok = np.isfinite(rgb).all(1)
    if ok.any():
        out[ok] = rgb2hed(np.clip(rgb[ok] / 255.0, 0, 1)[None])[0, :, 0]
    return out


def patch(image, centre_um, half: int) -> np.ndarray:
    """(2 half + 1)² samples of image (a function of µm points) every MATCH_UM around centre_um."""
    k = np.arange(-half, half + 1) * MATCH_UM
    gy, gx = np.meshgrid(k + centre_um[1], k + centre_um[0], indexing="ij")
    return image(np.c_[gx.ravel(), gy.ravel()]).reshape(gx.shape)


def offset(template: np.ndarray, search: np.ndarray):
    """Shift (x, y) in MATCH_UM pixels of the best normalised cross-correlation, or None.

    None when anything is NaN, the template is flat, the peak is below MIN_NCC or on the edge of
    the search (the residual may be larger than the reach).
    """
    if not (np.isfinite(template).all() and np.isfinite(search).all()) or np.ptp(template) == 0:
        return None
    score = match_template(search, template)
    iy, ix = np.unravel_index(np.argmax(score), score.shape)
    r = score.shape[0] // 2
    if score[iy, ix] < MIN_NCC or not (0 < iy < 2 * r and 0 < ix < 2 * r):
        return None

    def vertex(lo, mid, hi):  # parabola through three samples
        d = lo - 2 * mid + hi
        return 0.0 if d >= 0 else 0.5 * (lo - hi) / d

    dx = vertex(score[iy, ix - 1], score[iy, ix], score[iy, ix + 1])
    dy = vertex(score[iy - 1, ix], score[iy, ix], score[iy + 1, ix])
    return np.array([ix - r + dx, iy - r + dy])


def landmark_residual(mif, he_on_mif, point_um):
    """Residual misalignment (µm) at one landmark, or None if the match is not confirmed.

    The mIF DNA patch is found in the pulled H&E hematoxylin; the H&E patch found there must lead
    back to the landmark within BACK_TOL_UM.
    """
    half, reach = round(TEMPLATE_UM / 2 / MATCH_UM), round(REACH_UM / MATCH_UM)
    there = offset(patch(mif, point_um, half), patch(he_on_mif, point_um, half + reach))
    if there is None:
        return None
    found = point_um + there * MATCH_UM
    back = offset(patch(he_on_mif, found, half), patch(mif, found, half + reach))
    if back is None or np.linalg.norm((there + back) * MATCH_UM) > BACK_TOL_UM:
        return None
    return float(np.linalg.norm(there * MATCH_UM))


def auto_landmarks(mif, he_on_mif, points_um) -> list[float]:
    """Residuals at the confirmed landmarks: a relative indicator (local matching), not true accuracy."""
    residuals = (landmark_residual(mif, he_on_mif, p) for p in points_um)
    return [r for r in residuals if r is not None]


def landmark_points(mask, step_um: float, extent_um) -> np.ndarray:
    """Tissue points every LANDMARK_UM, centred on the core, at most MAX_LANDMARKS."""
    start = (np.asarray(extent_um) % LANDMARK_UM) / 2
    xs, ys = np.arange(start[0], extent_um[0], LANDMARK_UM), np.arange(start[1], extent_um[1], LANDMARK_UM)
    gy, gx = np.meshgrid(ys, xs, indexing="ij")
    points = np.c_[gx.ravel(), gy.ravel()]
    if not len(points):
        return points
    ij = np.clip(np.round(points[:, ::-1] / step_um).astype(int), 0, np.array(mask.shape) - 1)
    points = points[mask[ij[:, 0], ij[:, 1]]]
    if len(points) > MAX_LANDMARKS:
        points = points[np.unique(np.linspace(0, len(points) - 1, MAX_LANDMARKS).round().astype(int))]
    return points


def crop_centres(mask, step_um: float, extent_um) -> np.ndarray:
    """Up to N_CROPS tissue points far apart, deepest in the tissue first; the core centre without tissue."""
    if not mask.any():
        return np.asarray(extent_um, float)[None] / 2
    depth = distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1] * step_um
    inner = mask & (depth >= CROP_UM / 2)
    ij = np.argwhere(inner if inner.any() else mask)
    xy = ij[:, ::-1] * step_um
    chosen = [int(np.argmax(depth[ij[:, 0], ij[:, 1]]))]
    gap = np.linalg.norm(xy - xy[chosen[0]], axis=1)
    while len(chosen) < N_CROPS and gap.max() > CROP_UM:  # farthest-point sampling
        chosen.append(int(np.argmax(gap)))
        gap = np.minimum(gap, np.linalg.norm(xy - xy[chosen[-1]], axis=1))
    return xy[chosen]


def show_dna(values: np.ndarray) -> np.ndarray:
    """DNA as inverted grey RGB uint8 (nuclei dark, as in H&E), stretched to 1–99.5 %; NaN white."""
    finite = np.isfinite(values)
    out = np.ones(values.shape)
    if finite.any():
        lo, hi = np.percentile(values[finite], [1, 99.5])
        out[finite] = 1 - np.clip((values[finite] - lo) / max(hi - lo, 1e-9), 0, 1)
    return np.repeat((out * 255).round().astype(np.uint8)[..., None], 3, axis=-1)


def show_he(rgb: np.ndarray) -> np.ndarray:
    return np.where(np.isfinite(rgb), rgb, 255).clip(0, 255).round().astype(np.uint8)


def panels(dna_rgb: np.ndarray, he_rgb: np.ndarray, tiles: int = CHECKER_TILES) -> np.ndarray:
    """mIF | H&E | checkerboard of the two, side by side with a white gap."""
    tile = max(1, -(-max(dna_rgb.shape[:2]) // tiles))
    yy, xx = np.indices(dna_rgb.shape[:2]) // tile
    checker = np.where(((yy + xx) % 2 == 0)[..., None], dna_rgb, he_rgb)
    gap = np.full((dna_rgb.shape[0], 4, 3), 255, np.uint8)
    return np.concatenate([dna_rgb, gap, he_rgb, gap, checker], axis=1)


def pull_he(he_path, he_um: float, mapping, points_um, step_um: float) -> np.ndarray:
    """H&E RGB at mapping(points), (n, 3), NaN outside the H&E or the map; only the window it needs is read."""
    q = mapping(points_um)
    finite = np.isfinite(q).all(1)
    if not finite.any():
        return np.full((len(q), 3), np.nan)
    box = (*q[finite].min(0), *q[finite].max(0))
    return read_plane(he_path, None, he_um, step_um, box)(q)


def crops_image(args, he_um: float, mapping, centres) -> np.ndarray:
    """One row per centre: CROP_UM-wide mIF | H&E | checkerboard, at the mIF pixel or CROP_MAX_PX across."""
    step = max(args.mif_um, CROP_UM / CROP_MAX_PX)
    n = int(round(CROP_UM / step))
    k = (np.arange(n) - (n - 1) / 2) * step
    rows = []
    for c in centres:
        gy, gx = np.meshgrid(k + c[1], k + c[0], indexing="ij")
        points = np.c_[gx.ravel(), gy.ravel()]
        mif = read_plane(args.mif, args.dna_index, args.mif_um, step, (*(c + k[0]), *(c + k[-1])))
        dna = show_dna(mif(points).reshape(n, n))
        he = show_he(pull_he(args.he, he_um, mapping, points, step).reshape(n, n, 3))
        rows += [panels(dna, he, tiles=4), np.full((4, 3 * n + 8, 3), 255, np.uint8)]
    return np.concatenate(rows[:-1], axis=0)


def summarise(args) -> dict:
    reg = Path(args.registration)
    maps = reg / "maps"
    record_file = reg / "registration.json"
    record = json.loads(record_file.read_text()) if record_file.exists() else {}
    he_um = pixel_um(args.he)
    with tifffile.TiffFile(args.mif) as tif:
        level = tif.series[0].levels[0]
        mif_wh = (level.shape[level.axes.index("X")], level.shape[level.axes.index("Y")])
    extent = (np.array(mif_wh) - 1) * args.mif_um

    stage_used, forward = choose_map(maps, "mif", "he")
    backward = load_stage(maps, stage_used, "he", "mif")
    step = max(args.mif_um, np.clip(OVERVIEW_UM, *(max(extent) / (np.array(PANEL_PX[::-1]) - 1))))
    points, shape = grid(extent, step)
    dna = read_plane(args.mif, args.dna_index, args.mif_um, step)(points).reshape(shape)
    mask = tissue_mask(dna, step)
    tissue = points[mask.ravel()]
    print(f"stage {stage_used}; {mask.sum()} tissue points at {step:.3g} µm", flush=True)

    mif_match = read_plane(args.mif, args.dna_index, args.mif_um, MATCH_UM)
    he_match = read_plane(args.he, None, he_um, MATCH_UM)
    landmarks = landmark_points(mask, step, extent)
    medians, counts, tried = {}, {}, {}
    for stage in reversed(STAGES):
        mapping = load_stage(maps, stage, "mif", "he")
        if mapping is None:
            continue
        found = auto_landmarks(mif_match, lambda p, m=mapping: hematoxylin(he_match(m(p))), landmarks)
        medians[stage] = round(float(np.median(found)), 3) if found else None
        counts[stage], tried[stage] = len(found), len(landmarks)
        print(f"{stage}: {len(found)} of {len(landmarks)} landmarks, median {medians[stage]} µm", flush=True)

    summary = {
        "stage_used": stage_used,
        "status": record.get("status"),
        "error": record.get("error"),
        "auto_landmark_median_um": medians,
        "auto_landmark_n": counts,
        "auto_landmark_tried": tried,
        "folded_tissue_percent": folds(forward, tissue),
        "round_trip_p95_um": round_trip(forward, backward, tissue) if backward else None,
    }

    out = Path(args.out) / "registration_qc"
    out.mkdir(parents=True, exist_ok=True)
    he = show_he(pull_he(args.he, he_um, forward, points, step).reshape(*shape, 3))
    Image.fromarray(panels(show_dna(dna), he)).save(out / "overview.jpg", quality=90)
    centres = crop_centres(mask, step, extent)
    Image.fromarray(crops_image(args, he_um, forward, centres)).save(out / "crops.jpg", quality=90)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary), flush=True)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--registration", required=True, help="registration/ from he_register.py")
    ap.add_argument("--mif", required=True, help="mIF core OME-TIFF (CYX), or the stitched slide")
    ap.add_argument("--dna-index", type=int, required=True, help="DNA channel (the one registered on)")
    ap.add_argument("--mif-um", type=float, required=True, help="mIF pixel size, µm")
    ap.add_argument("--he", required=True, help="he_crop.ome.tif from he_crop.py")
    ap.add_argument("--out", default=".", help="directory for registration_qc/")
    summarise(ap.parse_args(argv))


if __name__ == "__main__":
    main()
