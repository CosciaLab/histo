#!/usr/bin/env python3
"""Limit a TMA core's segmentation to its own region.

Writes `region_of_interest` as one (Multi)Polygon in image pixels, carrying the image's
transformations. sopa then clips patches to it and fills pixels outside with the channel
mean, so neighbouring cores in the crop are never segmented. With --use-tissue, sopa's
tissue ROI is moved to `region_of_interest_tissue` and the core's region is cut to it; a
rerun reads that copy, so it never intersects with its own previous output.
"""

from __future__ import annotations

import argparse
import json
import sys
from functools import reduce
from pathlib import Path

from virtues_stats import to_image_pixels

SEGMENTATION_ATTR = "cell_segmentation_image"  # sopa's SopaAttrs.CELL_SEGMENTATION
TISSUE_KEY = "region_of_interest"  # read by sopa's patching
TISSUE_COPY = "region_of_interest_tissue"  # sopa's tissue ROI, set aside before it is replaced
MARKER, CORE_SOURCE = "source", "core_region"  # marks the ROI this script wrote


def polygonal(geom):
    """Only the polygon parts: an intersection can add lines or points where edges touch."""
    from shapely.geometry import MultiPolygon, Polygon

    if isinstance(geom, Polygon | MultiPolygon):
        return geom
    parts = [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon | MultiPolygon)]
    polys = [p for g in parts for p in getattr(g, "geoms", [g])]
    return MultiPolygon(polys) if polys else Polygon()


def core_region(polygons, width, height):
    """The core's contours as one geometry, cut to the image; fragments are one ROI, not several.

    Contours are joined even-odd: a hole's contour cuts it out, so a core grown around
    another never covers it.
    """
    import shapely
    from shapely.geometry import Polygon, box

    # Pairwise, not symmetric_difference_all: deprecated in shapely 2.1 and may be redefined.
    merged = reduce(
        shapely.symmetric_difference, [shapely.make_valid(Polygon(p)) for p in polygons], Polygon()
    )
    return polygonal(shapely.make_valid(merged).intersection(box(0, 0, width, height)))


def source_image(sdata) -> str:
    """The segmentation image: sopa's attribute, else the one image that is not a projection."""
    source = sdata.attrs.get(SEGMENTATION_ATTR)
    if source is not None:
        return source
    candidates = [name for name in sdata.images if not name.endswith("_projected")]
    if len(candidates) != 1:
        sys.exit(f"[set_core_region] cannot tell the source image apart: {sorted(sdata.images)}")
    return candidates[0]


def _delete(sdata, key):
    del sdata[key]
    sdata.delete_element_from_disk(key)


def tissue_element(sdata, use_tissue: bool):
    """sopa's tissue ROI, or None; kept under its own key so a rerun never meets its own core ROI.

    An unmarked `region_of_interest` was written by tissue segmentation after our last run,
    so it is always the freshest and replaces any earlier copy.
    """
    import geopandas as gpd
    from spatialdata.models import ShapesModel
    from spatialdata.transformations import get_transformation

    roi = sdata.shapes.get(TISSUE_KEY)
    fresh = roi is not None and not (MARKER in roi.columns and (roi[MARKER] == CORE_SOURCE).all())
    if TISSUE_COPY in sdata.shapes and (fresh or not use_tissue):
        _delete(sdata, TISSUE_COPY)
    if not use_tissue:
        return None  # the caller overwrites an unmarked ROI
    if fresh:
        sdata[TISSUE_COPY] = ShapesModel.parse(
            gpd.GeoDataFrame(geometry=list(roi.geometry)),
            transformations=get_transformation(roi, get_all=True),
        )
        sdata.write_element(TISSUE_COPY)
    return sdata.shapes.get(TISSUE_COPY)


def set_core_region(sdata_path: Path, region_path: Path, use_tissue: bool = False):
    """Write the core's ROI into the store and return it."""
    import geopandas as gpd
    import shapely
    import spatialdata as sd
    from spatialdata.models import ShapesModel
    from spatialdata.transformations import get_transformation

    region = json.loads(Path(region_path).read_text())
    sdata = sd.read_zarr(sdata_path)
    source = source_image(sdata)
    image = sdata[source]
    if hasattr(image, "children"):  # multiscale: full resolution is scale0
        image = next(iter(image["scale0"].values()))
    height, width = image.shape[1:]

    name = f"core {region['core']} ({sdata_path})"
    if list(region["crop_hw"]) != [height, width]:
        sys.exit(
            f"[set_core_region] {name}: the image is {height}x{width} (h x w) but the region was mapped "
            f"into a {region['crop_hw'][0]}x{region['crop_hw'][1]} crop; is it another core's region?"
        )
    roi = core_region(region["polygons"], width, height)
    if roi.is_empty:
        sys.exit(f"[set_core_region] {name}: the core's region lies outside the {width}x{height} image")
    tissue = tissue_element(sdata, use_tissue)
    if tissue is not None:
        roi = polygonal(
            roi.intersection(shapely.make_valid(shapely.union_all(to_image_pixels(tissue, image))))
        )
        if roi.is_empty:
            sys.exit(
                f"[set_core_region] {name}: tissue segmentation found no tissue inside the core's "
                "region, so there is nothing to segment"
            )

    element = ShapesModel.parse(
        gpd.GeoDataFrame({MARKER: [CORE_SOURCE]}, geometry=[roi]),
        transformations=get_transformation(image, get_all=True),
    )
    if TISSUE_KEY in sdata.shapes:
        _delete(sdata, TISSUE_KEY)
    sdata[TISSUE_KEY] = element
    sdata.write_element(TISSUE_KEY)

    x0, y0, x1, y1 = roi.bounds
    print(
        f"[set_core_region] {name} -> {TISSUE_KEY} on '{source}'"
        f"{f', within {TISSUE_COPY}' if tissue is not None else ''}, "
        f"area {roi.area:.0f} px, bounds x {x0:.0f}-{x1:.0f}, y {y0:.0f}-{y1:.0f} of {width}x{height}"
    )
    return roi


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sdata", required=True, type=Path, help="SpatialData .zarr store of one core")
    ap.add_argument("--region", required=True, type=Path, help="CORE_REGIONS {core}_region.json")
    ap.add_argument(
        "--use-tissue",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="cut the region to sopa's tissue ROI; off deletes any stale tissue ROI",
    )
    args = ap.parse_args(argv)
    set_core_region(args.sdata, args.region, args.use_tissue)
    return 0


if __name__ == "__main__":
    sys.exit(main())
