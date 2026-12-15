"""Tests for he_warp.py: the H&E pulled through the mIF -> H&E map onto the N× mIF grid."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile

sd = pytest.importorskip("spatialdata", reason="he_warp.py runs in the sopa image")
import he_warp  # noqa: E402
import xarray as xr  # noqa: E402
from he_crop import halve, write_crop  # noqa: E402
from he_frames import PointMap, affine_apply  # noqa: E402
from he_warp import main, pick_level, pull, scale_factors, tile_px  # noqa: E402
from spatialdata.transformations import Scale, get_transformation  # noqa: E402


def rotation(angle_deg, shift):
    a = np.deg2rad(angle_deg)
    return np.array([[np.cos(a), -np.sin(a), shift[0]], [np.sin(a), np.cos(a), shift[1]], [0, 0, 1]])


def linear_he(h, w):
    """RGB that is linear in (x, y), so bilinear sampling is exact; r, g and b differ, x and y differ."""
    ys, xs = np.mgrid[:h, :w]
    return np.stack([2 * xs + 20, 3 * ys + 10, xs + ys], axis=-1).astype(np.uint8)


def linear_colour(idx_xy, h, w):
    """The colour linear_he holds at (n, 2) H&E pixel indices, clamped to the crop (edge pixels extend)."""
    x = np.clip(idx_xy[:, 0], 0, w - 1)
    y = np.clip(idx_xy[:, 1], 0, h - 1)
    return np.stack([2 * x + 20, 3 * y + 10, x + y], axis=-1)


def fine_um(n, mif_hw, mif_um):
    """(x, y) µm of the centre of every fine pixel, row-major: fine pixel j sits at mIF index (j + 0.5)/N - 0.5."""
    rows, cols = np.arange(n * mif_hw[0]), np.arange(n * mif_hw[1])
    yy, xx = np.meshgrid(((rows + 0.5) / n - 0.5) * mif_um, ((cols + 0.5) / n - 0.5) * mif_um, indexing="ij")
    return np.c_[xx.ravel(), yy.ravel()]


def make_inputs(tmp_path, mif_hw, mif_um, rgb, he_um, placement):
    """mIF core (CYX), H&E crop, he_frame.json and crop.json in tmp_path/in; returns their CLI args."""
    d = tmp_path / "in"
    d.mkdir()
    tifffile.imwrite(d / "core.ome.tif", np.zeros((2, *mif_hw), np.uint16), metadata={"axes": "CYX"})
    write_crop(d / "he_crop.ome.tif", rgb, he_um)
    frame = {"um_per_px": he_um, "width_px": 5000, "height_px": 4000, "series": 1, "series_index": 0}
    (d / "he_frame.json").write_text(json.dumps(frame))
    crop = {
        "core_box_slide_px": [0, 0, mif_hw[1], mif_hw[0]],
        "he_origin_px": [0, 0],
        "he_size_px": [rgb.shape[1], rgb.shape[0]],
        "mif_core_to_he_crop_um": np.asarray(placement, float).tolist(),
        "mif_um": mif_um,
        "he_um": he_um,
        "margin_um": 500.0,
        "outside_he": False,
    }
    (d / "crop.json").write_text(json.dumps(crop))
    return [
        "--mif", str(d / "core.ome.tif"),
        "--mif-um", str(mif_um),
        "--he", str(d / "he_crop.ome.tif"),
        "--frame", str(d / "he_frame.json"),
        "--crop-json", str(d / "crop.json"),
    ]  # fmt: skip


def make_registration(tmp_path, status, placement, rigid=None, nonrigid=None):
    """A registration/ directory as he_register.py writes it; nonrigid is a PointMap."""
    reg = tmp_path / "registration"
    for stage, matrix in (("placement", placement), ("rigid", rigid)):
        if matrix is not None:
            (reg / "maps" / stage).mkdir(parents=True)
            (reg / "maps" / stage / "mif_to_he.json").write_text(json.dumps({"matrix_um": matrix.tolist()}))
    if nonrigid is not None:
        nonrigid.save(reg / "maps" / "nonrigid" / "mif_to_he.npz")
    (reg / "registration.json").write_text(json.dumps({"status": status, "stages": ["placement"]}))
    return reg


def affine_pointmap(matrix, mif_hw, mif_um, node_um=2.0):
    """A PointMap over the mIF core (plus a node each side) that holds an affine exactly."""
    pad = 0.5 * mif_um + node_um
    nx = int(np.ceil((mif_hw[1] * mif_um + 2 * node_um) / node_um)) + 1
    ny = int(np.ceil((mif_hw[0] * mif_um + 2 * node_um) / node_um)) + 1
    pm = PointMap(np.zeros((ny, nx, 2)), node_um, (-pad, -pad), "mif", "he")
    pm.xy = affine_apply(matrix, pm.nodes()).reshape(ny, nx, 2).astype(np.float32)
    return pm


def run(tmp_path, args, workers=1):
    store, report = tmp_path / "out" / "core_he.zarr", tmp_path / "out" / "he_warp.json"
    store.parent.mkdir(exist_ok=True)
    main([*args, "--zarr", str(store), "--json", str(report), "--workers", str(workers)])
    return sd.read_zarr(store), json.loads(report.read_text())


def level(sdata, k):
    element = sdata["he"]
    if isinstance(element, xr.DataArray):  # too small for a pyramid
        assert k == 0
        return element.values
    return element[f"scale{k}"]["image"].values


def test_checkerboard_block_mean(tmp_path, monkeypatch):
    # Small tiles and two workers: partial edge tiles and the worker pool are exercised.
    monkeypatch.setattr(he_warp, "TILE_PX", 16)
    mif_hw, mif_um = (21, 37), 0.5
    ys, xs = np.mgrid[: 2 * mif_hw[0], : 2 * mif_hw[1]]
    board = ((ys // 3 + xs // 3) % 2).astype(float)  # squares of 3 H&E pixels: not aligned with mIF pixels
    rgb = np.stack([200 * board + 30, 240 - 180 * board, 90 + 0 * board], axis=-1).astype(np.uint8)
    sdata, report = run(
        tmp_path, make_inputs(tmp_path, mif_hw, mif_um, rgb, mif_um / 2, np.eye(3)), workers=2
    )

    assert report["n"] == 2
    he = level(sdata, 0)
    assert he.shape == (3, 2 * mif_hw[0], 2 * mif_hw[1]) and he.dtype == np.uint8
    assert list(sdata["he"]["scale0"]["image"].c.values) == ["r", "g", "b"]
    block = he.reshape(3, mif_hw[0], 2, mif_hw[1], 2).astype(float).mean(axis=(2, 4))
    # mIF pixel i spans H&E pixel indices 2i - 1 .. 2i + 1: weights 1/4, 1/2, 1/4 per axis.
    # Before the first H&E pixel the edge pixel extends (it spans index -0.5 .. 0.5).
    padded = np.pad(rgb.astype(float), ((1, 1), (1, 1), (0, 0)), mode="edge")
    w = np.array([0.25, 0.5, 0.25])
    down = sum(
        w[a] * w[b] * padded[a : a + 2 * mif_hw[0] : 2, b : b + 2 * mif_hw[1] : 2]
        for a in range(3)
        for b in range(3)
    ).transpose(2, 0, 1)
    assert np.abs(block - down).max() <= 1
    # spatialdata's pyramid truncates the block mean to uint8.
    assert np.abs(level(sdata, 1) - block).max() < 1


def test_transform_is_scale(tmp_path):
    mif_hw, mif_um = (12, 20), 0.5
    rgb = linear_he(24, 40)
    sdata, _ = run(tmp_path, make_inputs(tmp_path, mif_hw, mif_um, rgb, 0.25, np.eye(3)))
    t = get_transformation(sdata["he"])
    assert isinstance(t, Scale)
    matrix = t.to_affine_matrix(input_axes=("y", "x"), output_axes=("y", "x"))
    np.testing.assert_allclose(matrix, np.diag([0.5, 0.5, 1.0]))


KILL_ONE_WORKER = """
import os, signal, sys
sys.path.insert(0, sys.argv[1])
import he_warp
real = he_warp.pull_tile
def dying(origin):
    if origin != (0, 0):
        os.kill(os.getpid(), signal.SIGKILL)  # as a cgroup OOM kill does
    real(origin)
