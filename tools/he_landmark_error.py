#!/usr/bin/env python3
"""Error of the published registration maps at landmarks drawn by hand in QuPath, per stage; run by hand.

Draw point annotations at the same structures, with matching names (L1, L2, ...; a multi-point
annotation pairs by order as NAME.1, NAME.2, ...; every point named, no name twice), on two
published images:
  mIF: the image registered, preprocessing/dearray/{slide}_coreNNN.ome.tif on a TMA, else
       preprocessing/registration/{sample}.ome.tif (a _backsub image has the same pixels);
  H&E: he/{sample}.ome.tif, the native H&E (its scene, not the label or macro image).
Export each with File > Export objects as GeoJSON (full-resolution pixels, as exported).
REGISTRATION_ID_DIR is registration/{id}/ of the outdir: crop.json gives both pixel sizes and the
crop's origin in the native H&E, which the maps' H&E frame starts at. A core whose registration
did not finish has no maps; its placement comes from crop.json. The error is
|mif_to_he(mIF point) - H&E point| in µm.

Usage: he_landmark_error.py REGISTRATION_ID_DIR MIF.geojson HE.geojson
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from he_frames import STAGES, PointMap, affine_apply  # noqa: E402


def read_points(path, um: float, origin_px=(0, 0)) -> dict[str, tuple[float, float]]:
    """Named points (µm, he_frames convention) from a QuPath GeoJSON (FeatureCollection or feature list).

    origin_px (x, y) is the crop's top-left pixel in the annotated image; points become crop pixels first.
    """
    data = json.loads(Path(path).read_text())
    features = data["features"] if isinstance(data, dict) else data
    shift = 0.5 + np.asarray(origin_px, float)
    points = {}

    def add(key, xy):
        if key in points:
            sys.exit(
                f"{path}: two points are named {key}; name each landmark pair once, alike in both images"
            )
        # QuPath puts 0 at the top-left pixel's corner, he_frames at its centre: shift by half a pixel.
        points[key] = tuple((np.array(xy[:2], float) - shift) * um)

    for f in features:
        name, geometry = (f.get("properties") or {}).get("name"), f["geometry"]
        if geometry["type"] not in ("Point", "MultiPoint"):
            continue
        if not name:
            sys.exit(f"{path}: a point has no name; name each landmark pair alike in both images (L1, ...)")
        if geometry["type"] == "Point":
            add(name, geometry["coordinates"])
        else:
            for i, xy in enumerate(geometry["coordinates"], 1):
                add(f"{name}.{i}", xy)
    return points


def landmark_errors(maps_dir, mif_um_points: dict, he_um_points: dict, placement=None) -> list[dict]:
    """Per stage present (coarse to fine): landmarks used, median, p90 and max error in µm.

    placement (3 × 3, µm) stands in for maps/placement when missing (registration did not finish).
    """
    names = sorted(set(mif_um_points) & set(he_um_points))
    unpaired = sorted(set(mif_um_points) ^ set(he_um_points))
    if unpaired:
        print(f"unpaired, left out: {', '.join(map(str, unpaired))}", file=sys.stderr)
    p = np.array([mif_um_points[n] for n in names], float).reshape(-1, 2)
    q = np.array([he_um_points[n] for n in names], float).reshape(-1, 2)
    rows = []
    for stage in reversed(STAGES):
        json_file, npz_file = (Path(maps_dir) / stage / f"mif_to_he.{ext}" for ext in ("json", "npz"))
        if json_file.exists():
            mapped = affine_apply(np.array(json.loads(json_file.read_text())["matrix_um"]), p)
        elif stage == "placement" and placement is not None:
            mapped = affine_apply(np.asarray(placement, float), p)
        elif npz_file.exists():
            mapped = PointMap.load(npz_file)(p)
        else:
            continue
        error = np.linalg.norm(mapped - q, axis=1)
        error = error[np.isfinite(error)]  # outside the point map
        row = {"stage": stage, "n": len(error)}
        for key, pct in (("median_um", 50), ("p90_um", 90), ("max_um", 100)):
            row[key] = float(np.percentile(error, pct)) if len(error) else None
        rows.append(row)
    return rows


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3:
        sys.exit(__doc__)
    reg, mif, he = argv
    crop = json.loads((Path(reg) / "crop.json").read_text())
    rows = landmark_errors(
        Path(reg) / "registration" / "maps",
        read_points(mif, crop["mif_um"]),
        read_points(he, crop["he_um"], crop["he_origin_px"]),
        placement=crop["mif_core_to_he_crop_um"],
    )
    print("stage\tn\tmedian_um\tp90_um\tmax_um")
    for r in rows:
        cells = [r["stage"], r["n"], *(f"{v:.2f}" if v is not None else "NA" for v in list(r.values())[2:])]
        print("\t".join(map(str, cells)))


if __name__ == "__main__":
    main()
