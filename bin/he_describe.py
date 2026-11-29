#!/usr/bin/env python3
# Adapted from Levente's valis_pipeline (scripts/prepare.py), commit 6df4c18.
"""Describe a converted H&E OME-TIFF: pixel size, size, pyramid levels and source metadata.

Writes he_frame.json, read by every later H&E step. Exits with a message for anything that is
not a single-scene RGB uint8 brightfield image with a square, positive pixel size.
"""

import argparse
import gzip
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import tifffile

# OME's default unit is µm; both micro signs appear in the wild.
UM_PER_UNIT = {"µm": 1.0, "μm": 1.0, "um": 1.0, "micrometer": 1.0, "nm": 1e-3, "mm": 1e3}


def _local(tag: str) -> str:
    """Element name without its XML namespace."""
    return tag.rsplit("}", 1)[-1]


def _first(root: ET.Element, name: str) -> ET.Element | None:
    return next((e for e in root.iter() if _local(e.tag) == name), None)


def _pixel_size_um(pixels: ET.Element, axis: str, name: str) -> float:
    value = pixels.get(f"PhysicalSize{axis}")
    if value is None:
        raise SystemExit(f"{name}: no pixel size (PhysicalSize{axis}) in the OME-XML")
    unit = pixels.get(f"PhysicalSize{axis}Unit", "µm")
    if unit not in UM_PER_UNIT:
        raise SystemExit(f"{name}: unknown pixel size unit {unit!r} for PhysicalSize{axis}")
    um = float(value) * UM_PER_UNIT[unit]
    if not um > 0:
        raise SystemExit(f"{name}: pixel size must be positive, got PhysicalSize{axis}={value} {unit}")
    return um


def describe_tiff(path) -> dict:
    """Frame of an OME-TIFF: um_per_px, width_px, height_px, series and levels ([width, height])."""
    path = Path(path)
    name = path.name
    with tifffile.TiffFile(path) as tif:
        if len(tif.series) != 1:
            raise SystemExit(
                f"{name} has {len(tif.series)} scenes; only single-scene .czi files are supported"
            )
        series = tif.series[0]
        axes, shape, dtype = series.axes, series.shape, series.dtype
        if not (axes == "YXS" and shape[-1] == 3 and dtype == "uint8"):
            raise SystemExit(
                f"{name}: expected an RGB uint8 brightfield image (axes YXS, 3 samples), "
                f"got axes {axes}, shape {shape}, dtype {dtype}"
            )
        levels = [[int(lv.shape[1]), int(lv.shape[0])] for lv in series.levels]
        ome = tif.ome_metadata
    pixels = _first(ET.fromstring(ome), "Pixels") if ome else None  # noqa: S314 (our own OME-XML)
    if pixels is None:
        raise SystemExit(f"{name}: no OME-XML Pixels element, so no pixel size")
    um_x = _pixel_size_um(pixels, "X", name)
    um_y = _pixel_size_um(pixels, "Y", name)
    if not math.isclose(um_x, um_y, rel_tol=1e-6):
        raise SystemExit(f"{name}: pixels must be square, got {um_x} × {um_y} µm")
    return {
        "um_per_px": um_x,
        "width_px": levels[0][0],
        "height_px": levels[0][1],
        "series": 1,
        "levels": levels,
    }


def read_showinf(path) -> dict:
    """pixel_type and compression of the source image, from showinf's OME-XML (gzipped or not).

    compression is the first original-metadata value whose key contains "compression", else None.
    """
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    root = ET.fromstring(raw)  # noqa: S314 (our own showinf output)
    pixels = _first(root, "Pixels")
    compression = None
    for om in (e for e in root.iter() if _local(e.tag) == "OriginalMetadata"):
        key = next((c.text or "" for c in om if _local(c.tag) == "Key"), "")
        if "compression" in key.lower():
            compression = next((c.text for c in om if _local(c.tag) == "Value"), None)
            break
    return {"pixel_type": pixels.get("Type") if pixels is not None else None, "compression": compression}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--image", required=True, help="converted H&E OME-TIFF")
    p.add_argument("--showinf", required=True, help="showinf OME-XML of the source file (.xml or .xml.gz)")
    p.add_argument("--out", default="he_frame.json")
    args = p.parse_args(argv)
    frame = describe_tiff(args.image) | read_showinf(args.showinf)
    Path(args.out).write_text(json.dumps(frame, indent=2) + "\n")


if __name__ == "__main__":
    main()