he_warp.pull_tile, he_warp.TILE_PX = dying, 16
he_warp.main(sys.argv[2:])
"""


def test_killed_worker_fails_promptly(tmp_path):
    # multiprocessing.Pool loses a killed worker's task and waits forever; the run must fail instead.
    args = make_inputs(tmp_path, (21, 37), 0.5, linear_he(42, 74), 0.25, np.eye(3))
    bin_dir = str(Path(he_warp.__file__).parent)
    out = ["--zarr", str(tmp_path / "x.zarr"), "--json", str(tmp_path / "x.json"), "--workers", "2"]
    run_ = subprocess.run(  # noqa: S603  our script, test args
        [sys.executable, "-c", KILL_ONE_WORKER, bin_dir, *args, *out],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run_.returncode != 0
    assert "a warp worker died" in run_.stderr
    assert not (tmp_path / ".x.zarr.tiles.zarr").exists()


def test_outside_is_white(tmp_path):
    mif_hw, mif_um = (12, 20), 0.5
    off = rotation(0, (5000.0, -3000.0))
    sdata, _ = run(tmp_path, make_inputs(tmp_path, mif_hw, mif_um, linear_he(24, 40), 0.25, off))
    assert (level(sdata, 0) == 255).all()


def test_no_registration_uses_placement(tmp_path):
    # A rotation plus shift (not its own inverse) on non-square images: an inverted or x/y-swapped
    # map gives other colours. Part of the core maps off the crop: white there.
    mif_hw, mif_um, he_um, he_hw = (20, 34), 0.5, 0.3, (70, 90)
    placement = rotation(30, (16.0, -2.0))
    sdata, report = run(tmp_path, make_inputs(tmp_path, mif_hw, mif_um, linear_he(*he_hw), he_um, placement))
    assert report == {
        "stage_used": "placement",
        "registration": "did_not_finish",
        "n": 2,
        "output_um": 0.25,
        "shape": [3, 40, 68],
    }
    idx = affine_apply(placement, fine_um(2, mif_hw, mif_um)) / he_um
    inside = ((idx >= -0.5) & (idx <= np.array([he_hw[1], he_hw[0]]) - 0.5)).all(axis=1)
    assert 0.2 < inside.mean() < 0.9  # both cases occur
    got = level(sdata, 0).reshape(3, -1).T.astype(float)
    np.testing.assert_allclose(got[inside], linear_colour(idx[inside], *he_hw), atol=0.51)
    assert (got[~inside] == 255).all()


def test_registration_uses_finest_stage(tmp_path):
    mif_hw, mif_um, he_um, he_hw = (18, 30), 0.5, 0.25, (60, 80)
    placement = rotation(0, (1.0, 1.0))  # coarse; the finer stages must win
    rigid = rotation(-20, (4.0, 9.0))
    nonrigid = rotation(15, (2.0, 6.0)) @ np.diag([1.05, 0.97, 1.0])
    args = make_inputs(tmp_path, mif_hw, mif_um, linear_he(*he_hw), he_um, placement)
    pm = affine_pointmap(nonrigid, mif_hw, mif_um)
    reg = make_registration(tmp_path, "ok", placement, rigid, pm)
    sdata, report = run(tmp_path, [*args, "--registration", str(reg)])
    assert (report["stage_used"], report["registration"]) == ("nonrigid", "ok")
    idx = affine_apply(nonrigid, fine_um(2, mif_hw, mif_um)) / he_um
    inside = ((idx >= -0.5) & (idx <= np.array([he_hw[1], he_hw[0]]) - 0.5)).all(axis=1)
    assert inside.mean() > 0.5
    got = level(sdata, 0).reshape(3, -1).T.astype(float)
    np.testing.assert_allclose(got[inside], linear_colour(idx[inside], *he_hw), atol=0.51)


def test_failed_registration_records_failed(tmp_path):
    mif_hw, mif_um = (12, 20), 0.5
    args = make_inputs(tmp_path, mif_hw, mif_um, linear_he(24, 40), 0.25, np.eye(3))
    reg = make_registration(tmp_path, "failed", rotation(0, (0.5, 0.0)))
    _, report = run(tmp_path, [*args, "--registration", str(reg)])
    assert (report["stage_used"], report["registration"]) == ("placement", "failed")


def test_n1_when_he_coarser(tmp_path):
    # Review Focus 3: a 0.5 µm H&E on a 0.325 µm mIF stays on the mIF grid.
    mif_hw, mif_um, he_um = (30, 44), 0.325, 0.5
    sdata, report = run(tmp_path, make_inputs(tmp_path, mif_hw, mif_um, linear_he(24, 32), he_um, np.eye(3)))
    assert report["n"] == 1 and report["output_um"] == mif_um
    assert level(sdata, 0).shape == (3, *mif_hw)
    matrix = get_transformation(sdata["he"]).to_affine_matrix(input_axes=("y", "x"), output_axes=("y", "x"))
    np.testing.assert_allclose(matrix, np.eye(3))


def test_he_um_mismatch_refused(tmp_path):
    args = make_inputs(tmp_path, (12, 20), 0.5, linear_he(24, 40), 0.25, np.eye(3))
    crop = tmp_path / "in" / "crop.json"
    crop.write_text(crop.read_text().replace('"he_um": 0.25', '"he_um": 0.3'))
    with pytest.raises(SystemExit, match="pixel size"):
        run(tmp_path, args)


def test_pick_level():
    # Closest to but not coarser than the output pixel; the N rule always gives level 0.
    assert pick_level(0.25, 0.25, 3) == 0
    assert pick_level(0.25, 0.2, 3) == 0
    assert pick_level(0.25, 0.6, 3) == 1
    assert pick_level(0.25, 5.0, 3) == 2


def test_pull_from_level_1():
    # Level k pixel i is the block mean of level-0 pixels 2^k i .. 2^k (i + 1) - 1.
    rgb = linear_he(40, 60)
    idx0 = np.array([[10.0, 7.0], [33.5, 20.25], [0.5, 38.0]])
    got = pull(idx0, halve(rgb), 1, (60, 40))
    # halve() rounds each block mean to uint8: up to half a grey level, plus the output's rounding.
    np.testing.assert_allclose(got, linear_colour(idx0, 40, 60), atol=1.01)


@pytest.mark.parametrize(
    "n, hw, factors",
    [(3, (2000, 1200), [3, 2, 2]), (1, (2000, 1200), [2, 2]), (2, (100, 80), [2]), (1, (100, 80), [])],
)
def test_scale_factors(n, hw, factors):
    assert scale_factors(n, hw) == factors


def test_tile_is_a_multiple_of_n():
    assert [tile_px(n) for n in (1, 2, 3, 5)] == [2048, 2048, 2046, 2045]
