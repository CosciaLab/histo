"""Tests for he_register.py: VALIS registration per core, with the placement as fallback.

The failure and helper tests run anywhere; the registration test needs VALIS (the valis image).
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile
from he_crop import write_crop
from he_frames import PointMap, affine_apply, choose_map
from he_register import (
    NODE_UM,
    affine_fit,
    check_rigid,
    halve,
    micro_target,
    micro_um,
    node_grid,
    stain_reference,
    write_grey,
    write_stage,
)
from scipy.ndimage import gaussian_filter, map_coordinates

SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "he_register.py"
CORE_UM = np.array([320.0, 240.0])  # mIF core, non-square
# mIF µm/px, H&E µm/px, mIF core px. "large" puts both images above VALIS's 1000 px processed size, so
# every full <-> processed scaling is exercised; both stay below the 4000 px non-rigid size, which VALIS
# then caps at the smaller image.
SIZES = {"small": (0.65, 0.5, (492, 369)), "large": (0.125, 0.1, (2560, 1920))}
WORLD_UM, WORLD_PAD_UM = 0.25, 100.0  # synthetic tissue raster in mIF core µm


def linear(angle_deg, mirror):
    a = np.deg2rad(angle_deg)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return rot @ np.diag([-1.0, 1.0]) if mirror else rot


def truth_and_crop(mif_um, he_um, mif_wh, margin_um=40.0):
    """True mIF core µm -> H&E crop µm (mirrored, rotated 5°) and the crop size in px."""
    wh_um = (np.array(mif_wh) - 1) * mif_um
    true = np.eye(3)
    true[:2, :2] = linear(5.0, True)
    corners = np.array([[0, 0], [wh_um[0], 0], [0, wh_um[1]], wh_um]) @ true[:2, :2].T
    true[:2, 2] = margin_um - corners.min(0)
    he_wh = np.ceil((corners.max(0) - corners.min(0) + 2 * margin_um) / he_um).astype(int) + 1
    return true, he_wh


def world(seed=0):
    """Tissue (0..1), nuclei (0..1) and texture rasters over the mIF core µm, WORLD_UM per px."""
    rng = np.random.default_rng(seed)
    wh_um = CORE_UM + 2 * WORLD_PAD_UM
    nx, ny = (wh_um / WORLD_UM).astype(int)
    yy, xx = np.mgrid[:ny, :nx] * WORLD_UM - WORLD_PAD_UM
    # A lobed tissue piece over most of the core, with glass in the corners.
    cx, cy = CORE_UM / 2
    r, theta = np.hypot(xx - cx, yy - cy), np.arctan2(yy - cy, xx - cx)
    tissue = gaussian_filter((r < 150 + 25 * np.sin(3 * theta) + 15 * np.cos(5 * theta)).astype(float), 8)
    nuclei = np.zeros((ny, nx))
    count = int(tissue.sum() * WORLD_UM**2 / 110)  # about one nucleus per 110 µm² of tissue
    xy = rng.uniform([0, 0], [nx, ny], (count * 3, 2)).astype(int)
    xy = xy[rng.random(len(xy)) < tissue[xy[:, 1], xy[:, 0]]][:count]
    nuclei[xy[:, 1], xy[:, 0]] = rng.uniform(0.6, 1.0, len(xy))
    nuclei = gaussian_filter(nuclei, 2.5 / WORLD_UM)
    nuclei /= nuclei.max()
    texture = gaussian_filter(rng.random((ny, nx)), 6 / WORLD_UM)
    texture = (texture - texture.min()) / np.ptp(texture) * tissue
    return tissue, nuclei, texture


def sample(raster, xy_um):
    """Bilinear sample of a world raster at (n, 2) mIF core µm."""
    where = [(xy_um[:, 1] + WORLD_PAD_UM) / WORLD_UM, (xy_um[:, 0] + WORLD_PAD_UM) / WORLD_UM]
    return map_coordinates(raster, where, order=1, mode="constant", cval=0.0)


def pixel_um(wh, um):
    ys, xs = np.mgrid[: wh[1], : wh[0]]
    return np.c_[xs.ravel(), ys.ravel()] * um


def make_case(tmp_path, blank_he=False, he_wh=None, outside=False, size="small", faint=False):
    """mIF core (CYX, DNA in channel 1), H&E crop and crop.json; returns (args, true, placement)."""
    mif_um, he_um, mif_wh = SIZES[size]
    true, crop_wh = truth_and_crop(mif_um, he_um, mif_wh)
    crop_wh = np.array(he_wh) if he_wh is not None else crop_wh
    tissue, nuclei, texture = world()
    mif_xy = pixel_um(mif_wh, mif_um)
    dna = 800 + 30000 * sample(nuclei, mif_xy) + 3000 * sample(tissue, mif_xy)
    dna = dna.reshape(mif_wh[1], mif_wh[0]).astype(np.uint16)
    other = np.full_like(dna, 500)
    tifffile.imwrite(tmp_path / "core.ome.tif", np.stack([other, dna, other]), metadata={"axes": "CYX"})

    if blank_he:
        rgb = np.full((crop_wh[1], crop_wh[0], 3), 255, np.uint8)
    else:
        in_mif = affine_apply(np.linalg.inv(true), pixel_um(crop_wh, he_um))
        od = np.outer(1.3 * sample(nuclei, in_mif), [0.65, 0.70, 0.29])
        od += np.outer(0.25 * sample(tissue, in_mif) + 0.35 * sample(texture, in_mif), [0.07, 0.99, 0.11])
        if not faint:  # a light hematoxylin counterstain, so 20 µm blocks pass the stain reference's OD test
            od += np.outer(0.6 * sample(tissue, in_mif), [0.65, 0.70, 0.29])
        rgb = np.clip(255 * np.exp(-od), 0, 255).reshape(crop_wh[1], crop_wh[0], 3).astype(np.uint8)
    write_crop(tmp_path / "he_crop.ome.tif", rgb, he_um)

    # The coarse placement is off by 20 µm (non-axial), as a whole-slide search can be.
    placement = true.copy()
    placement[:2, 2] += [16.0, -12.0]
    crop = {
        "core_box_slide_px": [100, 200, *mif_wh],
        "he_origin_px": [10, 20],
        "he_size_px": crop_wh.tolist(),
        "mif_core_to_he_crop_um": placement.tolist(),
        "mif_um": mif_um,
        "he_um": he_um,
        "margin_um": 40.0,
        "outside_he": outside,
    }
    (tmp_path / "crop.json").write_text(json.dumps(crop))
    args = ["--mif", tmp_path / "core.ome.tif", "--dna-index", "1", "--mif-um", str(mif_um)]
    args += ["--he", tmp_path / "he_crop.ome.tif", "--crop-json", tmp_path / "crop.json", "--out", tmp_path]
    return [str(a) for a in args], true, placement


def run(args):
    out = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)  # noqa: S603  our script
    print(out.stdout[-5000:], out.stderr[-5000:])
    return out


def stage_dirs(tmp_path):
    return sorted(p.name for p in (tmp_path / "registration" / "maps").iterdir())


@pytest.mark.parametrize("size", SIZES)
def test_register_synthetic(tmp_path, size):
    pytest.importorskip("valis")
    args, true, placement = make_case(tmp_path, size=size)
    out = run(args)
    assert out.returncode == 0
    record = json.loads((tmp_path / "registration" / "registration.json").read_text())
    assert record["status"] == "ok", record["error"]
    assert record["stages"] == ["placement", "rigid", "nonrigid"]
    assert record["valis_version"] == "1.2.2"
    assert record["rigid"] == "given"
    assert (record["processed_px"], record["nonrigid_px"], record["micro"]) == (1000, 4000, None)
    assert 200 < record["hematoxylin"]["glass"] <= 255, record["hematoxylin"]
    assert record["hematoxylin"]["h_max"] > 0
    assert stage_dirs(tmp_path) == ["nonrigid", "placement", "rigid"]
    maps = tmp_path / "registration" / "maps"

    # Points in the tissue, away from the core edge, where the image says where things are.
    rng = np.random.default_rng(3)
    wh_um = (np.array(SIZES[size][2]) - 1) * SIZES[size][0]
    pts = rng.uniform(wh_um / 2 - [90, 60], wh_um / 2 + [90, 60], (10, 2))
    stage, mif_to_he = choose_map(maps, "mif", "he")
    assert stage == "nonrigid"
    err = np.linalg.norm(mif_to_he(pts) - affine_apply(true, pts), axis=1)
    assert err.max() < 2.0, err

    # The rigid stage reproduces the seed (the placement), mirror included, in both directions.
    rigid = np.array(json.loads((maps / "rigid" / "mif_to_he.json").read_text())["matrix_um"])
    rigid_back = np.array(json.loads((maps / "rigid" / "he_to_mif.json").read_text())["matrix_um"])
    assert np.abs(affine_apply(rigid, pts) - affine_apply(placement, pts)).max() < 1.0
    np.testing.assert_allclose(rigid_back @ rigid, np.eye(3), atol=1e-6)

    # The inverse non-rigid map takes the H&E positions back.
    he_to_mif = PointMap.load(maps / "nonrigid" / "he_to_mif.npz")
    assert (he_to_mif.source, he_to_mif.target) == ("he", "mif")
    back = np.linalg.norm(he_to_mif(affine_apply(true, pts)) - pts, axis=1)
    assert back.max() < 2.0, back


def test_micro_on_a_smaller_nonrigid(tmp_path):
    # Non-rigid at 1024 px leaves room for micro at the native pixel (the mIF's, the coarser image here).
    pytest.importorskip("valis")
    args, true, _ = make_case(tmp_path, size="large")
    out = run([*args, "--processed-px", "500", "--nonrigid-px", "1024", "--micro-um", "native"])
    assert out.returncode == 0
    record = json.loads((tmp_path / "registration" / "registration.json").read_text())
    assert record["status"] == "ok", record["error"]
    assert record["stages"] == ["placement", "rigid", "nonrigid", "micro"]
    micro = record["micro"]
    assert micro["requested"] == "native"
    assert micro["target_um"] == SIZES["large"][0]
    assert micro["micro_px"] > 1024
    assert "skipped" not in micro
    assert micro["exported_field_um"] <= NODE_UM / 4 + 1e-6
    assert "glass" in record["hematoxylin"], record["hematoxylin"]
    assert stage_dirs(tmp_path) == ["micro", "nonrigid", "placement", "rigid"]

    maps = tmp_path / "registration" / "maps"
    stage, mif_to_he = choose_map(maps, "mif", "he")
    assert stage == "micro"
    rng = np.random.default_rng(3)
    wh_um = (np.array(SIZES["large"][2]) - 1) * SIZES["large"][0]
    pts = rng.uniform(wh_um / 2 - [90, 60], wh_um / 2 + [90, 60], (10, 2))
    err = np.linalg.norm(mif_to_he(pts) - affine_apply(true, pts), axis=1)
    assert err.max() < 2.0, err
    he_to_mif = PointMap.load(maps / "micro" / "he_to_mif.npz")
    back = np.linalg.norm(he_to_mif(affine_apply(true, pts)) - pts, axis=1)
    assert back.max() < 2.0, back


def test_micro_skipped_when_nonrigid_is_as_fine(tmp_path):
    # The small core is under 4000 px: non-rigid already ran at full resolution, so micro has nothing to add.
    pytest.importorskip("valis")
    args, _, _ = make_case(tmp_path, size="small")
    out = run([*args, "--micro-um", "native"])
    assert out.returncode == 0
    record = json.loads((tmp_path / "registration" / "registration.json").read_text())
    assert record["status"] == "ok", record["error"]
    assert record["stages"] == ["placement", "rigid", "nonrigid"]
    assert "not finer than the non-rigid stage" in record["micro"]["skipped"]
    assert stage_dirs(tmp_path) == ["nonrigid", "placement", "rigid"]


def hematoxylin_od(rgb, glass):
    # valis.histo.hematoxylin's formula, so this test runs without VALIS.
    from skimage.color import hed_from_rgb

    od = np.maximum(-np.log(np.maximum(rgb.astype(np.float32), 1) / glass), 0)
    return np.maximum(od @ hed_from_rgb[:, 0].astype(np.float32), 0)


def test_stain_reference_measures_glass_without_unscanned_white(tmp_path):
    # A dim scan (glass 150) with an unscanned, white border and a block of hematoxylin-stained tissue.
    rgb = np.full((400, 600, 3), 150, np.uint8)
    rgb[:, :100] = 255
    rgb[100:300, 250:450] = [60, 40, 110]
    write_crop(tmp_path / "he.ome.tif", rgb, 1.0)
    glass, h_max = stain_reference(tmp_path / "he.ome.tif", 1.0, hematoxylin_od)
    assert glass == pytest.approx(150, abs=1)
    stain = hematoxylin_od(np.array([[60, 40, 110]], np.uint8), glass)[0]
    assert h_max == pytest.approx(stain, rel=0.05)


def test_stain_reference_refuses_glass_only(tmp_path):
    write_crop(tmp_path / "he.ome.tif", np.full((200, 200, 3), 230, np.uint8), 1.0)
    with pytest.raises(ValueError, match="no stained pixels"):
        stain_reference(tmp_path / "he.ome.tif", 1.0, hematoxylin_od)


def test_micro_target():
    assert micro_target("native", 0.325, 0.22) == 0.325
    assert micro_target("native", 0.2125, 0.263) == 0.263
    assert micro_target("0.5", 0.325, 0.22) == 0.5
    with pytest.raises(ValueError, match="finer than the coarser image"):
        micro_target("0.1", 0.325, 0.22)


@pytest.mark.parametrize("value", ["native", "0.5"])
def test_micro_um_accepts(value):
    assert micro_um(value) == value


@pytest.mark.parametrize("value", ["0", "-1", "fine"])
def test_micro_um_refuses(value):
    with pytest.raises((argparse.ArgumentTypeError, ValueError)):
        micro_um(value)


def test_bad_micro_um_fails_the_task(tmp_path):
    # A wrong flag is the pipeline's error, not a registration failure: argparse exits 2 before any stage.
    args, _, _ = make_case(tmp_path)
    out = run([*args, "--micro-um", "fine"])
    assert out.returncode == 2
    assert not (tmp_path / "registration").exists()


def test_no_stain_falls_back_to_od(tmp_path):
    # A crop whose stain the reference cannot measure still registers, with VALIS's default processor.
    pytest.importorskip("valis")
    args, _, _ = make_case(tmp_path, faint=True)
    out = run(args)
    assert out.returncode == 0
    record = json.loads((tmp_path / "registration" / "registration.json").read_text())
    assert record["status"] == "ok", record["error"]
    assert "no stained pixels" in record["hematoxylin"]["skipped"]
    assert record["stages"] == ["placement", "rigid", "nonrigid"]


def test_failure_is_recorded(tmp_path):
    args, _, placement = make_case(tmp_path, blank_he=True)
    out = run(args)
    assert out.returncode == 0
    record = json.loads((tmp_path / "registration" / "registration.json").read_text())
    assert record["status"] == "failed"
    assert record["rigid"] == "given"
    assert "no content" in record["error"]
    assert record["stages"] == ["placement"]
    assert stage_dirs(tmp_path) == ["placement"]
    maps = tmp_path / "registration" / "maps"
    assert sorted(p.name for p in (maps / "placement").iterdir()) == ["he_to_mif.json", "mif_to_he.json"]
    stage, fn = choose_map(maps, "mif", "he")
    pts = np.array([[10.0, 20.0], [300.0, 50.0]])
    assert stage == "placement"
    np.testing.assert_allclose(fn(pts), affine_apply(placement, pts))


def test_out_of_memory_is_a_resource_kill(tmp_path, monkeypatch):
    # Not a registration failure: exit as an OOM kill would, so the task is retried with more memory.
    import he_register

    args, _, _ = make_case(tmp_path, blank_he=True)

    def oom(*_):
        raise MemoryError

    monkeypatch.setattr(he_register, "register", oom)
    with pytest.raises(SystemExit) as exit_info:
        he_register.main(args)
    assert exit_info.value.code == 137
    assert not (tmp_path / "registration" / "registration.json").exists()


def test_outside_he_is_recorded(tmp_path):
    args, _, _ = make_case(tmp_path, blank_he=True, he_wh=(1, 1), outside=True)
    out = run(args)
    assert out.returncode == 0
    record = json.loads((tmp_path / "registration" / "registration.json").read_text())
    assert record["status"] == "failed"
    assert "outside the H&E" in record["error"]
    assert stage_dirs(tmp_path) == ["placement"]


def test_bad_crop_json_fails_the_task(tmp_path):
    # Before the placement map is written, an error is the task's, not a registration failure.
    args, _, _ = make_case(tmp_path, blank_he=True)
    (tmp_path / "crop.json").write_text("{}")
    assert run(args).returncode != 0


@pytest.mark.parametrize("wh, um", [((492, 369), 0.65), ((7, 1), 0.25)])
def test_node_grid_covers_image(wh, um):
    origin, (ny, nx) = node_grid(wh, um)
    pm = PointMap(np.zeros((ny, nx, 2)), NODE_UM, origin)
    # Pixel edges (index ± 0.5) lie inside the grid with at least one node to spare on each side.
    lo, hi = np.array([-0.5, -0.5]) * um, (np.array(wh) - 0.5) * um
    assert np.all(origin <= lo - NODE_UM + 1e-9)
    assert np.all(origin + (np.array([nx, ny]) - 1) * NODE_UM >= hi + NODE_UM - 1e-9)
    assert np.isfinite(pm(np.array([lo, hi, [lo[0], hi[1]]]))).all()


def test_affine_fit_recovers_matrix():
    m = np.eye(3)
    m[:2, :2] = linear(30.0, True) * 1.3
    m[:2, 2] = [12.0, -40.0]
    src = np.random.default_rng(0).uniform(0, 500, (50, 2))
    np.testing.assert_allclose(affine_fit(src, affine_apply(m, src)), m, atol=1e-9)
    with pytest.raises(RuntimeError, match="not affine"):
        affine_fit(src, affine_apply(m, src) + np.c_[src[:, 0] ** 2 / 1e3, src[:, 1] * 0])


def test_write_stage_is_atomic(tmp_path):
    def broken(d):
        (d / "mif_to_he.json").write_text("{}")
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        write_stage(tmp_path, "nonrigid", broken)
    assert list(tmp_path.iterdir()) == []

    write_stage(tmp_path, "rigid", lambda d: (d / "mif_to_he.json").write_text("{}"))
    assert [p.name for p in tmp_path.iterdir()] == ["rigid"]


def test_halve_and_grey_pyramid(tmp_path):
    a = np.random.default_rng(0).integers(0, 60000, (2301, 1203)).astype(np.uint16)
    half = halve(a, chunk_rows=100)
    assert half.shape == (1151, 602) and half.dtype == np.uint16
    assert half[3, 4] == np.round(a[6:8, 8:10].mean())
    assert half[-1, -1] == np.round(a[-1, -1].astype(float))  # odd edges repeat the last pixel
    write_grey(tmp_path / "g.ome.tif", a, 0.65)
    with tifffile.TiffFile(tmp_path / "g.ome.tif") as tif:
        levels = tif.series[0].levels
        assert [lv.shape for lv in levels] == [(2301, 1203), (1151, 602), (576, 301)]
        np.testing.assert_array_equal(levels[0].asarray(), a)


def test_check_rigid_tolerance():
    placement = np.eye(3)
    placement[:2, :2] = linear(30.0, True)
    placement[:2, 2] = [40.0, 25.0]
    close, far = placement.copy(), placement.copy()
    close[:2, 2] += [0.5, -0.5]
    far[:2, :2] = linear(30.5, True)  # 0.5° off: 1.7 µm at a 200 µm corner
    check_rigid(close, placement, (300, 200), 1.0, tol_um=1.0)
    with pytest.raises(RuntimeError, match="differs from the placement"):
        check_rigid(far, placement, (300, 200), 1.0, tol_um=1.0)
