"""Tests for growing Coreograph core labels into disjoint regions (core_regions.py)."""

import json

import numpy as np
import pytest
import tifffile
from core_regions import background_level, crop_needed_px, grow_labels, main
from skimage.measure import points_in_poly, regionprops

R = 10
D = 2 * R


def discs(centres, r, shape):
    yy, xx = np.mgrid[: shape[0], : shape[1]]
    labels = np.zeros(shape, dtype=np.int32)
    for i, (cy, cx) in enumerate(centres, start=1):
        labels[(yy - cy) ** 2 + (xx - cx) ** 2 <= r**2] = i
    return labels


def grid(spacing_d, n=3):
    """n x n discs of radius R, centres spacing_d * D apart, with room to grow by D."""
    step = spacing_d * D
    margin = 2 * D
    centres = [(round(margin + i * step), round(margin + j * step)) for i in range(n) for j in range(n)]
    size = round(2 * margin + (n - 1) * step) + 1
    return discs(centres, R, (size, size)), centres


@pytest.mark.parametrize("spacing_d", [1.0, 1.18, 1.5])
def test_grow_keeps_disjoint_on_tight_grid(spacing_d):
    labels, centres = grid(spacing_d)
    grown = grow_labels(labels, R)
    assert set(np.unique(grown)) == set(np.unique(labels))
    assert np.array_equal(grown[labels > 0], labels[labels > 0])
    for i, (cy, cx) in enumerate(centres, start=1):
        assert grown[cy, cx] == i


def test_grow_stops_at_cap():
    labels = discs([(50, 50)], R, (100, 100))
    grown = grow_labels(labels, 5)
    assert (grown == 1).sum() == pytest.approx(np.pi * 15**2, rel=0.05)


def test_split_core_stays_two_regions():
    labels = discs([(50, 50)], R, (100, 100))
    labels[:, 50:][labels[:, 50:] == 1] = 2
    grown = grow_labels(labels, R)
    assert set(np.unique(grown)) == {0, 1, 2}
    # One label image out, so the two regions cannot intersect; both keep their half.
    assert np.array_equal(grown[labels > 0], labels[labels > 0])
    for i in (1, 2):
        assert (grown == i).sum() > (labels == i).sum()


def test_crop_needed_px_grid():
    labels, _ = grid(1.18)
    # +2: edge cores grow outward to the cap, and the far box edge (max+1) adds one pixel.
    assert 1.18 * D <= crop_needed_px(labels, 0.5 * D) <= 2 * D + 2


def test_crop_needed_px_empty():
    assert crop_needed_px(np.zeros((50, 50), dtype=np.int32), 10) == 0.0


# --- CLI: map regions into Coreograph's crops -------------------------------------------

K = 2
S = 2**K
SLIDE_HW = (402, 483)
LABEL_HW = (SLIDE_HW[0] >> K, SLIDE_HW[1] >> K)
# Core 1 is larger and touches the top-left edge; core 4 touches the bottom-right edge.
CORES = [((12, 12), 12), ((12, 45), 10), ((45, 30), 10), ((89, 109), 10)]


def core_labels():
    yy, xx = np.mgrid[: LABEL_HW[0], : LABEL_HW[1]]
    labels = np.zeros(LABEL_HW, dtype=np.uint16)
    for i, ((cy, cx), r) in enumerate(CORES, start=1):
        labels[(yy - cy) ** 2 + (xx - cx) ** 2 <= r**2] = i
    return labels


def coreograph_slices(c, d, dims):
    """UNetCoreograph.py 2.4.6 L1120-1136 for one core: (yslice, xslice)."""
    out = []
    for axis in (0, 1):
        lo = c[axis] - d / 2
        hi = lo + d
        if hi > dims[axis]:
            hi = dims[axis]
        if lo < 0:
            lo = 0
        out.append(slice(round(lo), round(hi)))
    return out


def write_tma(tmp_path, d=160, labels_dtype=np.uint16):
    """Slide pyramid, k=2 labels, Coreograph's centroids and core crops; returns CLI argv."""
    labels = core_labels()
    full = np.kron(labels > 0, np.ones((S, S))).astype(np.uint16) * 1000
    full = np.pad(full, ((0, SLIDE_HW[0] - full.shape[0]), (0, SLIDE_HW[1] - full.shape[1])))
    full = np.stack([np.zeros_like(full), full])
    slide = tmp_path / "S.ome.tif"
    with tifffile.TiffWriter(slide, ome=True) as tw:
        meta = {"axes": "CYX", "PhysicalSizeX": 0.65, "PhysicalSizeY": 0.65}
        tw.write(full, subifds=2, metadata=meta)
        tw.write(full[:, ::2, ::2], subfiletype=1)
        tw.write(full[:, ::4, ::4][:, : LABEL_HW[0], : LABEL_HW[1]], subfiletype=1)
    tifffile.imwrite(tmp_path / "L.tif", labels.astype(labels_dtype))
    centroids = np.array([p.centroid for p in regionprops(labels)]) / (1 / 2**K)
    np.savetxt(tmp_path / "C.txt", centroids, fmt="%10.5f")
    cores = []
    for n, c in enumerate(centroids, start=1):
        ys, xs = coreograph_slices(c, d, SLIDE_HW)
        cores.append(tmp_path / f"S_core{n:03d}.ome.tif")
        tifffile.imwrite(cores[-1], full[:, ys, xs], ome=True, metadata={"axes": "CYX"})
    return [
        "--labels", str(tmp_path / "L.tif"),
        "--centroids", str(tmp_path / "C.txt"),
        "--slide", str(slide),
        "--cores", *map(str, cores),
        "--prefix", "S",
        "--channel", "1",
    ]  # fmt: skip


