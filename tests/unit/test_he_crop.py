"""Tests for he_crop.py: Coreograph core boxes, the H&E window and the core-to-crop map."""

import json

import numpy as np
import pytest
import tifffile
from he_crop import (
    core_box,
    core_number,
    core_to_crop,
    crop_window,
    halve,
    main,
    read_centroid,
    read_window,
    write_crop,
)
from he_frames import affine_apply


@pytest.mark.parametrize(
    "name, number",
    [
        ("S_core012.ome.tif", 12),
        ("S_core003.tif", 3),
        # BACKSUB's ext.prefix appends _backsub to the core id.
        ("S_core001_backsub.ome.tif", 1),
        # The core id is {slide}_core###, so the last match is the core's.
        ("tma_core001_x_core002_backsub.ome.tif", 2),
    ],
)
def test_core_number(name, number):
    assert core_number(name) == number


def test_core_number_refuses_a_slide():
    with pytest.raises(SystemExit, match="not a Coreograph core"):
        core_number("S_corefile.ome.tif")


def coreograph_cut(centroid_yx, diam, slide_hw):
    """UNetCoreograph 2.4.6's cut (UNetCoreograph.py, "segmenting each core"): (y slice, x slice)."""
    (cy, cx), (sh, sw) = centroid_yx, slide_hw
    x = cx - diam / 2
    x_lim = min(x + diam, sw)
    x = max(x, 0)
    y = cy - diam / 2
    y_lim = min(y + diam, sh)
    y = max(y, 0)
    return slice(int(round(y)), int(round(y_lim))), slice(int(round(x)), int(round(x_lim)))


def rotation(angle_deg, shift):
    a = np.deg2rad(angle_deg)
    return np.array([[np.cos(a), -np.sin(a), shift[0]], [np.sin(a), np.cos(a), shift[1]], [0, 0, 1]])


def write_he(path, rgb, layout, tile=(64, 64)):
    """A pyramidal OME-TIFF H&E as series 1 (series 0 a dummy, as with a label image first)."""
    kw, meta = {"photometric": "rgb"}, {"axes": "YXS"}
    if tile:
        kw["tile"] = tile
    data = rgb
    if layout == "SYX":
        data, kw, meta = rgb.transpose(2, 0, 1).copy(), kw | {"planarconfig": "separate"}, {"axes": "SYX"}
    half = data[:, ::2, ::2] if layout == "SYX" else data[::2, ::2]
    with tifffile.TiffWriter(path, ome=True) as tif:
        tif.write(np.zeros((16, 16, 3), np.uint8), photometric="rgb", metadata={"axes": "YXS"})
        tif.write(data, subifds=1, compression="zlib", metadata=meta, **kw)
        tif.write(half, subfiletype=1, compression="zlib", **kw)


def frame_for(rgb, he_um):
    h, w = rgb.shape[:2]
    return {"um_per_px": he_um, "width_px": w, "height_px": h, "series_index": 1, "levels": [[w, h]]}


# Slide (h, w), Coreograph's core diameter, centroids (y, x): inside, a .5 tie, clipped
# top-left, clipped bottom-right; and a slide narrower than a core (clipped on both sides).
CUTS = {
    "inside_and_edges": ((700, 1000), 96, [(300.37, 480.62), (200.0, 600.5), (20.4, 15.5), (690.25, 985.75)]),
    "narrower_than_core": ((80, 1000), 96, [(40.2, 300.7), (39.5, 960.1)]),
}


@pytest.mark.parametrize("case", CUTS)
def test_core_box_matches_pixels(tmp_path, case):
    slide_hw, diam, centroids = CUTS[case]
    slide = np.random.default_rng(0).integers(0, 60000, (2, *slide_hw), dtype=np.uint16)
    # Coreograph writes Y-X centroids in full-resolution pixels with 5 decimals; core n is row n-1.
    np.savetxt(tmp_path / "S_centroids.txt", centroids, fmt="%10.5f")
    for n, centroid in enumerate(centroids, 1):
        ys, xs = coreograph_cut(centroid, diam, slide_hw)
        core = slide[:, ys, xs]
        box = core_box(read_centroid(tmp_path / "S_centroids.txt", n), core.shape[:0:-1], slide_hw[::-1])
        assert box == [xs.start, ys.start, xs.stop - xs.start, ys.stop - ys.start]
        x, y, w, h = box
        np.testing.assert_array_equal(slide[:, y : y + h, x : x + w], core)


