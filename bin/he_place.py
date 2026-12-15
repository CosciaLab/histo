#!/usr/bin/env python3
# Adapted from Levente's valis_pipeline (scripts/place.py), commit 6df4c18.
"""Coarse rigid placement of the whole mIF slide on the whole H&E, by nuclei-density search.

Each side becomes a nuclei-density image: the mIF DNA channel, the H&E hematoxylin (colour
deconvolution). Every rotation (ANGLE_STEP_DEG) with and without a mirror is scored by masked
normalised cross-correlation (FFT, all shifts) at COARSE_UM; the best pose is refined at FINE_UM
within FINE_SEARCH_UM and ANGLE_STEP_DEG of it. Outside an image counts as glass (zero density).

Unattended: an ambiguous placement is recorded (`ambiguous: true`) and the run goes on.
Positions follow he_frames.py: µm = full-resolution pixel index × pixel size, (x, y), y down.
`reference_um_to_moving_um` maps mIF µm to H&E µm; its linear part is R(angle) · diag(-1 if
mirror else 1, 1), R the standard rotation in these axes (clockwise on screen).
"""

import argparse
import json
from pathlib import Path

import numpy as np
import tifffile
from he_frames import affine_apply, black_to_white
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.fft import irfft2, next_fast_len, rfft2
from skimage.color import rgb2hed

COARSE_UM = 16.0  # Levente's search grid
FINE_UM = 8.0  # Levente's refinement grid
FINE_SEARCH_UM = 250.0  # Levente: refine within this distance of the coarse peak
ANGLE_STEP_DEG = 2.0
FINE_ANGLE_STEP_DEG = 0.25
EXCLUDE_DEG = 10.0  # a pose this far in angle from the best is a rival
EXCLUDE_UM = 500.0  # ... or one that puts the mIF centre this far away (a TMA core pitch is ~1 mm)
AMBIGUOUS_GAP = 0.1
STRIP_ROWS = 512  # rows per strip when reducing a level, to bound float memory
OVERLAY_MAX_PX = 1500


def linear(angle_deg: float, mirror: bool) -> np.ndarray:
    """2 × 2 linear part of a pose: R(angle) · diag(-1 if mirror else 1, 1)."""
    a = np.deg2rad(angle_deg)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return rot @ np.diag([-1.0 if mirror else 1.0, 1.0])


