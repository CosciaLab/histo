"""Tests for he_place.py: coarse mIF-to-H&E placement by density search."""

import json

import numpy as np
import pytest
import tifffile
from he_frames import affine_apply
from he_place import hematoxylin, linear, main, search
from skimage.color import hed2rgb

REF_UM, MOV_UM = 2.0, 1.5


def case(ref_wh_um, angle_deg, mirror, shift_um, margin_um):
    """A reference canvas and the true reference-to-moving matrix; the moving canvas fits it plus margin_um."""
    true = np.eye(3)
    true[:2, :2] = linear(angle_deg, mirror)
    corners = np.array([[0, 0], [ref_wh_um[0], 0], [0, ref_wh_um[1]], ref_wh_um]) @ true[:2, :2].T
    true[:2, 2] = shift_um - corners.min(0)
    mov_wh_um = corners.max(0) - corners.min(0) + margin_um
    return {"ref_wh_um": np.array(ref_wh_um, float), "true": true, "mov_wh_um": mov_wh_um, "mirror": mirror}


CASES = {
    # The brief's: rotated 90°, mirrored, shifted 300 µm. It is its own inverse.
    "brief": case((1500.0, 1500.0), 90.0, True, 300.0, 600.0),
    # Not its own inverse, non-square on both sides, unequal shifts: catches an inverted matrix or swapped x, y.
    "oblique": case((1600.0, 900.0), 30.0, False, np.array([250.0, 400.0]), np.array([600.0, 900.0])),
}


def blobs(xy_um: np.ndarray, ref_wh_um, seed: int = 0) -> np.ndarray:
    """Tissue-like density at (n, 2) reference µm: Gaussian blobs, also beyond the reference canvas."""
    rng = np.random.default_rng(seed)
    centres = rng.uniform(-200, np.asarray(ref_wh_um) + 200, (80, 2))
    sigmas = rng.uniform(15, 40, 80)
    amps = rng.uniform(0.5, 1.0, 80)
    out = np.zeros(len(xy_um))
    for c, s, a in zip(centres, sigmas, amps, strict=False):
        out += a * np.exp(-((xy_um - c) ** 2).sum(1) / (2 * s**2))
    return out


def render(c: dict, moving: bool = False) -> np.ndarray:
    """The blob density on the reference canvas at REF_UM, or on the moving canvas at MOV_UM."""
    wh_um, px_um = (c["mov_wh_um"], MOV_UM) if moving else (c["ref_wh_um"], REF_UM)
    nx, ny = (np.asarray(wh_um) / px_um).astype(int)
    ys, xs = np.mgrid[:ny, :nx] * px_um
    xy = np.c_[xs.ravel(), ys.ravel()]
    if moving:
        xy = affine_apply(np.linalg.inv(c["true"]), xy)
    return blobs(xy, c["ref_wh_um"]).reshape(ny, nx)


def check_matrix(matrix, c: dict, tol_um: float = 16.0):
    pts = np.random.default_rng(1).uniform(0, c["ref_wh_um"], (10, 2))
    err = np.linalg.norm(affine_apply(matrix, pts) - affine_apply(c["true"], pts), axis=1)
    assert err.max() < tol_um, err


@pytest.mark.parametrize("name", CASES)
def test_search_recovers_transform(name):
    c = CASES[name]
    out = search(render(c), REF_UM, render(c, moving=True), MOV_UM)
    assert out["method"] == "search"
    check_matrix(out["reference_um_to_moving_um"], c)
    assert out["mirror"] is c["mirror"]
    assert out["ambiguous"] is False


@pytest.mark.parametrize("uniform", ["reference", "moving"])
def test_ambiguous_flag(uniform):
    c = CASES["brief"]
    ref, mov = render(c), np.full((800, 800), 0.7)
    if uniform == "reference":
        ref, mov = np.ones_like(ref), render(c, moving=True)
    out = search(ref, REF_UM, mov, MOV_UM)
    assert out["ambiguous"] is True
    assert out["gap"] == 0.0
    assert np.asarray(out["reference_um_to_moving_um"]).shape == (3, 3)


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("planar", [False, True])
def test_main_reads_dna_channel_and_he_series(tmp_path, planar, name):
    """End to end: the mIF DNA channel at a pyramid level; the H&E at series_index 1, YXS or SYX."""
    c = CASES[name]
    dna = render(c)
    noise = np.random.default_rng(2).uniform(0, 1, dna.shape)
    mif = (np.stack([noise, noise[::-1], dna]) / dna.max() * 60000).astype(np.uint16)  # DNA is channel 2
    mif_path = tmp_path / "slide.ome.tif"
    with tifffile.TiffWriter(mif_path, ome=True) as tif:
        tif.write(mif, subifds=1, metadata={"axes": "CYX"})
        tif.write(mif[:, ::2, ::2], subfiletype=1)

    h = render(c, moving=True)
    rgb = (hed2rgb(np.stack([h / h.max(), np.zeros_like(h), np.zeros_like(h)], -1)) * 255).astype(np.uint8)
    kw, meta = {"photometric": "rgb"}, {"axes": "YXS"}
    if planar:
        rgb, kw, meta = rgb.transpose(2, 0, 1).copy(), kw | {"planarconfig": "separate"}, {"axes": "SYX"}
    half = rgb[:, ::2, ::2] if planar else rgb[::2, ::2]
    he_path = tmp_path / "he.ome.tif"
    with tifffile.TiffWriter(he_path, ome=True) as tif:
        tif.write(np.zeros((16, 16, 3), np.uint8), photometric="rgb", metadata={"axes": "YXS"})
        tif.write(rgb, subifds=1, metadata=meta, **kw)
        tif.write(half, subfiletype=1, **kw)
    sizes = [a.shape[-2:] if planar else a.shape[:2] for a in (rgb, half)]  # (rows, cols)
    frame = {"um_per_px": MOV_UM, "series_index": 1, "levels": [[cols, rows] for rows, cols in sizes]}
    (tmp_path / "he_frame.json").write_text(json.dumps(frame))

    out = tmp_path / "out"
    main(
        [
            "--mif", str(mif_path), "--dna-index", "2", "--mif-um", str(REF_UM),
            "--he", str(he_path), "--frame", str(tmp_path / "he_frame.json"), "--out", str(out),
        ]
    )  # fmt: skip
    placement = json.loads((out / "placement.json").read_text())
    assert {"reference_um_to_moving_um", "gap", "ambiguous", "method"} <= placement.keys()
    check_matrix(placement["reference_um_to_moving_um"], c)
    assert (out / "placement.jpg").stat().st_size > 0


def test_hematoxylin_reads_unscanned_black_as_background():
    rgb = np.array([[[0, 0, 0], [255, 255, 255], [60, 30, 120]]], np.uint8)
    h = hematoxylin(rgb)
    assert h[0, 0] == h[0, 1]  # black as white, not as maximal stain
    assert h[0, 2] > h[0, 1]
    assert (rgb[0, 0] == 0).all()  # the caller's array is untouched
