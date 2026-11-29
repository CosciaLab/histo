"""Tests for he_place.py: coarse mIF-to-H&E placement by density search."""

import json

import numpy as np
import pytest
import tifffile
from he_frames import affine_apply
from he_place import main, search
from skimage.color import hed2rgb

CANVAS_UM = 1500.0
REF_UM, MOV_UM = 2.0, 1.5
# The moving canvas is the reference rotated 90°, mirrored (x -> -x) and shifted 300 µm.
TRUE = np.array([[0.0, -1.0, CANVAS_UM + 300.0], [-1.0, 0.0, CANVAS_UM + 300.0], [0.0, 0.0, 1.0]])
MOV_CANVAS_UM = CANVAS_UM + 600.0


def blobs(xy_um: np.ndarray, seed: int = 0) -> np.ndarray:
    """Tissue-like density at (n, 2) reference µm: Gaussian blobs, also beyond the reference canvas."""
    rng = np.random.default_rng(seed)
    centres = rng.uniform(-200, CANVAS_UM + 200, (80, 2))
    sigmas = rng.uniform(15, 40, 80)
    amps = rng.uniform(0.5, 1.0, 80)
    out = np.zeros(len(xy_um))
    for c, s, a in zip(centres, sigmas, amps, strict=False):
        out += a * np.exp(-((xy_um - c) ** 2).sum(1) / (2 * s**2))
    return out


def render(size_um: float, px_um: float, to_reference=None) -> np.ndarray:
    """The blob density on a size_um square at px_um; to_reference maps the image's µm to reference µm."""
    n = int(size_um / px_um)
    ys, xs = np.mgrid[:n, :n] * px_um
    xy = np.c_[xs.ravel(), ys.ravel()]
    if to_reference is not None:
        xy = affine_apply(to_reference, xy)
    return blobs(xy).reshape(n, n)


def check_matrix(matrix, tol_um=16.0):
    pts = np.random.default_rng(1).uniform(0, CANVAS_UM, (10, 2))
    err = np.linalg.norm(affine_apply(matrix, pts) - affine_apply(TRUE, pts), axis=1)
    assert err.max() < tol_um, err


def test_search_recovers_transform():
    ref = render(CANVAS_UM, REF_UM)
    mov = render(MOV_CANVAS_UM, MOV_UM, np.linalg.inv(TRUE))
    out = search(ref, REF_UM, mov, MOV_UM)
    assert out["method"] == "search"
    check_matrix(out["reference_um_to_moving_um"])
    assert out["mirror"] is True
    assert out["ambiguous"] is False


@pytest.mark.parametrize("uniform", ["reference", "moving"])
def test_ambiguous_flag(uniform):
    ref = render(CANVAS_UM, REF_UM)
    mov = np.full((800, 800), 0.7)
    if uniform == "reference":
        ref, mov = np.ones_like(ref), render(MOV_CANVAS_UM, MOV_UM, np.linalg.inv(TRUE))
    out = search(ref, REF_UM, mov, MOV_UM)
    assert out["ambiguous"] is True
    assert out["gap"] == 0.0
    assert np.asarray(out["reference_um_to_moving_um"]).shape == (3, 3)


@pytest.mark.parametrize("planar", [False, True])
def test_main_reads_dna_channel_and_he_series(tmp_path, planar):
    """End to end: the mIF DNA channel at a pyramid level; the H&E at series_index 1, YXS or SYX."""
    dna = render(CANVAS_UM, REF_UM)
    noise = np.random.default_rng(2).uniform(0, 1, dna.shape)
    mif = (np.stack([noise, noise[::-1], dna]) / dna.max() * 60000).astype(np.uint16)  # DNA is channel 2
    mif_path = tmp_path / "slide.ome.tif"
    with tifffile.TiffWriter(mif_path, ome=True) as tif:
        tif.write(mif, subifds=1, metadata={"axes": "CYX"})
        tif.write(mif[:, ::2, ::2], subfiletype=1)

    h = render(MOV_CANVAS_UM, MOV_UM, np.linalg.inv(TRUE))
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
    n = h.shape[0]
    frame = {"um_per_px": MOV_UM, "series_index": 1, "levels": [[n, n], [n // 2, n // 2]]}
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
    check_matrix(placement["reference_um_to_moving_um"])
    assert (out / "placement.jpg").stat().st_size > 0