def test_whole_slide_box():
    assert core_box(None, (900, 400), (900, 400)) == [0, 0, 900, 400]


def test_crop_margin():
    identity = np.eye(3)
    # Equal pixel sizes keep the numbers whole: 500 µm is 1000 px of 0.5 µm.
    origin, size = crop_window([3000, 2000, 1000, 600], identity, 0.5, 0.5, 500, (20000, 10000))
    assert (origin, size) == ([2000, 1000], [3000, 2600])
    # Near the H&E edges, the window is clipped to the H&E.
    origin, size = crop_window([300, 9000, 1000, 600], identity, 0.5, 0.5, 500, (20000, 10000))
    assert (origin, size) == ([0, 8000], [2300, 2000])
    # Mapped wholly outside the H&E: one H&E pixel at the nearest corner, flagged by a zero size.
    origin, size = crop_window([3000, 2000, 1000, 600], identity, 0.5, 0.5, 500, (500, 400))
    assert (origin, size) == ([499, 399], [0, 0])


def test_crop_window_rotated():
    # 30° and unequal shifts, not its own inverse; mIF 0.65 µm, H&E 0.25 µm.
    placement = rotation(30, (1200.0, 300.0))
    box, mif_um, he_um, margin = [400, 250, 300, 180], 0.65, 0.25, 40.0
    origin, size = crop_window(box, placement, mif_um, he_um, margin, (100000, 80000))
    x, y, w, h = box
    edges = np.array([[x, y], [x + w, y], [x, y + h], [x + w, y + h]], float) - 0.5
    mapped = affine_apply(placement, edges * mif_um) / he_um
    lo, hi = mapped.min(0) - margin / he_um, mapped.max(0) + margin / he_um
    # The smallest set of whole H&E pixels (pixel i spans i ± 0.5) covering the mapped box plus margin.
    assert origin == np.floor(lo + 0.5).astype(int).tolist()
    assert (np.array(origin) + size - 1).tolist() == np.ceil(hi - 0.5).astype(int).tolist()


def test_core_to_crop_composition():
    placement = rotation(30, (1200.0, 300.0))
    box, mif_um, he_um, origin = [400, 250, 300, 180], 0.65, 0.25, [5100, 2400]
    matrix = core_to_crop(box, placement, mif_um, he_um, origin)
    core_px = np.array([[0, 0], [299, 0], [0, 179], [17, 123]], float)
    # Written out by hand: core px -> slide µm -> H&E µm -> crop µm.
    slide_um = (core_px + [400, 250]) * 0.65
    a = np.deg2rad(30)
    he = np.c_[
        np.cos(a) * slide_um[:, 0] - np.sin(a) * slide_um[:, 1] + 1200,
        np.sin(a) * slide_um[:, 0] + np.cos(a) * slide_um[:, 1] + 300,
    ]
    expected = he - np.array([5100, 2400]) * 0.25
    np.testing.assert_allclose(affine_apply(matrix, core_px * mif_um), expected, atol=1e-9)


@pytest.mark.parametrize("layout, tile", [("YXS", (64, 64)), ("SYX", (64, 64)), ("YXS", None)])
def test_read_window(tmp_path, layout, tile):
    rgb = np.random.default_rng(1).integers(0, 256, (300, 437, 3), dtype=np.uint8)
    write_he(tmp_path / "he.ome.tif", rgb, layout, tile)
    frame = frame_for(rgb, 0.5)
    for origin, size in [([0, 0], [437, 300]), ([70, 130], [101, 33]), ([400, 280], [37, 20])]:
        window = read_window(tmp_path / "he.ome.tif", frame, origin, size)
        (x, y), (w, h) = origin, size
        np.testing.assert_array_equal(window, rgb[y : y + h, x : x + w])


