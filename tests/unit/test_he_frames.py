"""Tests for he_frames.py: the N rule, the fine-pixel convention and point maps."""

import json

import numpy as np
import pytest
from he_frames import PointMap, affine_apply, black_to_white, choose_map, fine_to_mif_index, oversample

# Rotation by 3°, scale 1.01, shift (12, -7) µm.
_C, _S = 1.01 * np.cos(np.radians(3)), 1.01 * np.sin(np.radians(3))
AFFINE = np.array([[_C, -_S, 12.0], [_S, _C, -7.0], [0.0, 0.0, 1.0]])


def affine_map(node_um=5.0, origin_um=(10.0, 20.0), shape=(41, 61)):
    """A point map sampled from AFFINE on a (ny, nx) grid."""
    pm = PointMap(np.zeros((*shape, 2)), node_um, origin_um, "A", "B")
    pm.xy = affine_apply(AFFINE, pm.nodes()).reshape(*shape, 2).astype(np.float32)
    return pm


def test_oversample():
    assert oversample(0.325, 0.22) == 2
    assert oversample(0.325, 0.5) == 1
    assert oversample(0.325, 0.325) == 1
    assert oversample(0.325, 0.11) == 3
    assert oversample(0.65, 0.2166) == 4  # 0.65 / 3 = 0.21667 > 0.2166
    assert oversample(0.54, 0.18) == 3  # 0.54 / 3 > 0.18 in binary
    assert oversample(0.27, 0.09) == 3


def test_fine_to_mif_index():
    np.testing.assert_allclose(fine_to_mif_index(np.array([0, 1]), 2), [-0.25, 0.25])
    j = np.arange(5)
    np.testing.assert_allclose(fine_to_mif_index(j, 1), j)


def test_pointmap_roundtrip(tmp_path):
    pm = affine_map()
    pm.save(tmp_path / "m.npz")
    back = PointMap.load(tmp_path / "m.npz")
    np.testing.assert_array_equal(back.xy, pm.xy)
    np.testing.assert_array_equal(back.origin_um, pm.origin_um)
    assert (back.node_um, back.source, back.target) == (pm.node_um, "A", "B")

    # Inside the grid: x in [10, 310], y in [20, 220] µm.
    rng = np.random.default_rng(0)
    pts = np.c_[rng.uniform(10, 310, 100), rng.uniform(20, 220, 100)]
    np.testing.assert_allclose(back(pts), affine_apply(AFFINE, pts), atol=1e-4)
    assert back(pts).dtype == np.float64

    outside = back(np.array([[0.0, 0.0], [400.0, 100.0], [100.0, 300.0]]))
    assert np.isnan(outside).all()


def test_pointmap_fit_affine_and_inverse():
    pm = affine_map()
    np.testing.assert_allclose(pm.fit_affine(), AFFINE, atol=1e-4)
    inv = pm.inverse((50.0, 50.0, 250.0, 200.0))
    assert (inv.source, inv.target) == ("B", "A")
    pts = np.array([[100.0, 100.0], [200.0, 150.0]])
    np.testing.assert_allclose(pm(inv(pts)), pts, atol=1e-3)


def test_choose_map_falls_back(tmp_path):
    (tmp_path / "placement").mkdir()
    (tmp_path / "placement" / "A_to_B.json").write_text(json.dumps({"matrix_um": AFFINE.tolist()}))
    stage, f = choose_map(tmp_path, "A", "B")
    assert stage == "placement"
    pts = np.array([[1.0, 2.0], [30.0, 40.0]])
    np.testing.assert_allclose(f(pts), affine_apply(AFFINE, pts))

    (tmp_path / "rigid").mkdir()
    (tmp_path / "rigid" / "A_to_B.json").write_text(json.dumps({"matrix_um": np.eye(3).tolist()}))
    affine_map().save(tmp_path / "nonrigid" / "A_to_B.npz")
    stage, f = choose_map(tmp_path, "A", "B")
    assert stage == "nonrigid"
    assert isinstance(f, PointMap)

    affine_map().save(tmp_path / "micro" / "A_to_B.npz")
    assert choose_map(tmp_path, "A", "B")[0] == "micro"

    with pytest.raises(FileNotFoundError):
        choose_map(tmp_path, "B", "A")


def test_black_to_white_only_pure_black_in_place():
    rgb = np.array([[[0, 0, 0], [0, 0, 1]], [[1, 0, 0], [0, 0, 0]], [[0, 0, 0], [40, 20, 60]]], np.uint8)
    out = black_to_white(rgb, rows=2)  # chunks of 2 rows: the last chunk is one row
    assert out is rgb
    np.testing.assert_array_equal(
        rgb, [[[255, 255, 255], [0, 0, 1]], [[1, 0, 0], [255, 255, 255]], [[255, 255, 255], [40, 20, 60]]]
    )
