#!/usr/bin/env python3
"""Compare two OME-TIFFs of one CZI: metadata, differing-pixel fraction, 4 side-by-side crops.

Usage: compare_czi.py A.ome.tif B.ome.tif --out DIR [--crop 512]
The crops sit where A and B differ most, shown at 100% as A | B.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import tifffile
import zarr
from PIL import Image

STRIP = 1024  # rows read at a time, so a whole slide never sits in memory


def open_level0(path):
    """(zarr array, axes string, series count, pixel size um or None) of the first series."""
    tif = tifffile.TiffFile(path)
    series = tif.series[0]
    um = None
    if tif.ome_metadata:
        pixels = tifffile.xml2dict(tif.ome_metadata).get("OME", {}).get("Image", {})
        pixels = (pixels[0] if isinstance(pixels, list) else pixels).get("Pixels", {})
        um = pixels.get("PhysicalSizeX")
    return zarr.open(series.aszarr(level=0), mode="r"), series.axes, len(tif.series), um


def yxc(z, axes, y0, y1, x0=0, x1=None):
    """Rows y0:y1 (and columns x0:x1) as (y, x, rest), whatever the axis order."""
    y, x = axes.index("Y"), axes.index("X")
    sl = [slice(None)] * len(axes)
    sl[y], sl[x] = slice(y0, y1), slice(x0, x1)
    a = np.moveaxis(np.asarray(z[tuple(sl)]), (y, x), (0, 1))
    return a.reshape(a.shape[0], a.shape[1], -1)


def to_rgb8(t):
    """(y, x, c) to uint8 RGB: first 3 channels, or the first one as grey; 8-bit data as is."""
    t = t[:, :, :3] if t.shape[2] >= 3 else np.repeat(t[:, :, :1], 3, axis=2)
    if t.dtype == np.uint8:
        return t
    hi = max(float(t.max()), 1.0)
    return (t.astype(np.float32) / hi * 255).astype(np.uint8)


def compare(a_path, b_path, out, crop=512):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    za, axa, na, uma = open_level0(a_path)
    zb, axb, nb, umb = open_level0(b_path)
    ha, wa = za.shape[axa.index("Y")], za.shape[axa.index("X")]
    hb, wb = zb.shape[axb.index("Y")], zb.shape[axb.index("X")]
    h, w = min(ha, hb), min(wa, wb)
    n_blocks_x = -(-w // crop)
    block_diff = {}
    differing = 0
    for y0 in range(0, h, STRIP):
        y1 = min(y0 + STRIP, h)
        d = (yxc(za, axa, y0, y1, 0, w) != yxc(zb, axb, y0, y1, 0, w)).any(axis=2)
        differing += int(d.sum())
        for by in range(y0 // crop, -(-y1 // crop)):
            ys = slice(max(by * crop, y0) - y0, min((by + 1) * crop, y1) - y0)
            for bx in range(n_blocks_x):
                block_diff[(by, bx)] = block_diff.get((by, bx), 0) + int(
                    d[ys, bx * crop : (bx + 1) * crop].sum()
                )
    info = {
        "A": {"shape": list(za.shape), "axes": axa, "dtype": str(za.dtype), "series": na, "pixel_um": uma},
        "B": {"shape": list(zb.shape), "axes": axb, "dtype": str(zb.dtype), "series": nb, "pixel_um": umb},
        "compared_window_yx": [h, w],
        "differing_pixel_fraction": differing / (h * w),
        "crops": [],
    }
    # Blocks with the most differing pixels; ties keep raster order.
    worst = sorted(block_diff, key=lambda k: -block_diff[k])[:4]
    for i, (by, bx) in enumerate(worst):
        y0, x0 = by * crop, bx * crop
        pair = [
            to_rgb8(yxc(z, ax, y0, min(y0 + crop, h), x0, min(x0 + crop, w)))
            for z, ax in ((za, axa), (zb, axb))
        ]
        name = f"seam{i + 1}_y{y0}_x{x0}.png"
        Image.fromarray(np.concatenate(pair, axis=1)).save(out / name)
        info["crops"].append({"file": name, "y": y0, "x": x0, "differing_px": block_diff[(by, bx)]})
    (out / "compare.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--crop", type=int, default=512)
    args = p.parse_args()
    print(json.dumps(compare(args.a, args.b, args.out, args.crop), indent=2))
