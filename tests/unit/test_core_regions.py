"""Tests for growing Coreograph core labels into disjoint regions (core_regions.py)."""

import json
import re

import numpy as np
import pytest
import tifffile
from core_regions import (
    background_level,
    crop_needed_px,
    crop_size_px,
    grow_labels,
    image_hw,
    main,
    other_cores_in_cropbox,
)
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


def test_neighbour_centre_inside_crop_is_listed():
    c = np.array([[100, 100], [100, 140], [400, 400]], float)
    origins = [[50, 50], [50, 90], [350, 350]]
    hws = [[100, 100]] * 3
    assert other_cores_in_cropbox(c, origins, hws) == [[2], [1], []]


def test_edge_is_exclusive():
    """A centroid exactly at origin + crop_hw is outside; one at origin is inside."""
    c = np.array([[0, 0], [100, 50], [50, 100], [0, 99]], float)
    assert other_cores_in_cropbox(c, [[0, 0]] * 4, [[100, 100]] * 4)[0] == [4]


def test_crop_needed_px_empty():
    assert crop_needed_px(np.zeros((50, 50), dtype=np.int32), 10) == 0.0


# --- CLI: map regions into Coreograph's crops -------------------------------------------

K = 3
S = 2**K
SLIDE_HW = (805, 966)
LABEL_HW = (SLIDE_HW[0] >> K, SLIDE_HW[1] >> K)
# (centre, radius) in label pixels. Core 1 is larger and at the top-left edge, core 3 is
# isolated, core 4 is at the bottom-right edge.
CORES = [((12, 12), 12), ((12, 45), 10), ((60, 60), 10), ((89, 109), 10)]


def full_res_cores():
    """Core ids drawn at full resolution, discs centred on label pixel centres (i * S)."""
    yy, xx = np.mgrid[: SLIDE_HW[0], : SLIDE_HW[1]]
    full = np.zeros(SLIDE_HW, dtype=np.uint16)
    for i, ((cy, cx), r) in enumerate(CORES, start=1):
        full[(yy - cy * S) ** 2 + (xx - cx * S) ** 2 <= (r * S) ** 2] = i
    return full


def core_labels():
    """Coreograph's labels: nearest-neighbour halvings, so label pixel i is full-res pixel i * S."""
    return full_res_cores()[::S, ::S][: LABEL_HW[0], : LABEL_HW[1]]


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


def write_tma(tmp_path, d=320, labels_dtype=np.uint16):
    """Slide pyramid (channel 0: core ids, 1: tissue), k=3 labels, centroids, crops; CLI argv."""
    ids = full_res_cores()
    full = np.stack([ids, (ids > 0).astype(np.uint16) * 1000])
    slide = tmp_path / "S.ome.tif"
    with tifffile.TiffWriter(slide, ome=True) as tw:
        meta = {"axes": "CYX", "PhysicalSizeX": 0.65, "PhysicalSizeY": 0.65}
        tw.write(full, subifds=3, metadata=meta)
        for j in (1, 2, 3):
            tw.write(full[:, :: 2**j, :: 2**j][:, : SLIDE_HW[0] >> j, : SLIDE_HW[1] >> j], subfiletype=1)
    labels = core_labels()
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


def test_crop_size_px_every_crop_clipped():
    """test17 K10a subset: all four crops are cut by the slide, so no file is 9856 px on a side."""
    centroids = np.array([[3366.11672, 3673.13627], [2789.44592, 11549.51608], [8653.93559, 4570.07604],
                          [9501.18523, 12094.97153]])  # fmt: skip
    shapes = [(8294, 8601), (7717, 8422), (9400, 9498), (8553, 7877)]
    assert crop_size_px(centroids, shapes, (13126, 15044)) == 9856
    for c, hw in zip(centroids, shapes, strict=True):
        ys, xs = coreograph_slices(c, 9856, (13126, 15044))
        assert (ys.stop - ys.start, xs.stop - xs.start) == hw


