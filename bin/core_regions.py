#!/usr/bin/env python3
"""Grow Coreograph's watershed core labels into disjoint regions, one per core.

Growth uses scipy, not skimage.segmentation.expand_labels, because this runs in the
Coreograph image too, whose scikit-image version is unknown.

As a script (CORE_REGIONS), one call per slide: map each core's region into its crop's
pixels, flag cores whose crop cuts the detected core, and draw an overlay.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import tifffile
import zarr
from scipy import ndimage
from skimage.measure import find_contours

# Crop file sides may differ from the computed crop by this much (rounding).
CROP_TOL_PX = 2


def grow_labels(labels: np.ndarray, distance: float) -> np.ndarray:
    """Each background pixel within `distance` of a label takes the nearest label.

    Same as skimage's expand_labels: one label image in, one out, so regions never overlap.
    """
    dist, (iy, ix) = ndimage.distance_transform_edt(labels == 0, return_indices=True)
    grown = labels[iy, ix]
    grown[dist > distance] = 0
    return grown


def half_extents(labels: np.ndarray, grown: np.ndarray) -> np.ndarray:
    """Per label 1..N: largest distance from the label's centroid to its grown bounding box."""
    n = int(labels.max())
    if n == 0:
        return np.zeros(0)
    centroids = ndimage.center_of_mass(labels > 0, labels, range(1, n + 1))
    out = np.empty(n)
    for i, ((cy, cx), box) in enumerate(
        zip(centroids, ndimage.find_objects(grown, max_label=n), strict=True)
    ):
        ys, xs = box
        out[i] = max(cy - ys.start, ys.stop - cy, cx - xs.start, xs.stop - cx)
    return out


def crop_needed_px(labels: np.ndarray, distance: float) -> float:
    """Crop side that holds 95% of grown regions whole, centred on their core."""
    extents = half_extents(labels, grow_labels(labels, distance))
    return float(2 * np.percentile(extents, 95)) if extents.size else 0.0


def background_level(shapes: list[tuple[int, int]], label_hw: tuple[int, int]) -> int | None:
    """Smallest pyramid level at least the label image's size; None if only level 0 exists.

    Falls back to the smallest level when only level 0 fits, so the full-res plane is never read.
    """
    if len(shapes) == 1:
        return None
    fits = [i for i, (h, w) in enumerate(shapes) if i > 0 and h >= label_hw[0] and w >= label_hw[1]]
    return fits[-1] if fits else len(shapes) - 1


def read_background(path: Path, channel: int, label_hw: tuple[int, int], k: int) -> np.ndarray:
    """One channel of the slide, near the label image's size, read lazily."""
    with tifffile.TiffFile(path) as tif:
        levels = tif.series[0].levels
        i = background_level([lv.shape[-2:] for lv in levels], label_hw)
        if i is not None:
            z = zarr.open(tif.series[0].aszarr(level=i), mode="r")
            return np.asarray(z[channel] if z.ndim == 3 else z[:])
    # Lazy import: coreograph_detect imports this module.
    from coreograph_detect import read_downsampled

    return read_downsampled(path, channel, k)


def image_hw(path: Path) -> tuple[int, int]:
    """(height, width) of the first page; skips the OME series parse, slow on network shares."""
    with tifffile.TiffFile(path) as tif:
        page = tif.pages.first
        return int(page.imagelength), int(page.imagewidth)


def coreograph_crop(c: float, d: int, n: int) -> tuple[int, int]:
    """(origin, length) of Coreograph's crop on one axis of n px; the far edge comes from the
    unclamped near edge (UNetCoreograph.py 2.4.6 L1121-1132)."""
    lo = round(c - d / 2)
    origin = max(0, lo)
    return origin, min(lo + d, n) - origin


def other_cores_in_cropbox(
    centroids: np.ndarray, origins: list[list[int]], crop_hws: list[list[int]]
) -> list[list[int]]:
    """Per core, the 1-based numbers of other cores whose (y, x) centroid lies in its crop."""
    c = np.asarray(centroids, float)
    out = []
    for i, (o, hw) in enumerate(zip(origins, crop_hws, strict=True)):
        lo, hi = np.asarray(o), np.asarray(o) + np.asarray(hw)
        inside = np.all((c >= lo) & (c < hi), axis=1)
        out.append([int(j) + 1 for j in np.flatnonzero(inside) if j != i])
    return out


def crop_size_px(centroids: np.ndarray, shapes: list[tuple[int, int]], slide_hw: tuple[int, int]) -> int:
    """Coreograph's crop side, solved from the crop files rather than read off the largest one.

    A side within the slide is the crop size d; one cut at the near edge is c + d/2, at the
    far edge n - c + d/2. Every crop can be cut (a small slide, few cores), so each side
    proposes all three. The d that reproduces most sides within CROP_TOL_PX wins, then the
    smallest total error, then the larger d.
    """
    sides = [
        (float(c[a]), hw[a], slide_hw[a]) for c, hw in zip(centroids, shapes, strict=True) for a in (0, 1)
    ]
    candidates = {round(v) for c, f, n in sides for v in (f, 2 * (f - c), 2 * (f - n + c)) if v > 0}

    def errors(d: int) -> list[int]:
        return [abs(coreograph_crop(c, d, n)[1] - f) for c, f, n in sides]

    def score(d: int) -> tuple[int, int, int]:
        e = errors(d)
        # Counting matches, not the worst error, keeps one bad file from pulling d off the rest.
        return -sum(x <= CROP_TOL_PX for x in e), sum(e), -d

    return min(candidates, key=score)


