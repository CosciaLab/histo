"""Tests for he_describe.py: the frame of a converted H&E OME-TIFF."""

import gzip
import json
import re

import numpy as np
import pytest
import tifffile
from he_describe import describe_tiff, main, read_showinf

COMPRESSION = """
  <StructuredAnnotations>
    <XMLAnnotation ID="Annotation:0" Namespace="openmicroscopy.org/OriginalMetadata">
      <Value><OriginalMetadata><Key>{key}</Key><Value>JpgXr</Value></OriginalMetadata></Value>
    </XMLAnnotation>
  </StructuredAnnotations>"""


def showinf(tmp_path, names=("Scene #1",), key="Information|Image|OriginalCompressionMethod #1", gz=True):
    """A showinf OME-XML with one Image per name, as Bio-Formats lists CZI series.

    Scenes are 64 × 48 px like write_rgb_pyramid's; label and macro images are 16 × 16.
    """
    images = "".join(
        f'<Image ID="Image:{i}" Name="{n}"><Pixels ID="Pixels:{i}" Type="uint8" SizeC="3" '
        + ('SizeX="16" SizeY="16"' if n.lower().endswith(" image") else 'SizeX="64" SizeY="48"')
        + "/></Image>"
        for i, n in enumerate(names)
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
        f"{images}{COMPRESSION.format(key=key) if key else ''}</OME>\n"
    )
    path = tmp_path / ("S1.xml.gz" if gz else "S1.xml")
    path.write_bytes(gzip.compress(xml.encode()) if gz else xml.encode())
    return path


def write_rgb_pyramid(path, um=0.22, unit="µm", planar=False, label_first=False):
    """A 2-level RGB OME-TIFF, 48 × 64 px, the second level in a SubIFD; optionally a label series first."""
    rgb = np.random.default_rng(0).integers(0, 255, (48, 64, 3), dtype=np.uint8)
    kw = {"photometric": "rgb"}
    meta = {"axes": "YXS"}
    if planar:
        rgb, kw, meta = rgb.transpose(2, 0, 1).copy(), kw | {"planarconfig": "separate"}, {"axes": "SYX"}
    if um is not None:
        meta |= {"PhysicalSizeX": um, "PhysicalSizeY": um}
        meta |= {"PhysicalSizeXUnit": unit, "PhysicalSizeYUnit": unit}
    half = rgb[:, ::2, ::2] if planar else rgb[::2, ::2]
    with tifffile.TiffWriter(path, ome=True) as tif:
        if label_first:
            label = {"axes": "YXS", "PhysicalSizeX": 10.0, "PhysicalSizeY": 10.0}
            tif.write(np.zeros((16, 16, 3), np.uint8), photometric="rgb", metadata=label)
        tif.write(rgb, subifds=1, metadata=meta, **kw)
        tif.write(half, subfiletype=1, **kw)
    return path


def test_describe_rgb_pyramid(tmp_path):
    frame = describe_tiff(write_rgb_pyramid(tmp_path / "he.ome.tif"))
    assert frame["um_per_px"] == pytest.approx(0.22)
    assert (frame["width_px"], frame["height_px"]) == (64, 48)
    assert frame["levels"] == [[64, 48], [32, 24]]


def test_describe_planar(tmp_path):
    frame = describe_tiff(write_rgb_pyramid(tmp_path / "he.ome.tif", planar=True))
    assert (frame["width_px"], frame["height_px"]) == (64, 48)
    assert frame["levels"] == [[64, 48], [32, 24]]


def test_describe_series_index(tmp_path):
    path = write_rgb_pyramid(tmp_path / "he.ome.tif", label_first=True)
    frame = describe_tiff(path, series_index=1)
    assert frame["um_per_px"] == pytest.approx(0.22)
    assert frame["levels"] == [[64, 48], [32, 24]]
    with pytest.raises(SystemExit, match="no series 2"):
        describe_tiff(path, series_index=2)


def test_describe_nm_unit(tmp_path):
    frame = describe_tiff(write_rgb_pyramid(tmp_path / "he.ome.tif", um=220, unit="nm"))
    assert frame["um_per_px"] == pytest.approx(0.22)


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


def test_showinf_scene_with_label_and_macro(tmp_path):
    xml = showinf(tmp_path, names=("Label Image", "Scene #1", "macro image"))
    assert read_showinf(xml) == {
        "series": 1,
        "series_index": 1,
        "scene_size_px": [64, 48],
        "pixel_type": "uint8",
        "compression": "JpgXr",
    }


def test_refuses_two_series(tmp_path):
    xml = showinf(tmp_path, names=("Scene #1", "Scene #2", "label image"))
    msg = "S1 has 2 scenes; only single-scene .czi files are supported (Scene #1, Scene #2)"
    with pytest.raises(SystemExit, match=re.escape(msg)):
        read_showinf(xml)


def test_refuses_showinf_without_pixels(tmp_path):
    xml = tmp_path / "S1.xml"
    xml.write_text(
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0"/></OME>'
    )
    with pytest.raises(SystemExit, match="S1: no Pixels"):
        read_showinf(xml)


def test_showinf_compression_exact_key(tmp_path):
    assert (
        read_showinf(showinf(tmp_path, key="OriginalCompressionMethod", gz=False))["compression"] == "JpgXr"
    )
    assert read_showinf(showinf(tmp_path, key="Information|Image|Compression"))["compression"] is None
    assert read_showinf(showinf(tmp_path, key=None))["compression"] is None


def test_main_writes_frame(tmp_path):
    image = write_rgb_pyramid(tmp_path / "he.ome.tif", label_first=True)
    xml = showinf(tmp_path, names=("label image", "Scene #1"))
    out = tmp_path / "he_frame.json"
    main(["--image", str(image), "--showinf", str(xml), "--out", str(out)])
    frame = json.loads(out.read_text())
    assert set(frame) == {
        "um_per_px",
        "width_px",
        "height_px",
        "series",
        "series_index",
        "pixel_type",
        "compression",
        "levels",
    }
    assert (frame["series"], frame["series_index"], frame["width_px"]) == (1, 1, 64)
    assert frame["compression"] == "JpgXr"


def test_refuses_series_size_mismatch(tmp_path):
    # showinf puts the scene first, the OME-TIFF the label: the series order differs.
    image = write_rgb_pyramid(tmp_path / "he.ome.tif", label_first=True)
    xml = showinf(tmp_path, names=("Scene #1", "label image"))
    msg = "he.ome.tif: series 0 is 16 × 16 px, but the scene in S1.xml.gz is 64 × 48 px"
    with pytest.raises(SystemExit, match=re.escape(msg)):
        main(["--image", str(image), "--showinf", str(xml), "--out", str(tmp_path / "f.json")])