# d=1000: wider than the slide's height and every crop cut on x too, so no crop shows d.
@pytest.mark.parametrize("d", [320, 220, 1000])
def test_origins_reproduce_coreograph(tmp_path, monkeypatch, d):
    regions, slide = run(tmp_path, monkeypatch, write_tma(tmp_path, d))
    assert slide["crop_px"] == d
    centroids = np.loadtxt(tmp_path / "C.txt")
    for n, c in enumerate(centroids, start=1):
        ys, xs = coreograph_slices(c, d, SLIDE_HW)
        assert regions[n]["origin_yx"] == [ys.start, xs.start]
        assert regions[n]["crop_hw"] == [ys.stop - ys.start, xs.stop - xs.start]
    # The edge cores' crops are cut by the slide on both sides.
    assert regions[1]["origin_yx"] == [0, 0] and regions[1]["crop_hw"][0] < d
    assert regions[4]["origin_yx"][0] + regions[4]["crop_hw"][0] == SLIDE_HW[0]


def test_polygon_holds_its_tissue_and_no_neighbours(tmp_path, monkeypatch):
    # d=400: crops 1 and 2 each hold part of the other core, so exclusion inside a crop is tested.
    regions, _ = run(tmp_path, monkeypatch, write_tma(tmp_path, 400))
    ids_full = full_res_cores()
    neighbour_in_crop = False
    for n, r in regions.items():
        # Containment: core n's tissue, read from its own TIFF (channel 0 = core id).
        with tifffile.TiffFile(tmp_path / f"S_core{n:03d}.ome.tif") as tif:
            ids = tif.asarray()[0]
        neighbour_in_crop |= bool(np.any((ids > 0) & (ids != n)))
        yy, xx = np.nonzero(ids == n)
        inside = np.any([points_in_poly(np.column_stack([xx, yy]), p) for p in r["polygons"]], axis=0)
        assert inside.all(), n
        # Exclusion: no other core's tissue anywhere on the slide, polygons in slide coordinates.
        polys = [np.array(p) + np.array(r["origin_yx"][::-1]) for p in r["polygons"]]
        yy, xx = np.nonzero((ids_full > 0) & (ids_full != n))
        pts = np.column_stack([xx, yy])
        assert not np.any([points_in_poly(pts, p) for p in polys]), n
    assert neighbour_in_crop


def test_other_cores_in_wide_crops(tmp_path, monkeypatch):
    # d=1000: core 3's crop holds every centre; core 4's crop reaches core 3 only.
    regions, slide = run(tmp_path, monkeypatch, write_tma(tmp_path, 1000))
    assert regions[3]["other_cores_in_crop"] == [1, 2, 4]
    assert regions[4]["other_cores_in_crop"] == [3]
    assert slide["with_other_cores"] == [1, 2, 3, 4]


def test_polygon_centred_on_tissue(tmp_path, monkeypatch):
    """Isolated core 3: polygon mean vertex is the tissue's centre; +s/2 would miss by 4 px."""
    regions, _ = run(tmp_path, monkeypatch, write_tma(tmp_path))
    r = regions[3]
    with tifffile.TiffFile(tmp_path / "S_core003.ome.tif") as tif:
        ids = tif.asarray()[0]
    yy, xx = np.nonzero(ids == 3)
    (poly,) = r["polygons"]
    mean_xy = np.mean(np.array(poly)[:-1], axis=0)  # closed contour: last vertex repeats the first
    assert mean_xy == pytest.approx([xx.mean(), yy.mean()], abs=1)
    centroid_yx = np.loadtxt(tmp_path / "C.txt")[2]
    assert mean_xy[::-1] == pytest.approx(centroid_yx - r["origin_yx"], abs=1)


