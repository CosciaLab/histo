#!/usr/bin/env python3
"""Error of the published registration maps at landmarks drawn by hand in QuPath, per stage; run by hand.

Draw point annotations at the same structures in the published mIF core and the published
he_crop.ome.tif, with matching names (L1, L2, ...; a multi-point annotation pairs by order as
NAME.1, NAME.2, ...). Export each image's annotations with File > Export objects as GeoJSON
(coordinates in full-resolution pixels). The points must be QuPath pixel coordinates of the
published images, as exported; the error is |mif_to_he(mIF point) - H&E point| in µm.

Usage: he_landmark_error.py REGISTRATION_DIR MIF.geojson MIF_UM HE.geojson HE_UM
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from he_frames import STAGES, PointMap, affine_apply  # noqa: E402


def read_points(path, um: float) -> dict[str, tuple[float, float]]:
    """Named points (µm, he_frames convention) from a QuPath GeoJSON export: a FeatureCollection or a list of features."""
    data = json.loads(Path(path).read_text())
    features = data["features"] if isinstance(data, dict) else data
    points = {}
    # QuPath puts 0 at the top-left pixel's corner, he_frames at its centre: shift by half a pixel.
    for f in features:
        name, geometry = f.get("properties", {}).get("name"), f["geometry"]
        if geometry["type"] == "Point":
            points[name] = tuple((np.array(geometry["coordinates"][:2], float) - 0.5) * um)
        elif geometry["type"] == "MultiPoint":
            for i, xy in enumerate(geometry["coordinates"], 1):
                points[f"{name}.{i}"] = tuple((np.array(xy[:2], float) - 0.5) * um)
    return points


def landmark_errors(maps_dir, mif_um_points: dict, he_um_points: dict) -> list[dict]:
    """Per stage present (coarse to fine): landmarks used, median, p90 and max error in µm."""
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
    if len(argv) != 5:
        sys.exit(__doc__)
    reg, mif, mif_um, he, he_um = argv
    rows = landmark_errors(Path(reg) / "maps", read_points(mif, float(mif_um)), read_points(he, float(he_um)))
    print("stage\tn\tmedian_um\tp90_um\tmax_um")
    for r in rows:
        cells = [r["stage"], r["n"], *(f"{v:.2f}" if v is not None else "NA" for v in list(r.values())[2:])]
        print("\t".join(map(str, cells)))


if __name__ == "__main__":
    main()
