#!/usr/bin/env python3
"""Map Coreograph core boxes through a coarse placement onto the H&E; write a contact sheet.

Each row of the sheet: the mIF core | the H&E crop that holds its mapped box plus a margin.
Spike pass: every core's tissue lies inside its crop.

Conventions (see README): placement matrix is 3x3, homogeneous, mIF slide um -> H&E um, with
um = px * pixel size. The half-pixel convention is ignored; it is far below the margin.
Core n is row n-1 of the centroids file, whose rows are (y, x) in slide pixels.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from compare_czi import open_level0, to_rgb8, yxc


def core_box(centroid_yx, core_hw, slide_hw):
    """[x, y, w, h] of a core of shape (h, w) centred on the centroid, clipped to the slide."""
    (cy, cx), (h, w), (sh, sw) = centroid_yx, core_hw, slide_hw
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    x1, y1 = min(x0 + w, sw), min(y0 + h, sh)
    x0, y0 = max(x0, 0), max(y0, 0)
    return [x0, y0, x1 - x0, y1 - y0]


def map_box(box, matrix, mif_um, he_um, margin_um, he_hw):
    """H&E pixel window [x, y, w, h] around the mapped box plus a margin, clipped to the H&E."""
    x, y, w, h = box
    corners = np.array([[x, y, 1], [x + w, y, 1], [x, y + h, 1], [x + w, y + h, 1]], float).T
    corners[:2] *= mif_um
    mapped = (np.asarray(matrix, float) @ corners)[:2] / he_um  # H&E px, shape (2, 4)
    m = margin_um / he_um
    x0, y0 = np.floor(mapped.min(axis=1) - m).astype(int)
    x1, y1 = np.ceil(mapped.max(axis=1) + m).astype(int)
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, he_hw[1]), min(y1, he_hw[0])
    return [int(x0), int(y0), int(max(x1 - x0, 0)), int(max(y1 - y0, 0))]


def map_point(xy_px, matrix, mif_um, he_um):
    """(x, y) in slide px -> ((x, y) in mIF um, (x, y) in H&E um, (x, y) in H&E px)."""
    mif = np.asarray(xy_px, float) * mif_um
    he = (np.asarray(matrix, float) @ np.array([mif[0], mif[1], 1.0]))[:2]
    return mif, he, he / he_um


def grey8(a, dna):
    """(y, x, c) channel `dna` scaled to uint8 on its 1-99.5 percentiles, as RGB."""
    ch = a[:, :, dna].astype(np.float32)
    lo, hi = np.percentile(ch, [1, 99.5])
    ch = np.clip((ch - lo) / max(hi - lo, 1e-6), 0, 1)
    return np.repeat((ch * 255).astype(np.uint8)[:, :, None], 3, axis=2)


def fit_height(img, height):
    """Nearest-neighbour resize to a fixed height, keeping the aspect ratio."""
    w = max(1, round(img.shape[1] * height / img.shape[0]))
    return np.asarray(Image.fromarray(img).resize((w, height), Image.NEAREST))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--placement", type=Path, required=True, help="Levente's placement.json")
    p.add_argument("--matrix-key", default="reference_um_to_moving_um")
    p.add_argument("--centroids", type=Path, required=True, help="{slide}_centroids.txt")
    p.add_argument("--cores-dir", type=Path, required=True, help="holds {slide}_coreNNN.*tif")
    p.add_argument("--slide", type=Path, required=True, help="Ashlar slide image (reference)")
    p.add_argument("--he", type=Path, required=True, help="H&E OME-TIFF (moving)")
    p.add_argument("--dna-index", type=int, required=True, help="DNA channel used for placement")
    p.add_argument("--mif-um", type=float, help="default: slide OME PhysicalSizeX")
    p.add_argument("--he-um", type=float, help="default: H&E OME PhysicalSizeX")
    p.add_argument("--margin-um", type=float, default=500)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)

    zs, axs, _, um_s = open_level0(a.slide)
    zh, axh, _, um_h = open_level0(a.he)
    mif_um, he_um = a.mif_um or um_s, a.he_um or um_h
    if not (mif_um and he_um):
        raise SystemExit("pixel size missing from the OME-XML: pass --mif-um and --he-um")
    slide_hw = (zs.shape[axs.index("Y")], zs.shape[axs.index("X")])
    he_hw = (zh.shape[axh.index("Y")], zh.shape[axh.index("X")])
    placement = json.loads(a.placement.read_text())
    if a.matrix_key not in placement:
        raise SystemExit(f"no key {a.matrix_key!r} in {a.placement}; keys: {sorted(placement)}")
    matrix = np.array(placement[a.matrix_key], float)
    centroids = np.loadtxt(a.centroids, ndmin=2)

    a.out.mkdir(parents=True, exist_ok=True)
    print("placement matrix (mIF um (x, y, 1) -> H&E um; x right, y down):")
    print(np.array2string(matrix, precision=4, suppress_small=True))
    rows, report, dropped = [], [], []
    for f in sorted(a.cores_dir.glob("*_core[0-9][0-9][0-9].*tif")):
        n = int(f.name.split("_core")[1][:3])
        zc, axc, _, _ = open_level0(f)
        core_hw = (zc.shape[axc.index("Y")], zc.shape[axc.index("X")])
        box = core_box(centroids[n - 1], core_hw, slide_hw)
        x, y, w, h = box
        mif = yxc(zc, axc, 0, core_hw[0])
        slide_px = yxc(zs, axs, y, y + h, x, x + w)
        # Does the box really cut the core? Tests the centroid row, the centring and the clip.
        same = bool(
            box[2:] == [core_hw[1], core_hw[0]]
            and (slide_px[:, :, a.dna_index] == mif[:, :, a.dna_index]).all()
        )
        hb = map_box(box, matrix, mif_um, he_um, a.margin_um, he_hw)
        he = to_rgb8(yxc(zh, axh, hb[1], hb[1] + hb[3], hb[0], hb[0] + hb[2])) if hb[2] and hb[3] else None
        report.append({"core": n, "box_slide_px": box, "box_matches_core_pixels": same, "he_window_px": hb})
        if len(report) == 1:  # first core only
            mif_c, he_c, he_px = map_point((x + w / 2, y + h / 2), matrix, mif_um, he_um)
            print(
                f"core {n} centre: mIF {mif_c.round(1)} um -> H&E {he_c.round(1)} um = H&E px {he_px.round(0)}"
            )
        if he is None:
            dropped.append(n)
        else:
            rows.append(
                np.concatenate([fit_height(grey8(mif, a.dna_index), 300), fit_height(he, 300)], axis=1)
            )
    if rows:
        width = max(r.shape[1] for r in rows)
        sheet = np.concatenate([np.pad(r, ((0, 4), (0, width - r.shape[1]), (0, 0))) for r in rows])
        Image.fromarray(sheet).save(a.out / "contact_sheet.png")
    (a.out / "core_boxes.json").write_text(json.dumps(report, indent=2) + "\n")
    bad = [r["core"] for r in report if not r["box_matches_core_pixels"]]
    print(f"{len(dropped)} cores with an empty mapped H&E window (no crop): {dropped or 'none'}")
    print(f"{len(report)} cores; box does not reproduce the core pixels for: {bad or 'none'}")


if __name__ == "__main__":
    main()
