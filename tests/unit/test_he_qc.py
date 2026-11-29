"""Tests for he_qc.py: level choice and class areas. The GrandQC models run only in the image."""

import numpy as np
import pytest
import tifffile
from he_qc import class_areas, pick_level, read_level


def test_pick_level():
    assert pick_level([0.22, 0.44, 0.88, 1.76], 1.5) == 3
    # No level at or coarser than the target: the coarsest.
    assert pick_level([0.22, 0.44], 1.5) == 1


def test_class_areas():
    tissue = np.zeros((20, 20), bool)
    tissue[:10, :10] = True
    mask = np.full((20, 20), 7, np.uint8)
    mask[:10, :10] = 1
    mask[:2, :10] = 2  # 20 px fold
    mask[5, :5] = 4  # 5 px pen
    mask[15:, 15:] = 2  # fold outside the tissue: not counted
    areas = class_areas(mask, tissue, {2: "fold", 4: "pen"})
    assert [a["name"] for a in areas] == ["fold", "pen"]
    assert [a["area_percent_of_tissue"] for a in areas] == pytest.approx([20.0, 5.0])


def test_class_areas_no_tissue():
    areas = class_areas(np.ones((4, 4), np.uint8), np.zeros((4, 4), bool), {2: "fold"})
    assert areas[0]["area_percent_of_tissue"] is None


@pytest.mark.parametrize("planar", [False, True])
def test_read_level_series_index(tmp_path, planar):
    """Reads the H&E series (not series 0) at one level, as YXS, whether stored YXS or SYX."""
    rgb = np.random.default_rng(0).integers(0, 255, (48, 64, 3), dtype=np.uint8)
    kw, meta = {"photometric": "rgb"}, {"axes": "YXS"}
    if planar:
        rgb, kw, meta = rgb.transpose(2, 0, 1).copy(), kw | {"planarconfig": "separate"}, {"axes": "SYX"}
    half = rgb[:, ::2, ::2] if planar else rgb[::2, ::2]
    path = tmp_path / "he.ome.tif"
    with tifffile.TiffWriter(path, ome=True) as tif:
        tif.write(np.zeros((16, 16, 3), np.uint8), photometric="rgb", metadata={"axes": "YXS"})
        tif.write(rgb, subifds=1, metadata=meta, **kw)
        tif.write(half, subfiletype=1, **kw)
    out = read_level(path, series_index=1, level=1, expected_wh=(32, 24))
    expected = half.transpose(1, 2, 0) if planar else half
    assert out.shape == (24, 32, 3)
    np.testing.assert_array_equal(out, expected)
    with pytest.raises(SystemExit, match="level 1"):
        read_level(path, series_index=1, level=1, expected_wh=(30, 24))