def run(tmp_path, monkeypatch, argv):
    monkeypatch.chdir(tmp_path)
    main(argv)
    regions = {
        n: json.loads((tmp_path / f"S_core{n:03d}_region.json").read_text()) for n in range(1, len(CORES) + 1)
    }
    return regions, json.loads((tmp_path / "S_core_regions.json").read_text())


@pytest.mark.parametrize("d", [160, 110])
def test_origins_reproduce_coreograph(tmp_path, monkeypatch, d):
    regions, _ = run(tmp_path, monkeypatch, write_tma(tmp_path, d))
    centroids = np.loadtxt(tmp_path / "C.txt")
    for n, c in enumerate(centroids, start=1):
        ys, xs = coreograph_slices(c, d, SLIDE_HW)
        assert regions[n]["origin_yx"] == [ys.start, xs.start]
        assert regions[n]["crop_hw"] == [ys.stop - ys.start, xs.stop - xs.start]
    # The edge cores' crops are cut by the slide on both sides.
    assert regions[1]["origin_yx"] == [0, 0] and regions[1]["crop_hw"][0] < d
    assert regions[4]["origin_yx"][0] + regions[4]["crop_hw"][0] == SLIDE_HW[0]


def test_polygon_contains_label_and_excludes_neighbours(tmp_path, monkeypatch):
    regions, _ = run(tmp_path, monkeypatch, write_tma(tmp_path))
    labels = core_labels()
    polys = {
        n: [np.array(p) + np.array(r["origin_yx"][::-1]) for p in r["polygons"]] for n, r in regions.items()
    }
    for n in regions:
        # Label pixel centres in full-res (x, y).
        yy, xx = np.nonzero(labels == n)
        pts = np.column_stack([(xx + 0.5) * S, (yy + 0.5) * S])
        for m, ps in polys.items():
            inside = np.any([points_in_poly(pts, p) for p in ps], axis=0)
            assert inside.all() if m == n else not inside.any(), (n, m)


def test_clipped_only_when_label_cut(tmp_path, monkeypatch, capsys):
    # d=110 cuts every grown margin (~80 px from the centre) but no label.
    _, slide = run(tmp_path, monkeypatch, write_tma(tmp_path, 110))
    assert slide["clipped"] == []
    assert "WARNING" not in capsys.readouterr().err
    # d=96 cuts core 1 (radius 12 at k, 52 px at full res from its centre); the rest still fit.
    regions, slide = run(tmp_path, monkeypatch, write_tma(tmp_path, 96))
    assert slide["clipped"] == [1]
    assert [n for n, r in regions.items() if r["clipped"]] == [1]
    assert "WARNING S: cores [1] are clipped by their crop" in capsys.readouterr().err


def test_count_mismatch_exits(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    argv.remove(str(tmp_path / "S_core004.ome.tif"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="3 core files"):
        main(argv)


def test_uint8_over_255_exits(tmp_path, monkeypatch):
    argv = write_tma(tmp_path, labels_dtype=np.uint8)
    np.savetxt(tmp_path / "C.txt", np.ones((256, 2)), fmt="%10.5f")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="uint8"):
        main(argv)


def test_shape_mismatch_exits(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    core = tmp_path / "S_core002.ome.tif"
    with tifffile.TiffFile(core) as tif:
        h, w = tif.series[0].shape[-2:]
    tifffile.imwrite(core, np.zeros((2, h, w + 5), np.uint16), ome=True, metadata={"axes": "CYX"})
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="crop rule may have changed"):
        main(argv)


def test_scale_mismatch_exits(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    tifffile.imwrite(tmp_path / "L.tif", np.pad(core_labels(), ((0, 0), (0, 5))))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="power of 2"):
        main(argv)


def test_outputs_written(tmp_path, monkeypatch):
    regions, slide = run(tmp_path, monkeypatch, write_tma(tmp_path))
    for n, r in regions.items():
        assert set(r) == {"core", "origin_yx", "crop_hw", "clipped", "polygons"}
        assert r["core"] == n
        assert len(r["polygons"]) == 1 and len(r["polygons"][0][0]) == 2
    assert slide["scale"] == S
    assert slide["crop_px"] == 160
    assert slide["n_cores"] == len(CORES)
    # Median of three radius-10 discs (317 px) and one radius-12 disc, in full-res px.
    assert slide["median_diameter_px"] == pytest.approx(2 * np.sqrt(317 / np.pi) * S)
    png = tmp_path / "S_core_regions.png"
    assert png.stat().st_size > 0
    from matplotlib.image import imread

    assert max(imread(png).shape[:2]) <= 1024


@pytest.mark.parametrize(
    "shapes,label_hw,expected",
    [
        ([(402, 483), (201, 241), (100, 120)], (100, 120), 2),
        ([(402, 483), (201, 241), (100, 120)], (101, 120), 1),
        # Nothing but level 0 fits: the smallest level, never a full-res read.
        ([(402, 483), (201, 241)], (300, 300), 1),
        ([(402, 483)], (100, 120), None),
    ],
)
def test_background_level(shapes, label_hw, expected):
    assert background_level(shapes, label_hw) == expected