def to_full_res(rc: np.ndarray, s: int) -> np.ndarray:
    """Label (row, col) to full-res pixels: Coreograph downsamples by nearest, so label i is pixel i*s."""
    return np.asarray(rc) * s


def outlines(mask: np.ndarray, offset: tuple[int, int]) -> list[np.ndarray]:
    """Contours of a boolean mask as (row, col) in label pixels, pixel edges at i +/- 0.5."""
    return [c - 1 + np.array(offset) for c in find_contours(np.pad(mask, 1).astype(float), 0.5)]


def region_polygons(grown: np.ndarray, i: int, s: int, origin) -> list[list[list[float]]]:
    """Region i's contours as [x, y] in its crop's full-res pixels; holes are contours too."""
    ys, xs = ndimage.find_objects(grown, max_label=i)[i - 1]
    return [
        [[float(x), float(y)] for y, x in to_full_res(line, s) - np.array(origin)]
        for line in outlines(grown[ys, xs] == i, (ys.start, xs.start))
    ]


def core_number(path: Path) -> int:
    m = re.search(r"_core(\d+)\.", path.name)
    if m is None:
        sys.exit(f"{path.name}: core file names must contain _core<N>. (e.g. slide_core001.ome.tif)")
    return int(m.group(1))


def write_overlay(path, bg, slide_hw, labels, grown, scale, centroids, cores, title):
    """Slide channel with label (red) and region (cyan) outlines, crop boxes (yellow), numbers."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    h, w = slide_hw
    px = 1024 / max(h, w)
    fig = plt.figure(figsize=(w * px / 100, h * px / 100), dpi=100)
    ax = fig.add_axes((0, 0, 1, 1))
    tissue = bg[bg > 0]
    lo, hi = np.percentile(tissue, [1, 99.5]) if tissue.size else (0.0, 1.0)
    shown = np.clip((bg - lo) / (hi - lo), 0, 1) if hi > lo else (bg > 0).astype(float)
    # Pyramid levels are floor(full / 2^j), so scale by the power of 2, not to the slide's size.
    # Drawn in the labels' frame (pixel i centred on i*f); for averaged levels the error is f/2.
    f = 2 ** round(math.log2(w / bg.shape[1]))
    extent = (-f / 2, (bg.shape[1] - 0.5) * f, (bg.shape[0] - 0.5) * f, -f / 2)
    ax.imshow(shown, cmap="gray", extent=extent, interpolation="nearest")
    boxes = ndimage.find_objects(grown)
    for c in cores:
        n = c["core"]
        ys, xs = boxes[n - 1]
        offset = (ys.start, xs.start)
        for mask, colour in ((labels[ys, xs] == n, "red"), (grown[ys, xs] == n, "cyan")):
            for line in outlines(mask, offset):
                y, x = to_full_res(line, scale).T
                ax.plot(x, y, color=colour, lw=0.8)
        (oy, ox), (ch, cw) = c["origin_yx"], c["crop_hw"]
        ax.add_patch(Rectangle((ox, oy), cw, ch, fill=False, edgecolor="yellow", lw=0.8))
        cy, cx = centroids[n - 1]
        ax.text(cx, cy, str(n), color="lime", ha="center", va="center", fontsize=8)
    ax.text(5, 5, title, color="white", va="top", fontsize=9, backgroundcolor="black")
    ax.set_xlim(0, w)
    ax.set_ylim(h, 0)
    ax.axis("off")
    fig.savefig(path, dpi=100)
    plt.close(fig)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Map each core's region into its Coreograph crop.")
    parser.add_argument("--labels", type=Path, required=True, help="Core labels at 1/2^k")
    parser.add_argument("--centroids", type=Path, required=True, help="Coreograph centroidsY-X.txt")
    parser.add_argument("--slide", type=Path, required=True, help="Stitched OME-TIFF Coreograph cut")
    parser.add_argument("--cores", type=Path, nargs="+", required=True, help="*_core<N>.* crops")
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--channel", type=int, default=0, help="Overlay background channel")
    args = parser.parse_args(argv)
    p = args.prefix

    # The label image is the downsampled detection (KB-MB), so a whole read is fine.
    with tifffile.TiffFile(args.labels) as tif:
        labels = tif.asarray()
    centroids = np.loadtxt(args.centroids, ndmin=2).reshape(-1, 2)
    slide_hw = image_hw(args.slide)

    s = 2 ** round(math.log2(slide_hw[1] / labels.shape[1]))
    if abs(slide_hw[1] / s - labels.shape[1]) > 1:
        sys.exit(
            f"{p}: slide width {slide_hw[1]} is not a power of 2 times the label width {labels.shape[1]}"
        )
    if labels.dtype == np.uint8 and len(centroids) > 255:
        sys.exit(f"{p}: {len(centroids)} cores in a uint8 label image; labels above 255 have wrapped")

    cores = {core_number(f): f for f in args.cores}
    label_ids = np.unique(labels)
    label_ids = label_ids[label_ids > 0].tolist()
    n = len(centroids)
    if not (label_ids == sorted(core_number(f) for f in args.cores) == list(range(1, n + 1))):
        sys.exit(
            f"{p}: {len(label_ids)} labels, {n} centroid rows and {len(args.cores)} core files; "
            "expected the same cores 1..N in each"
        )

    areas = np.bincount(labels.ravel())[1 : n + 1]
    diameter = float(np.median(2 * np.sqrt(areas / np.pi)))
    # Labels come from the sweep, centroids and crops from COREOGRAPH: equal counts can still pair wrong.
    label_yx = to_full_res(ndimage.center_of_mass(labels > 0, labels, range(1, n + 1)), s)
    dist = np.hypot(*(label_yx - centroids).T)
    bad = np.flatnonzero(dist > diameter * s / 4)
    if bad.size:
        sys.exit(
            f"{p}: sweep labels and Coreograph's cores do not match (different channel or Coreograph "
            "version?). Label centroid to Coreograph centroid, limit "
            f"{diameter * s / 4:.0f} px: " + ", ".join(f"core {i + 1} {dist[i]:.0f} px" for i in bad[:3])
        )
    grown = grow_labels(labels, 0.5 * diameter)

    shapes = {i: image_hw(f) for i, f in cores.items()}
    d = crop_size_px(centroids, [shapes[i] for i in range(1, n + 1)], slide_hw)
    label_boxes = ndimage.find_objects(labels)
    results, mismatched = [], []
    for i in range(1, n + 1):
        c = centroids[i - 1]
        crop_y, crop_x = (coreograph_crop(float(c[a]), d, slide_hw[a]) for a in (0, 1))
        origin, expected = [crop_y[0], crop_x[0]], [crop_y[1], crop_x[1]]
        crop_hw = list(shapes[i])
        if any(abs(e - a) > CROP_TOL_PX for e, a in zip(expected, crop_hw, strict=True)):
            mismatched.append(f"core {i}: file {crop_hw}, expected {expected}")
        # Label pixel i covers full-res [i*s - s/2, i*s + s/2), cut to the slide.
        box = label_boxes[i - 1]
        lo_px = [max(0, box[a].start * s - s / 2) for a in (0, 1)]
        hi_px = [min(slide_hw[a], box[a].stop * s - s / 2) for a in (0, 1)]
        clipped = any(lo_px[a] < origin[a] or hi_px[a] > origin[a] + crop_hw[a] for a in (0, 1))
        # No overlap check: one label image, joined even-odd by SET_CORE_REGION, cannot overlap.
        polygons = region_polygons(grown, i, s, origin)
        results.append(
            {"core": i, "origin_yx": origin, "crop_hw": crop_hw, "clipped": clipped, "polygons": polygons}
        )
    if mismatched:
        sys.exit(
            f"{p}: core files do not match the crops computed from the centroids, so Coreograph's "
            "crop rule may have changed:\n  " + "\n  ".join(mismatched)
        )

    others = other_cores_in_cropbox(
        centroids, [r["origin_yx"] for r in results], [r["crop_hw"] for r in results]
    )
    for r, o in zip(results, others, strict=True):
        r["other_cores_in_crop"] = o
    for r in results:
        # The core id rule of preprocess_images/main.nf, so slide ids may contain dots.
        stem = re.sub(r"(?i)\.(ome\.)?tiff?$", "", cores[r["core"]].name)
        Path(f"{stem}_region.json").write_text(json.dumps(r) + "\n")
    clipped = [r["core"] for r in results if r["clipped"]]
    summary = {
        "scale": s,
        "crop_px": d,
        "median_diameter_px": diameter * s,
        "n_cores": n,
        "clipped": clipped,
        "with_other_cores": [r["core"] for r in results if r["other_cores_in_crop"]],
    }
    Path(f"{p}_core_regions.json").write_text(json.dumps(summary, indent=2) + "\n")
    if clipped:
        print(
            f"WARNING {p}: cores {clipped} are clipped by their crop; cells at their edges are lost",
            file=sys.stderr,
        )

    k = round(math.log2(s))
    bg = read_background(args.slide, args.channel, labels.shape, k)
    title = f"{p}: {n} cores, crop {d} px, {len(clipped)} clipped"
    write_overlay(f"{p}_core_regions.png", bg, slide_hw, labels, grown, s, centroids, results, title)


if __name__ == "__main__":
    main()
