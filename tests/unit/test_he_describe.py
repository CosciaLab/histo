"""Tests for he_describe.py: the frame of a converted H&E OME-TIFF."""

import gzip
import json

import numpy as np
import pytest
import tifffile
from he_describe import describe_tiff, main, read_showinf

SHOWINF = """<?xml version="1.0" encoding="UTF-8"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">
  <Image ID="Image:0"><Pixels ID="Pixels:0" Type="uint8" SizeX="64" SizeY="48" SizeC="3"/></Image>
  <StructuredAnnotations>
    <XMLAnnotation ID="Annotation:0" Namespace="openmicroscopy.org/OriginalMetadata">
      <Value><OriginalMetadata><Key>Information|Image|OriginalCompressionMethod</Key>
      <Value>JpgXr</Value></OriginalMetadata></Value>
    </XMLAnnotation>
  </StructuredAnnotations>
</OME>
"""


def write_rgb_pyramid(path, um=0.22, unit="µm"):
    """A 2-level RGB OME-TIFF, 48 × 64 px, the second level in a SubIFD."""
    rgb = np.random.default_rng(0).integers(0, 255, (48, 64, 3), dtype=np.uint8)
    meta = {"axes": "YXS"}
    if um is not None:
        meta |= {"PhysicalSizeX": um, "PhysicalSizeY": um}
        meta |= {"PhysicalSizeXUnit": unit, "PhysicalSizeYUnit": unit}
    with tifffile.TiffWriter(path, ome=True) as tif:
        tif.write(rgb, photometric="rgb", subifds=1, metadata=meta)
        tif.write(rgb[::2, ::2], photometric="rgb", subfiletype=1)
    return path


def test_describe_rgb_pyramid(tmp_path):
    frame = describe_tiff(write_rgb_pyramid(tmp_path / "he.ome.tif"))
    assert frame["um_per_px"] == pytest.approx(0.22)
    assert (frame["width_px"], frame["height_px"]) == (64, 48)
    assert frame["series"] == 1
    assert frame["levels"] == [[64, 48], [32, 24]]


def test_describe_nm_unit(tmp_path):
    frame = describe_tiff(write_rgb_pyramid(tmp_path / "he.ome.tif", um=220, unit="nm"))
    assert frame["um_per_px"] == pytest.approx(0.22)


def test_refuses_two_series(tmp_path):
    path = tmp_path / "two.ome.tif"
    rgb = np.zeros((16, 16, 3), np.uint8)
    meta = {"axes": "YXS", "PhysicalSizeX": 0.22, "PhysicalSizeY": 0.22}
    with tifffile.TiffWriter(path, ome=True) as tif:
        tif.write(rgb, photometric="rgb", metadata=meta)
        tif.write(rgb, photometric="rgb", metadata=meta)
    with pytest.raises(SystemExit, match="has 2 scenes; only single-scene .czi files are supported"):
        describe_tiff(path)


def test_refuses_missing_pixel_size(tmp_path):
    with pytest.raises(SystemExit, match="pixel size"):
        describe_tiff(write_rgb_pyramid(tmp_path / "he.ome.tif", um=None))


def test_refuses_non_square_pixels(tmp_path):
    path = tmp_path / "he.ome.tif"
    meta = {"axes": "YXS", "PhysicalSizeX": 0.22, "PhysicalSizeY": 0.25}
    tifffile.imwrite(path, np.zeros((16, 16, 3), np.uint8), photometric="rgb", metadata=meta)
    with pytest.raises(SystemExit, match="square"):
        describe_tiff(path)


def test_refuses_non_rgb(tmp_path):
    path = tmp_path / "if.ome.tif"
    meta = {"axes": "CYX", "PhysicalSizeX": 0.22, "PhysicalSizeY": 0.22}
    tifffile.imwrite(path, np.zeros((4, 16, 16), np.uint16), metadata=meta)
    with pytest.raises(SystemExit, match="RGB"):
        describe_tiff(path)


def test_read_showinf(tmp_path):
    xml = tmp_path / "he.xml.gz"
    xml.write_bytes(gzip.compress(SHOWINF.encode()))
    assert read_showinf(xml) == {"pixel_type": "uint8", "compression": "JpgXr"}


def test_read_showinf_no_compression(tmp_path):
    xml = tmp_path / "he.xml"
    xml.write_text(SHOWINF.replace("OriginalCompressionMethod", "Other"))
    assert read_showinf(xml) == {"pixel_type": "uint8", "compression": None}


def test_main_writes_frame(tmp_path):
    image = write_rgb_pyramid(tmp_path / "he.ome.tif")
    xml = tmp_path / "he.xml.gz"
    xml.write_bytes(gzip.compress(SHOWINF.encode()))
    out = tmp_path / "he_frame.json"
    main(["--image", str(image), "--showinf", str(xml), "--out", str(out)])
    frame = json.loads(out.read_text())
    assert set(frame) == {
        "um_per_px",
        "width_px",
        "height_px",
        "series",
        "pixel_type",
        "compression",
        "levels",
    }
    assert frame["compression"] == "JpgXr"