def test_clipped_only_when_label_cut(tmp_path, monkeypatch, capsys):
    # d=220 cuts every grown margin (~160 px from the centre) but no label.
    _, slide = run(tmp_path, monkeypatch, write_tma(tmp_path, 220))
    assert slide["clipped"] == []
    assert "WARNING" not in capsys.readouterr().err
    # d=184 cuts core 1 (radius 12 at k, reaches 100 px from its centre); the rest still fit.
    regions, slide = run(tmp_path, monkeypatch, write_tma(tmp_path, 184))
    assert slide["clipped"] == [1]
    assert [n for n, r in regions.items() if r["clipped"]] == [1]
    assert "WARNING S: cores [1] are clipped by their crop" in capsys.readouterr().err


def test_count_mismatch_exits(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    argv.remove(str(tmp_path / "S_core004.ome.tif"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="3 core files"):
        main(argv)


def test_swapped_centroids_exit(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    c = np.loadtxt(tmp_path / "C.txt")
    np.savetxt(tmp_path / "C.txt", c[[1, 0, 2, 3]], fmt="%10.5f")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match=r"do not match.*core 1 \d+ px, core 2 \d+ px$"):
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


def test_shape_mismatch_names_only_bad_core(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    core = tmp_path / "S_core003.ome.tif"
    with tifffile.TiffFile(core) as tif:
        h, w = tif.series[0].shape[-2:]
    tifffile.imwrite(core, np.zeros((2, h + 20, w + 40), np.uint16), ome=True, metadata={"axes": "CYX"})
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert re.findall(r"core (\d+):", str(exc.value)) == ["3"]


def test_scale_mismatch_exits(tmp_path, monkeypatch):
    argv = write_tma(tmp_path)
    tifffile.imwrite(tmp_path / "L.tif", np.pad(core_labels(), ((0, 0), (0, 5))))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="power of 2"):
        main(argv)


def test_outputs_written(tmp_path, monkeypatch):
    regions, slide = run(tmp_path, monkeypatch, write_tma(tmp_path))
    for n, r in regions.items():
        assert set(r) == {"core", "origin_yx", "crop_hw", "clipped", "polygons", "other_cores_in_crop"}
        assert r["other_cores_in_crop"] == []
        assert r["core"] == n
        assert len(r["polygons"]) == 1 and len(r["polygons"][0][0]) == 2
    assert slide["scale"] == S
    assert slide["crop_px"] == 320
    assert slide["n_cores"] == len(CORES)
    assert slide["with_other_cores"] == []
    # Median of three radius-10 discs (317 px) and one radius-12 disc, in full-res px.
    assert slide["median_diameter_px"] == pytest.approx(2 * np.sqrt(317 / np.pi) * S)
    png = tmp_path / "S_core_regions.png"
    assert png.stat().st_size > 0
    from matplotlib.image import imread

    assert max(imread(png).shape[:2]) <= 1024


def test_dotted_slide_id_names_regions(tmp_path, monkeypatch):
    """Region files take the core id as the pipeline does: only the .tif/.ome.tif suffix goes."""
    argv = write_tma(tmp_path)
    i = argv.index("--cores") + 1
    for n in range(len(CORES)):
        core = tmp_path / f"S_core{n + 1:03d}.ome.tif"
        argv[i + n] = str(core.rename(tmp_path / f"TMA1.v9_core{n + 1:03d}.OME.TIFF"))
    monkeypatch.chdir(tmp_path)
    main(argv)
    assert sorted(p.name for p in tmp_path.glob("*_region.json")) == [
        f"TMA1.v9_core{n:03d}_region.json" for n in range(1, len(CORES) + 1)
    ]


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


@pytest.mark.parametrize("axes", ["CYX", "YX"])
def test_image_hw_pyramid(tmp_path, axes):
    full = np.zeros((2, 50, 70) if axes == "CYX" else (50, 70), dtype=np.uint16)
    with tifffile.TiffWriter(tmp_path / "p.ome.tif", ome=True) as tw:
        tw.write(full, subifds=1, metadata={"axes": axes})
        tw.write(full[..., ::2, ::2], subfiletype=1)
    assert image_hw(tmp_path / "p.ome.tif") == (50, 70)