def drop_first_tile(path):
    """Make the H&E's first level-0 tile sparse (zero bytes), as an unscanned area can be."""
    with tifffile.TiffFile(path, mode="r+b") as tif:
        tag = tif.series[1].levels[0].pages[0].tags["TileByteCounts"]
        tag.overwrite((0, *tag.value[1:]))


def test_read_window_fills_sparse_tiles_white(tmp_path):
    rgb = np.full((128, 128, 3), 100, np.uint8)
    write_he(tmp_path / "he.ome.tif", rgb, "YXS")
    drop_first_tile(tmp_path / "he.ome.tif")
    window = read_window(tmp_path / "he.ome.tif", frame_for(rgb, 0.5), [32, 32], [64, 64])
    assert (window[:32, :32] == 255).all()  # the sparse tile
    assert (window[32:, 32:] == 100).all()


@pytest.mark.parametrize("shape", [(7, 9, 3), (8, 6, 3), (2049, 5, 3), (1, 1, 3)])
def test_halve_matches_mean_and_round(shape):
    a = np.random.default_rng(4).integers(0, 256, shape, dtype=np.uint8)
    a[0, 0] = [255, 0, 1]  # ties and extremes
    a.flat[-3:] = 255
    # The first implementation: edge-pad odd sides, mean of 2×2 blocks, round half to even.
    p = np.pad(a, ((0, a.shape[0] % 2), (0, a.shape[1] % 2), (0, 0)), mode="edge")
    expected = p.reshape(p.shape[0] // 2, 2, p.shape[1] // 2, 2, 3).mean((1, 3)).round().astype(np.uint8)
    np.testing.assert_array_equal(halve(a, chunk_rows=1024), expected)


def test_write_crop(tmp_path):
    rgb = np.random.default_rng(2).integers(0, 256, (700, 1100, 3), dtype=np.uint8)
    write_crop(tmp_path / "he_crop.ome.tif", rgb, 0.25)
    with tifffile.TiffFile(tmp_path / "he_crop.ome.tif") as tif:
        series = tif.series[0]
        assert series.axes == "YXS" and len(series.levels) == 3
        np.testing.assert_array_equal(series.asarray(), rgb)
        np.testing.assert_array_equal(series.levels[1].asarray(), halve(rgb))
        pixels = tifffile.xml2dict(tif.ome_metadata)["OME"]["Image"]["Pixels"]
    assert pixels["PhysicalSizeX"] == pixels["PhysicalSizeY"] == 0.25


@pytest.mark.parametrize("layout", ["YXS", "SYX"])
def test_main_tma_core(tmp_path, layout):
    """A placed H&E rendered from the slide: each core pixel lands on the crop pixel of its own value."""
    mif_um, he_um = 1.0, 0.5
    rng = np.random.default_rng(3)
    blocks = rng.integers(1, 256, (38, 50), dtype=np.uint8)
    slide = np.kron(blocks, np.ones((8, 8), np.uint8))[:300]  # (300, 400): 8 px blocks, so sampling is exact
    placement = rotation(30, (200.0, 80.0))  # the slide fits in 600 x 620 µm of H&E
    he_hw = (1240, 1200)
    jj, ii = np.mgrid[: he_hw[0], : he_hw[1]]
    he_xy = np.c_[ii.ravel(), jj.ravel()] * he_um
    sx, sy = np.rint(affine_apply(np.linalg.inv(placement), he_xy) / mif_um).astype(int).T
    inside = (sx >= 0) & (sx < 400) & (sy >= 0) & (sy < 300)
    grey = np.zeros(sx.size, np.uint8)
    grey[inside] = slide[sy[inside], sx[inside]]
    rgb = np.repeat(grey.reshape(he_hw)[..., None], 3, axis=2)
    write_he(tmp_path / "he.ome.tif", rgb, layout)
    (tmp_path / "he_frame.json").write_text(json.dumps(frame_for(rgb, he_um)))
    (tmp_path / "placement.json").write_text(json.dumps({"reference_um_to_moving_um": placement.tolist()}))

    centroids = [(60.0, 60.0), (150.3, 220.6)]  # core 2 is the one cut
    np.savetxt(tmp_path / "S_centroids.txt", centroids, fmt="%10.5f")
    ys, xs = coreograph_cut(centroids[1], 96, slide.shape)
    core = np.stack([slide[ys, xs], slide[ys, xs]])
    tifffile.imwrite(tmp_path / "S_core002.ome.tif", core, ome=True, metadata={"axes": "CYX"})
    tifffile.imwrite(tmp_path / "S.ome.tif", np.stack([slide, slide]), ome=True, metadata={"axes": "CYX"})

    out = tmp_path / "out"
    main(
        [
            "--core", str(tmp_path / "S_core002.ome.tif"), "--slide", str(tmp_path / "S.ome.tif"),
            "--mif-um", str(mif_um), "--centroids", str(tmp_path / "S_centroids.txt"),
            "--placement", str(tmp_path / "placement.json"), "--he", str(tmp_path / "he.ome.tif"),
            "--frame", str(tmp_path / "he_frame.json"), "--margin-um", "20", "--out", str(out),
        ]
    )  # fmt: skip
    crop_json = json.loads((out / "crop.json").read_text())
    assert crop_json["core_box_slide_px"] == [xs.start, ys.start, 96, 96]
    assert crop_json["he_origin_px"][0] > 0 and crop_json["he_origin_px"][1] > 0
    crop = tifffile.imread(out / "he_crop.ome.tif")
    assert crop.shape == (*crop_json["he_size_px"][::-1], 3)

    # Block centres of the core, through mif_core_to_he_crop_um, to crop pixels.
    cy, cx = np.mgrid[: core.shape[1], : core.shape[2]]
    pick = ((cy + ys.start) % 8 == 4) & ((cx + xs.start) % 8 == 4)
    core_xy = np.c_[cx[pick], cy[pick]].astype(float)
    crop_xy = np.rint(affine_apply(crop_json["mif_core_to_he_crop_um"], core_xy * mif_um) / he_um).astype(int)
    np.testing.assert_array_equal(crop[crop_xy[:, 1], crop_xy[:, 0], 0], core[0][pick])


def test_main_whole_slide(tmp_path):
    rgb = np.full((200, 300, 3), 200, np.uint8)
    rgb[:20, :30] = 0  # unscanned: white in the crop
    rgb[20:30, :30] = [0, 0, 1]  # not pure black: kept
    write_he(tmp_path / "he.ome.tif", rgb, "YXS")
    (tmp_path / "he_frame.json").write_text(json.dumps(frame_for(rgb, 1.0)))
    (tmp_path / "placement.json").write_text(json.dumps({"reference_um_to_moving_um": np.eye(3).tolist()}))
    tifffile.imwrite(tmp_path / "slide.ome.tif", np.zeros((2, 50, 80), np.uint16), ome=True)
    main(
        [
            "--core", str(tmp_path / "slide.ome.tif"), "--slide", str(tmp_path / "slide.ome.tif"), "--mif-um", "1.0",
            "--placement", str(tmp_path / "placement.json"), "--he", str(tmp_path / "he.ome.tif"),
            "--frame", str(tmp_path / "he_frame.json"), "--margin-um", "10", "--out", str(tmp_path),
        ]
    )  # fmt: skip
    crop_json = json.loads((tmp_path / "crop.json").read_text())
    assert crop_json["core_box_slide_px"] == [0, 0, 80, 50]
    assert crop_json["he_origin_px"] == [0, 0] and crop_json["he_size_px"] == [90, 60]
    crop = tifffile.imread(tmp_path / "he_crop.ome.tif")
    assert (crop[:20, :30] == 255).all()
    assert (crop[20:30, :30] == [0, 0, 1]).all()
    assert (crop[30:, 30:] == 200).all()
