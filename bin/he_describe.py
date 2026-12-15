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
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import tifffile

# OME's default unit is µm; both micro signs appear in the wild.
UM_PER_UNIT = {"µm": 1.0, "μm": 1.0, "um": 1.0, "micrometer": 1.0, "nm": 1e-3, "mm": 1e3}
# Bio-Formats Image names for slide attachments, lower-cased; any other Image is a scene.
ATTACHMENTS = {"label image", "macro image", "thumbnail image", "thumbnail"}
# CZI original metadata, e.g. "Information|Image|OriginalCompressionMethod #1".
COMPRESSION_KEY = re.compile(r"(^|\|)OriginalCompressionMethod( #\d+)?$")


def _local(tag: str) -> str:
    """Element name without its XML namespace."""
    return tag.rsplit("}", 1)[-1]


def _all(root: ET.Element, name: str) -> list[ET.Element]:
    return [e for e in root.iter() if _local(e.tag) == name]


def _first(root: ET.Element, name: str) -> ET.Element | None:
    return next(iter(_all(root, name)), None)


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


def describe_tiff(path, series_index: int = 0) -> dict:
    """Frame of one OME-TIFF series: um_per_px, width_px, height_px and levels ([width, height])."""
    path = Path(path)
    name = path.name
    with tifffile.TiffFile(path) as tif:
        if not 0 <= series_index < len(tif.series):
            raise SystemExit(f"{name}: no series {series_index}; it has {len(tif.series)}")
        series = tif.series[series_index]
        axes, shape, dtype = series.axes, series.shape, series.dtype
        # Interleaved (YXS) or planar (SYX) RGB.
        if not (axes in ("YXS", "SYX") and shape[axes.index("S")] == 3 and dtype == "uint8"):
            raise SystemExit(
                f"{name}: expected an RGB uint8 brightfield image (axes YXS or SYX, 3 samples), "
                f"got axes {axes}, shape {shape}, dtype {dtype}"
            )
        x, y = axes.index("X"), axes.index("Y")
        levels = [[int(lv.shape[x]), int(lv.shape[y])] for lv in series.levels]
        ome = tif.ome_metadata
    images = _all(ET.fromstring(ome), "Image") if ome else []  # noqa: S314 (our own OME-XML)
    pixels = _first(images[series_index], "Pixels") if series_index < len(images) else None
    if pixels is None:
        raise SystemExit(f"{name}: no OME-XML Pixels element for series {series_index}, so no pixel size")
    um_x = _pixel_size_um(pixels, "X", name)
    um_y = _pixel_size_um(pixels, "Y", name)
    if not math.isclose(um_x, um_y, rel_tol=1e-6):
        raise SystemExit(f"{name}: pixels must be square, got {um_x} × {um_y} µm")
    return {"um_per_px": um_x, "width_px": levels[0][0], "height_px": levels[0][1], "levels": levels}


def read_showinf(path) -> dict:
    """Scene count, scene index, pixel_type and compression, from showinf's OME-XML (gzipped or not).

    series_index is the scene's position among all Bio-Formats series; it indexes the OME-TIFF
    because bioformats2raw and raw2ometiff keep every series in order (unverified on a real CZI).
    compression is the OriginalCompressionMethod original-metadata value, else None.
    scene_size_px ([width, height]) is for checking the series; main drops it from the frame.
    """
    path = Path(path)
    name = path.name.removesuffix(".gz").removesuffix(".xml")
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    root = ET.fromstring(raw)  # noqa: S314 (our own showinf output)
    images = _all(root, "Image")
    scenes = [i for i, im in enumerate(images) if (im.get("Name") or "").strip().lower() not in ATTACHMENTS]
    if len(scenes) != 1:
        # The names show what was counted, so a wrong guess in ATTACHMENTS is obvious.
        names = ", ".join(images[i].get("Name") or images[i].get("ID", "?") for i in scenes)
        raise SystemExit(
            f"{name} has {len(scenes)} scenes; only single-scene .czi files are supported ({names})"
        )
    pixels = _first(images[scenes[0]], "Pixels")
    if pixels is None:
        raise SystemExit(f"{name}: no Pixels element for the scene in the showinf OME-XML")
    compression = None
    for om in _all(root, "OriginalMetadata"):
        key = next((c.text or "" for c in om if _local(c.tag) == "Key"), "")
        if COMPRESSION_KEY.search(key):
            compression = next((c.text for c in om if _local(c.tag) == "Value"), None)
            break
    return {
        "series": 1,
        "series_index": scenes[0],
        "scene_size_px": [int(pixels.get("SizeX", 0)), int(pixels.get("SizeY", 0))],
        "pixel_type": pixels.get("Type"),
        "compression": compression,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--image", required=True, help="converted H&E OME-TIFF")
    p.add_argument("--showinf", required=True, help="showinf OME-XML of the source file (.xml or .xml.gz)")
    p.add_argument("--out", default="he_frame.json")
    args = p.parse_args(argv)
    source = read_showinf(args.showinf)
    frame = describe_tiff(args.image, source["series_index"])
    # Guards the series-order assumption: a label or macro image is RGB uint8 too.
    scene = source.pop("scene_size_px")
    if scene != [frame["width_px"], frame["height_px"]]:
        raise SystemExit(
            f"{Path(args.image).name}: series {source['series_index']} is "
            f"{frame['width_px']} × {frame['height_px']} px, but the scene in {Path(args.showinf).name} "
            f"is {scene[0]} × {scene[1]} px; the OME-TIFF series order does not match the source"
        )
    frame |= source
    Path(args.out).write_text(json.dumps(frame, indent=2) + "\n")


if __name__ == "__main__":
    main()