def to_grid(plane: np.ndarray, px_um: float, grid_um: float, offset_um: float = 0.0) -> np.ndarray:
    """Resample a plane (pixel j centred at j * px_um + offset_um) to a grid with pixel k at k * grid_um."""
    plane = np.asarray(plane, np.float64)
    f = grid_um / px_um
    if f > 1:
        plane = ndimage.gaussian_filter(plane, (f - 1) / 2)  # anti-aliasing, as skimage's rescale
    shape = tuple(int(((n - 1) * px_um + offset_um) // grid_um) + 1 for n in plane.shape)
    return ndimage.affine_transform(
        plane, [f, f], offset=-offset_um / px_um, output_shape=shape, order=1, mode="nearest"
    )


def normalise(density: np.ndarray) -> np.ndarray:
    """Background (5th percentile) to 0, 99th percentile to 1, clipped; all zero if flat."""
    lo, hi = np.percentile(density, (5, 99))
    if hi - lo <= 1e-12 * max(abs(hi), 1.0):
        return np.zeros_like(density, np.float64)
    return np.clip((density - lo) / (hi - lo), 0, 1)


def render(ref: np.ndarray, grid_um: float, lin: np.ndarray):
    """The reference grid moved by lin: (template, weight, corner_um), template pixel q at corner_um + q * grid_um."""
    h, w = ref.shape
    corners = np.array([[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]], float) * grid_um @ lin.T
    corner = corners.min(0)
    sx, sy = (np.ceil((corners.max(0) - corner) / grid_um).astype(int) + 1).tolist()
    inv = np.linalg.inv(lin)
    # affine_transform works in (row, col): swap x and y.
    matrix, offset = inv[::-1, ::-1], (inv @ corner / grid_um)[::-1]
    kw = {"output_shape": (sy, sx), "order": 1, "mode": "constant", "cval": 0.0}
    weight = ndimage.affine_transform(np.ones_like(ref), matrix, offset, **kw) > 0.999
    template = np.where(weight, ndimage.affine_transform(ref, matrix, offset, **kw), 0.0)
    return template, weight, corner


class NCC:
    """Masked normalised cross-correlation of templates against one image, at every shift, by FFT."""

    def __init__(self, image: np.ndarray, max_template: tuple[int, int], threads: int = 1):
        self.image_shape = image.shape
        self.size = tuple(
            next_fast_len(i + t - 1, real=True) for i, t in zip(image.shape, max_template, strict=False)
        )
        self.threads = threads
        self.fi = rfft2(image, self.size, workers=threads)
        self.fi2 = rfft2(image**2, self.size, workers=threads)
        # A window this flat is glass: score 0 rather than amplify FFT round-off.
        self.var_floor = max(1e-3 * float(image.var()), 1e-12)

    def __call__(self, template: np.ndarray, weight: np.ndarray) -> np.ndarray:
        """Scores in [-1, 1]; index k is the template's top-left at image pixel k - (template.shape - 1)."""
        (th, tw), (ih, iw) = template.shape, self.image_shape
        score = np.zeros((ih + th - 1, iw + tw - 1))
        n = int(weight.sum())
        t = np.where(weight, template - (template[weight].mean() if n else 0.0), 0.0)
        t_norm = float(np.sqrt((t**2).sum()))
        if n == 0 or t_norm == 0:
            return score
        ft = rfft2(t[::-1, ::-1], self.size, workers=self.threads)
        fw = rfft2(weight[::-1, ::-1].astype(float), self.size, workers=self.threads)
        crop = (slice(0, ih + th - 1), slice(0, iw + tw - 1))
        num = irfft2(self.fi * ft, self.size, workers=self.threads)[crop]
        s1 = irfft2(self.fi * fw, self.size, workers=self.threads)[crop]
        s2 = irfft2(self.fi2 * fw, self.size, workers=self.threads)[crop]
        var = s2 - s1**2 / n
        ok = var > self.var_floor * n
        score[ok] = num[ok] / (t_norm * np.sqrt(var[ok]))
        return np.clip(score, -1, 1)


def _max_template(shape: tuple[int, int]) -> tuple[int, int]:
    """Largest rendered template of a grid of this shape, at any angle."""
    d = int(np.ceil(np.hypot(*shape))) + 2
    return (d, d)


def _disc(score: np.ndarray, k: tuple[int, int], radius_px: float) -> tuple[tuple[slice, slice], np.ndarray]:
    """The box around index k clipped to score, and the disc of radius_px inside it."""
    r = int(np.ceil(radius_px))
    box = tuple(slice(max(0, c - r), min(n, c + r + 1)) for c, n in zip(k, score.shape, strict=False))
    yy, xx = np.ogrid[box[0], box[1]]
    return box, (yy - k[0]) ** 2 + (xx - k[1]) ** 2 <= radius_px**2


def _subpixel(score: np.ndarray, k: tuple[int, int]) -> np.ndarray:
    """Parabolic peak offset (row, col) in [-0.5, 0.5] around index k."""
    out = np.zeros(2)
    for axis in (0, 1):
        lo, hi = list(k), list(k)
        lo[axis] -= 1
        hi[axis] += 1
        if lo[axis] < 0 or hi[axis] >= score.shape[axis]:
            continue
        a, b, c = score[tuple(lo)], score[k], score[tuple(hi)]
        if a - 2 * b + c < 0:
            out[axis] = np.clip(0.5 * (a - c) / (a - 2 * b + c), -0.5, 0.5)
    return out


def _pose(lin, k, template_shape, corner, grid_um, centre_um):
    """Translation (x, y) µm of the pose with the template's top-left at map index k (row, col), and the mIF centre it gives."""
    o_rc = np.asarray(k, float) - (np.asarray(template_shape) - 1)
    t = o_rc[::-1] * grid_um - corner
    return t, lin @ centre_um + t


def _rival(a: dict, b: dict) -> bool:
    turn = abs(a["angle"] - b["angle"]) % 360
    return (
        a["mirror"] != b["mirror"]
        or min(turn, 360 - turn) > EXCLUDE_DEG
        or np.linalg.norm(a["centre"] - b["centre"]) > EXCLUDE_UM
    )


def search(ref, ref_um, mov, mov_um, ref_offset_um=0.0, mov_offset_um=0.0, threads=1) -> dict:
    """Best rigid pose of the reference (mIF density) on the moving image (H&E density).

    gap = (best - rival) / best, rival = the best score (floored at 0) of any pose with the other mirror, > EXCLUDE_DEG of rotation, or > EXCLUDE_UM between mIF centres from the best; 0 if best <= 0.
    """
    ref_c = normalise(to_grid(ref, ref_um, COARSE_UM, ref_offset_um))
    mov_c = normalise(to_grid(mov, mov_um, COARSE_UM, mov_offset_um))
    centre_c = (np.array(ref_c.shape[::-1]) - 1) * COARSE_UM / 2
    ncc = NCC(mov_c, _max_template(ref_c.shape), threads)
    peaks = []  # per pose, its top peak and its top peak beyond EXCLUDE_UM
    for mirror in (False, True):
        for angle in np.arange(0, 360, ANGLE_STEP_DEG):
            lin = linear(angle, mirror)
            template, weight, corner = render(ref_c, COARSE_UM, lin)
            score = ncc(template, weight)
            for _ in range(2):
                k = np.unravel_index(int(np.argmax(score)), score.shape)
                _, centre = _pose(lin, k, template.shape, corner, COARSE_UM, centre_c)
                peaks.append(
                    {"score": float(score[k]), "angle": float(angle), "mirror": mirror, "centre": centre}
                )
                box, disc = _disc(score, k, EXCLUDE_UM / COARSE_UM)
                score[box][disc] = -np.inf
    best = max(peaks, key=lambda p: p["score"])
    rival = max([0.0] + [p["score"] for p in peaks if _rival(p, best)])
    gap = (best["score"] - rival) / best["score"] if best["score"] > 0 else 0.0
    print(
        f"coarse: angle {best['angle']} mirror {best['mirror']} score {best['score']:.3f} rival {rival:.3f}",
        flush=True,
    )

    # Refine the angle and the shift, keeping the mIF centre within FINE_SEARCH_UM of the coarse one.
    ref_f = normalise(to_grid(ref, ref_um, FINE_UM, ref_offset_um))
    mov_f = normalise(to_grid(mov, mov_um, FINE_UM, mov_offset_um))
    centre_f = (np.array(ref_f.shape[::-1]) - 1) * FINE_UM / 2
    ncc = NCC(mov_f, _max_template(ref_f.shape), threads)
    fine = None
    steps = np.arange(-ANGLE_STEP_DEG, ANGLE_STEP_DEG + FINE_ANGLE_STEP_DEG / 2, FINE_ANGLE_STEP_DEG)
    for angle in best["angle"] + steps:
        lin = linear(angle, best["mirror"])
        template, weight, corner = render(ref_f, FINE_UM, lin)
        score = ncc(template, weight)
        # Map index whose pose puts the mIF centre on the coarse one.
        t0 = best["centre"] - lin @ centre_f
        k0 = np.round((t0 + corner)[::-1] / FINE_UM + np.array(template.shape) - 1).astype(int)
        if not all(0 <= c < n for c, n in zip(k0, score.shape, strict=False)):
            continue
        box, disc = _disc(score, tuple(k0), FINE_SEARCH_UM / FINE_UM)
        local = np.where(disc, score[box], -np.inf)
        j = np.unravel_index(int(np.argmax(local)), local.shape)
        k = (box[0].start + j[0], box[1].start + j[1])
        if fine is None or score[k] > fine["score"]:
            t, _ = _pose(lin, np.add(k, _subpixel(score, k)), template.shape, corner, FINE_UM, centre_f)
            fine = {"score": float(score[k]), "angle": float(angle % 360), "lin": lin, "t": t}
    if fine is None:  # the coarse centre fell off every fine map: keep the coarse pose
        lin = linear(best["angle"], best["mirror"])
        fine = {"angle": best["angle"], "lin": lin, "t": best["centre"] - lin @ centre_c}
    matrix = np.eye(3)
    matrix[:2, :2], matrix[:2, 2] = fine["lin"], fine["t"]
    return {
        "method": "search",
        "reference_um_to_moving_um": matrix.tolist(),
        "gap": float(gap),
        "ambiguous": bool(gap < AMBIGUOUS_GAP),
        "angle_deg": fine["angle"],
        "mirror": bool(best["mirror"]),
        "score": best["score"],
        "rival_score": float(rival),
    }


def pick_level(levels_um: list[float], target_um: float) -> int:
    """The coarsest level not coarser than target_um; level 0 if all are."""
    ok = [i for i, um in enumerate(levels_um) if um <= target_um * (1 + 1e-6)]
    return max(ok, key=lambda i: levels_um[i]) if ok else 0


def reduce(plane: np.ndarray, px_um: float, offset_um: float, fn):
    """fn on strips of rows, then the mean of k × k blocks with k * px_um <= FINE_UM: (out, px_um, offset_um)."""
    h, w = plane.shape[:2]
    k = max(1, min(int(FINE_UM / px_um), h, w))
    h, w = h // k * k, w // k * k
    out = np.empty((h // k, w // k), np.float32)
    rows = max(1, STRIP_ROWS // k) * k
    for top in range(0, h, rows):
        strip = np.asarray(fn(plane[top : min(top + rows, h), :w]), np.float32)
        r = strip.shape[0]
        out[top // k : (top + r) // k] = strip.reshape(r // k, k, w // k, k).mean((1, 3))
    return out, px_um * k, offset_um + (k - 1) / 2 * px_um


def hematoxylin(rgb: np.ndarray) -> np.ndarray:
    return rgb2hed(black_to_white(np.array(rgb)))[..., 0]  # a copy: the caller's H&E stays as read


def _level_offset(level_um: float, base_um: float) -> float:
    # A pyramid level pixel is taken as the mean of a block of full-resolution pixels.
    return (level_um - base_um) / 2


def read_mif(path, dna_index: int, mif_um: float):
    """Channel dna_index of series 0 at the level nearest FINE_UM but not coarser: (plane, px_um, offset_um)."""
    path = Path(path)
    with tifffile.TiffFile(path) as tif:
        levels = tif.series[0].levels
        widths = [lv.shape[lv.axes.index("X")] for lv in levels]
        level = pick_level([mif_um * widths[0] / w for w in widths], FINE_UM)
        lv = levels[level]
        if lv.axes not in ("CYX", "YX"):
            raise SystemExit(f"{path.name}: expected axes CYX or YX, got {lv.axes}")
        channels = lv.shape[0] if lv.axes == "CYX" else 1
        if not 0 <= dna_index < channels:
            raise SystemExit(f"{path.name}: no channel {dna_index}; it has {channels}")
        plane = lv.pages[dna_index].asarray()
    px_um = mif_um * widths[0] / widths[level]
    print(f"mIF: level {level}, {plane.shape[1]} x {plane.shape[0]} px at {px_um:.4g} um/px", flush=True)
    return plane, px_um, _level_offset(px_um, mif_um)


def read_he(path, frame: dict):
    """The H&E series at frame["series_index"], level nearest FINE_UM but not coarser, as YXS: (rgb, px_um, offset_um)."""
    path = Path(path)
    levels = frame["levels"]
    levels_um = [frame["um_per_px"] * levels[0][0] / lv[0] for lv in levels]
    level = pick_level(levels_um, FINE_UM)
    with tifffile.TiffFile(path) as tif:
        index = frame["series_index"]
        if not 0 <= index < len(tif.series):
            raise SystemExit(f"{path.name}: no series {index}; it has {len(tif.series)}")
        series = tif.series[index]
        if not 0 <= level < len(series.levels):
            raise SystemExit(f"{path.name}: series {index} has no level {level}")
        lv = series.levels[level]
        axes = lv.axes
        wh = (lv.shape[axes.index("X")], lv.shape[axes.index("Y")])
        if wh != tuple(levels[level]):
            raise SystemExit(
                f"{path.name}: level {level} is {wh} px, he_frame.json says {tuple(levels[level])}"
            )
        rgb = lv.asarray()
    if axes == "SYX":
        rgb = rgb.transpose(1, 2, 0)
    elif axes != "YXS":
        raise SystemExit(f"{path.name}: expected axes YXS or SYX, got {axes}")
    print(
        f"H&E: series {index} level {level}, {wh[0]} x {wh[1]} px at {levels_um[level]:.4g} um/px", flush=True
    )
    return np.ascontiguousarray(rgb), levels_um[level], _level_offset(levels_um[level], frame["um_per_px"])


def overlay(rgb, rgb_um, rgb_offset_um, ref_density, ref_grid_um, placement: dict) -> Image.Image:
    """The H&E with the placed mIF density in green and its outline in yellow, at most OVERLAY_MAX_PX."""
    h, w = rgb.shape[:2]
    scale = min(1.0, OVERLAY_MAX_PX / max(h, w))
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    he = np.asarray(Image.fromarray(rgb).resize(size, Image.Resampling.LANCZOS), float)
    # Display pixel centres in H&E µm, mapped to mIF µm, then to mIF grid indices.
    rows, cols = np.mgrid[: he.shape[0], : he.shape[1]]
    he_um = (
        np.c_[cols.ravel(), rows.ravel()] * (rgb_um / scale) + (0.5 / scale - 0.5) * rgb_um + rgb_offset_um
    )
    inv = np.linalg.inv(np.asarray(placement["reference_um_to_moving_um"], float))
    grid = affine_apply(inv, he_um) / ref_grid_um
    density = ndimage.map_coordinates(ref_density, [grid[:, 1], grid[:, 0]], order=1, cval=np.nan).reshape(
        he.shape[:2]
    )
    inside = np.isfinite(density)
    d = np.nan_to_num(density)[..., None] * 0.6
    out = he * (1 - d) + np.array([0, 255, 0]) * d
    out[inside & ~ndimage.binary_erosion(inside)] = (255, 255, 0)
    img = Image.fromarray(out.round().astype(np.uint8))
    flag = "AMBIGUOUS" if placement["ambiguous"] else "ok"
    text = (
        f"gap {placement['gap']:.2f} {flag}, angle {placement['angle_deg']:.2f}, mirror {placement['mirror']}"
    )
    ImageDraw.Draw(img).text((5, 5), text, fill=(255, 0, 0))
    return img


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mif", required=True, help="stitched mIF OME-TIFF (CYX)")
    ap.add_argument("--dna-index", type=int, required=True, help="0-based DNA channel to place")
    ap.add_argument("--mif-um", type=float, required=True, help="mIF pixel size, µm")
    ap.add_argument("--he", required=True, help="H&E OME-TIFF")
    ap.add_argument("--frame", required=True, help="he_frame.json from he_describe.py")
    ap.add_argument("--out", default=".", help="directory for placement.json and placement.jpg")
    ap.add_argument("--threads", type=int, default=1)
    args = ap.parse_args(argv)

    frame = json.loads(Path(args.frame).read_text())
    plane, mif_px, mif_off = read_mif(args.mif, args.dna_index, args.mif_um)
    ref, ref_um, ref_off = reduce(plane, mif_px, mif_off, lambda s: s)
    del plane
    rgb, he_px, he_off = read_he(args.he, frame)
    mov, mov_um, mov_off = reduce(rgb, he_px, he_off, hematoxylin)

    placement = search(ref, ref_um, mov, mov_um, ref_off, mov_off, args.threads)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "placement.json").write_text(json.dumps(placement, indent=2) + "\n")
    ref_f = normalise(to_grid(ref, ref_um, FINE_UM, ref_off))
    overlay(rgb, he_px, he_off, ref_f, FINE_UM, placement).save(out / "placement.jpg", quality=90)
    print(json.dumps(placement), flush=True)


if __name__ == "__main__":
    main()
