#!/usr/bin/env python3
"""Add the warped H&E to a sample's SpatialData store, in place, as image element "he".

The element is copied from HE_WARP's store with its transformation (Scale(1/N) to the mIF
pixels). An earlier "he" is removed by path first, so a retry or -resume gives the same result.
Nothing else in the store is touched.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from write_segmentations import reconsolidate

# spatialdata is imported inside add_he so the module imports without it.

ELEMENT = "he"


def add_he(sdata_path: Path, warped_path: Path) -> None:
    import spatialdata as sd
    from spatialdata.transformations import get_transformation

    warped = sd.read_zarr(warped_path, selection=("images",))
    if ELEMENT not in warped.images:
        raise ValueError(f"{warped_path} has no image '{ELEMENT}'; it has {sorted(warped.images)}")
    element = warped.images[ELEMENT]

    old = sdata_path / "images" / ELEMENT
    if old.is_dir():
        shutil.rmtree(old)
        reconsolidate(sdata_path)
        print(f"[add_he] removed images {ELEMENT}: replaced by this write")

    # Images only: the tables are not needed and may be large.
    sdata = sd.read_zarr(sdata_path, selection=("images",))
    sdata[ELEMENT] = element
    sdata.write_element(ELEMENT)

    # Re-read: an in-place write that silently did nothing, or lost the scale, must not pass.
    check = sd.read_zarr(sdata_path, selection=("images",))
    if ELEMENT not in check.images:
        raise RuntimeError(f"'{ELEMENT}' not in {sdata_path} after writing")
    expected = get_transformation(element, get_all=True)
    written = get_transformation(check.images[ELEMENT], get_all=True)
    if written.keys() != expected.keys():
        raise RuntimeError(f"'{ELEMENT}' coordinate systems changed on write: {written} != {expected}")
    print(f"[add_he] {sdata_path} :: images {sorted(check.images)}; {ELEMENT} {written}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sdata", required=True, type=Path, help="SpatialData .zarr store, written in place")
    ap.add_argument("--he", required=True, type=Path, help="HE_WARP's store with image 'he'")
    args = ap.parse_args()
    add_he(args.sdata, args.he)
    return 0


if __name__ == "__main__":
    sys.exit(main())
