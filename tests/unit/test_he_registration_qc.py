"""Tests for he_registration_qc.py and tools/he_landmark_error.py, on a synthetic core and H&E crop."""

import json
from functools import partial

import numpy as np
import pytest
import tifffile
from he_crop import write_crop
from he_frames import PointMap, affine_apply
from he_landmark_error import landmark_errors, read_points
from he_register import halve, node_grid, write_matrices
from he_registration_qc import folds, main, read_plane, round_trip
from scipy.ndimage import gaussian_filter, map_coordinates
from skimage.color import hed2rgb

MIF_UM, MIF_WH = 1.0, (600, 420)  # non-square core
HE_UM, MARGIN_UM = 0.8, 40.0
WORLD_UM = 0.5  # synthetic tissue raster, mIF µm per px


def linear(angle_deg, mirror):
    a = np.deg2rad(angle_deg)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return rot @ np.diag([-1.0, 1.0]) if mirror else rot


def truth():
    """True mIF core µm -> H&E crop µm (mirrored, rotated 30°: not its own inverse) and the crop size."""
    wh_um = (np.array(MIF_WH) - 1) * MIF_UM
    m = np.eye(3)
    m[:2, :2] = linear(30.0, True)
    corners = np.array([[0, 0], [wh_um[0], 0], [0, wh_um[1]], wh_um]) @ m[:2, :2].T
    m[:2, 2] = MARGIN_UM - corners.min(0)
    he_wh = np.ceil((corners.max(0) - corners.min(0) + 2 * MARGIN_UM) / HE_UM).astype(int) + 1
    return m, tuple(int(v) for v in he_wh)


def shifted(m, dx_um, dy_um):
    out = m.copy()
    out[:2, 2] += (dx_um, dy_um)
    return out


def world(seed=0):
    """Functions of mIF µm points: tissue (an ellipse, 0/1) and nuclei (blobs, 0..1)."""
    rng = np.random.default_rng(seed)
    wh_um = np.array(MIF_WH) * MIF_UM
    nx, ny = (wh_um / WORLD_UM).astype(int)
    raster = np.zeros((ny, nx))
    n = int(wh_um.prod() / 150)
    raster[rng.integers(0, ny, n), rng.integers(0, nx, n)] = 1.0
    raster = gaussian_filter(raster, 3.0 / WORLD_UM)
    raster /= raster.max()

    def nuclei(p):
        return map_coordinates(raster, [p[:, 1] / WORLD_UM, p[:, 0] / WORLD_UM], order=1, cval=0.0)

    def tissue(p):
        c, r = wh_um / 2, 0.47 * wh_um
        return (((p - c) / r) ** 2).sum(1) <= 1

    return tissue, nuclei


def pixel_points(wh, um):
    ys, xs = np.mgrid[: wh[1], : wh[0]]
    return np.c_[xs.ravel(), ys.ravel()] * um


def write_mif(path, dna, pyramid=True):
    """CYX OME-TIFF, the DNA in channel 1 of 2; pyramid levels in SubIFDs, as Ashlar writes them."""
    planes = np.stack([np.zeros_like(dna), dna])
    levels = [planes]
    while pyramid and max(levels[-1].shape[1:]) > 128:
        levels.append(np.stack([halve(p) for p in levels[-1]]))
    meta = {"axes": "CYX", "PhysicalSizeX": MIF_UM, "PhysicalSizeY": MIF_UM}
    with tifffile.TiffWriter(path, ome=True, bigtiff=True) as tif:
        tif.write(planes, subifds=len(levels) - 1, metadata=meta, tile=(128, 128))
        for level in levels[1:]:
            tif.write(level, subfiletype=1, tile=(128, 128))


def make_case(tmp_path, stages, he="tissue", pyramid=True, status="ok"):
    """mif.ome.tif, he_crop.ome.tif and registration/ with one mif_to_he matrix (or PointMap) per stage."""
    tissue, nuclei = world()
    m, he_wh = truth()
    p = pixel_points(MIF_WH, MIF_UM)
    dna = 50 + tissue(p) * (300 + 4000 * nuclei(p))
    write_mif(tmp_path / "mif.ome.tif", dna.reshape(MIF_WH[::-1]).astype(np.uint16), pyramid)

    if he == "one_px":
        rgb = np.full((1, 1, 3), 255, np.uint8)
    elif he == "blank":
        rgb = np.full((he_wh[1], he_wh[0], 3), 230, np.uint8)
    else:
        q = affine_apply(np.linalg.inv(m), pixel_points(he_wh, HE_UM))
        t = tissue(q)
        hed = np.c_[t * (0.01 + 0.08 * nuclei(q)), 0.02 * t, np.zeros(len(q))]
        rgb = (hed2rgb(hed.reshape(he_wh[1], he_wh[0], 3)) * 255).round().astype(np.uint8)
    write_crop(tmp_path / "he_crop.ome.tif", rgb, HE_UM)

    reg = tmp_path / "registration"
    for stage, mif_to_he in stages.items():
        d = reg / "maps" / stage
        d.mkdir(parents=True)
        if stage in ("placement", "rigid"):
            write_matrices(d, mif_to_he)
        else:
            forward, backward = pointmaps(mif_to_he, he_wh)
            forward.save(d / "mif_to_he.npz")
            backward.save(d / "he_to_mif.npz")
    record = {"status": status, "error": None if status == "ok" else "boom", "stages": list(stages)}
    (reg / "registration.json").write_text(json.dumps(record))
    return tmp_path


def pointmaps(m, he_wh):
    """An affine as he_register writes point maps: mif_to_he over the core, he_to_mif over the crop."""
    out = []
    for matrix, wh, um, names in (
        (m, MIF_WH, MIF_UM, ("mif", "he")),
        (np.linalg.inv(m), he_wh, HE_UM, ("he", "mif")),
    ):
        origin, (ny, nx) = node_grid(wh, um)
        pm = PointMap(np.zeros((ny, nx, 2)), 5.0, origin, *names)
        pm.xy = affine_apply(matrix, pm.nodes()).reshape(ny, nx, 2).astype(np.float32)
        out.append(pm)
    return out


def run(case, tmp_path):
    out = tmp_path / "out"
    main(
        [
            "--registration", str(case / "registration"),
            "--mif", str(case / "mif.ome.tif"),
            "--dna-index", "1",
            "--mif-um", str(MIF_UM),
            "--he", str(case / "he_crop.ome.tif"),
            "--out", str(out),
        ]
    )  # fmt: skip
    qc = out / "registration_qc"
    for name in ("overview.jpg", "crops.jpg"):
        assert (qc / name).stat().st_size > 0
    return json.loads((qc / "summary.json").read_text())


def tissue_points():
    tissue, _ = world()
    p = pixel_points((60, 42), 10.0)  # every 10 µm over the core
    return p[tissue(p)]


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("kind", ["affine", "pointmap"])
def test_folds_zero_for_affine(mirror, kind):
    m = np.eye(3)
    m[:2, :2] = linear(30.0, mirror) * 1.3
    m[:2, 2] = (40.0, -15.0)
    mapping = partial(affine_apply, m) if kind == "affine" else pointmaps(m, truth()[1])[0]
    assert folds(mapping, tissue_points()) == 0


def test_folds_detects_a_fold():
    m, he_wh = truth()
    pm = pointmaps(m, he_wh)[0]
    ny, nx = pm.xy.shape[:2]
    # Reverse x over a band of node columns: the map turns back on itself there.
    band = slice(nx // 3, nx // 3 + 20)
    pm.xy[:, band] = pm.xy[:, band][:, ::-1]
    percent = folds(pm, tissue_points())
    assert 5 < percent < 60


def test_folds_none_without_tissue():
    assert folds(partial(affine_apply, np.eye(3)), np.empty((0, 2))) is None


def test_round_trip_exact_for_affine():
    m, he_wh = truth()
    forward, backward = pointmaps(m, he_wh)
    assert round_trip(forward, backward, tissue_points()) < 0.01
    as_json = partial(affine_apply, m), partial(affine_apply, np.linalg.inv(m))
    assert round_trip(*as_json, tissue_points()) < 0.01


def test_round_trip_sees_a_wrong_inverse_and_skips_nan():
    m, he_wh = truth()
    forward, _ = pointmaps(m, he_wh)
    _, backward = pointmaps(shifted(m, 3.0, 4.0), he_wh)
    assert round_trip(forward, backward, tissue_points()) == pytest.approx(5.0, abs=0.01)
    forward.xy[:, : forward.xy.shape[1] // 2] = np.nan
    assert round_trip(forward, backward, tissue_points()) == pytest.approx(5.0, abs=0.01)
    forward.xy[:] = np.nan
    assert round_trip(forward, backward, tissue_points()) is None


def test_placement_only_summary(tmp_path):
    m, _ = truth()
    case = make_case(tmp_path, {"placement": m}, status="failed")
    summary = run(case, tmp_path)
    assert summary["stage_used"] == "placement"
    assert summary["status"] == "failed"
    assert summary["error"] == "boom"
    assert list(summary["auto_landmark_median_um"]) == ["placement"]
    assert list(summary["auto_landmark_n"]) == ["placement"]
    assert summary["auto_landmark_tried"]["placement"] >= summary["auto_landmark_n"]["placement"] > 0
    assert summary["folded_tissue_percent"] == 0
    assert summary["round_trip_p95_um"] < 0.01


def test_auto_landmarks_measure_residual(tmp_path):
    m, _ = truth()
    stages = {"placement": shifted(m, 4.0, -3.0), "nonrigid": m}
    summary = run(make_case(tmp_path, stages), tmp_path)
    assert summary["stage_used"] == "nonrigid"
    assert summary["status"] == "ok"
    medians, n = summary["auto_landmark_median_um"], summary["auto_landmark_n"]
    assert list(medians) == ["placement", "nonrigid"]
    assert min(n.values()) >= 6
    assert medians["placement"] == pytest.approx(5.0, abs=1.0)
    assert medians["nonrigid"] < 1.0
    assert summary["folded_tissue_percent"] == 0
    assert summary["round_trip_p95_um"] < 0.01


def test_non_pyramidal_core(tmp_path):
    m, _ = truth()
    summary = run(make_case(tmp_path, {"placement": m}, pyramid=False), tmp_path)
    assert summary["auto_landmark_median_um"]["placement"] < 1.0


def test_blank_he_gives_null_medians(tmp_path):
    m, _ = truth()
    summary = run(make_case(tmp_path, {"placement": m, "nonrigid": m}, he="blank"), tmp_path)
    assert summary["auto_landmark_median_um"] == {"placement": None, "nonrigid": None}
    assert summary["auto_landmark_n"] == {"placement": 0, "nonrigid": 0}
    tried = summary["auto_landmark_tried"]
    assert set(tried) == {"placement", "nonrigid"} and tried["placement"] == tried["nonrigid"] > 0


def test_one_pixel_crop(tmp_path):
    m, _ = truth()
    summary = run(make_case(tmp_path, {"placement": m}, he="one_px", status="failed"), tmp_path)
    assert summary["stage_used"] == "placement"
    assert summary["auto_landmark_median_um"] == {"placement": None}


def test_nan_map_regions(tmp_path):
    m, he_wh = truth()
    case = make_case(tmp_path, {"placement": m, "nonrigid": m})
    d = case / "registration" / "maps" / "nonrigid"
    pm = PointMap.load(d / "mif_to_he.npz")
    pm.xy[: pm.xy.shape[0] // 2] = np.nan
    pm.save(d / "mif_to_he.npz")
    summary = run(case, tmp_path)
    assert summary["auto_landmark_median_um"]["nonrigid"] < 1.0
    assert summary["folded_tissue_percent"] == 0
    assert summary["round_trip_p95_um"] < 0.01


def test_read_plane_window_matches_whole(tmp_path):
    m, _ = truth()
    make_case(tmp_path, {"placement": m})
    points = np.array([[100.3, 50.7], [300.0, 200.0], [450.5, 380.2]])
    for step in (1.0, 2.77, 8.0):
        whole = read_plane(tmp_path / "mif.ome.tif", 1, MIF_UM, step)
        window = read_plane(tmp_path / "mif.ome.tif", 1, MIF_UM, step, (90.0, 40.0, 460.0, 390.0))
        assert window.px_um == whole.px_um
        np.testing.assert_allclose(window(points), whole(points))
    he = read_plane(tmp_path / "he_crop.ome.tif", None, HE_UM, 8.0)
    assert he(points).shape == (3, 3)
    assert np.isnan(he(np.array([[-100.0, 0.0]]))).all()
    beyond = read_plane(tmp_path / "he_crop.ome.tif", None, HE_UM, 1.0, (5000.0, 5000.0, 5100.0, 5100.0))
    assert np.isnan(beyond(np.array([[5050.0, 5050.0]]))).all()


def test_read_plane_unscanned_he_is_white_mif_sparse_is_zero(tmp_path):
    def write_sparse(path, a):
        tifffile.imwrite(path, a, ome=True, tile=(16, 16), photometric="rgb" if a.ndim == 3 else None)
        with tifffile.TiffFile(path, mode="r+b") as tif:
            tag = tif.pages[0].tags["TileByteCounts"]
            tag.overwrite((0, *tag.value[1:]))  # the top-left tile is sparse

    he = np.full((32, 32, 3), 120, np.uint8)
    he[16:, 16:] = 0  # unscanned
    write_sparse(tmp_path / "he.ome.tif", he)
    got = read_plane(tmp_path / "he.ome.tif", None, 1.0, 1.0).array
    assert (got[:16, :16] == 255).all() and (got[16:, 16:] == 255).all()
    assert (got[:16, 16:] == 120).all()
    write_sparse(tmp_path / "mif.ome.tif", np.full((32, 32), 7, np.uint16))
    got = read_plane(tmp_path / "mif.ome.tif", 0, 1.0, 1.0).array
    assert (got[:16, :16] == 0).all() and (got[16:, 16:] == 7).all()


def test_landmark_errors(tmp_path):
    m, _ = truth()
    make_case(tmp_path, {"placement": shifted(m, 3.0, 4.0), "rigid": m})
    mif = {"a": (10.0, 20.0), "b": (400.0, 300.0), "c": (200.0, 100.0), "only_mif": (1.0, 1.0)}
    he = {k: tuple(affine_apply(m, np.array([v]))[0]) for k, v in mif.items() if k != "only_mif"}
    rows = landmark_errors(tmp_path / "registration" / "maps", mif, he)
    by_stage = {r["stage"]: r for r in rows}
    assert by_stage["placement"]["n"] == 3
    assert by_stage["placement"]["median_um"] == pytest.approx(5.0)
    assert by_stage["placement"]["max_um"] == pytest.approx(5.0)
    assert by_stage["rigid"]["median_um"] < 1e-6


def test_read_points_on_the_native_he_subtract_the_crop_origin(tmp_path):
    # Native pixel (110, 57) with the crop at (100, 50) is crop pixel (10, 7), a centre: QuPath 110.5, 57.5.
    point = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [110.5, 57.5]},
        "properties": {"name": "L1"},
    }
    path = tmp_path / "he.geojson"
    path.write_text(json.dumps([point]))
    assert read_points(path, 0.8, (100, 50)) == {"L1": pytest.approx((8.0, 5.6))}


def test_main_reads_crop_json_and_native_he_points(tmp_path, capsys):
    from he_landmark_error import main as landmark_main

    m, _ = truth()
    origin, he_um = (300, 120), HE_UM
    # Registration did not finish: no registration/ folder, so the placement comes from crop.json.
    crop = {
        "mif_um": MIF_UM,
        "he_um": he_um,
        "he_origin_px": list(origin),
        "mif_core_to_he_crop_um": m.tolist(),
    }
    (tmp_path / "crop.json").write_text(json.dumps(crop))
    mif_px = {"a": (10.0, 20.0), "b": (400.0, 300.0), "c": (200.0, 100.0)}

    def feature(name, xy):  # QuPath pixel coordinates: 0 at the corner
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": list(xy)},
            "properties": {"name": name},
        }

    he_native = {}
    for k, (x, y) in mif_px.items():
        crop_um = affine_apply(m, np.array([[x * MIF_UM, y * MIF_UM]]))[0]
        he_native[k] = tuple(crop_um / he_um + np.array(origin) + 0.5)
    (tmp_path / "mif.geojson").write_text(
        json.dumps([feature(k, (x + 0.5, y + 0.5)) for k, (x, y) in mif_px.items()])
    )
    (tmp_path / "he.geojson").write_text(json.dumps([feature(k, xy) for k, xy in he_native.items()]))
    landmark_main([str(tmp_path), str(tmp_path / "mif.geojson"), str(tmp_path / "he.geojson")])
    out = capsys.readouterr().out.splitlines()
    assert out[1].split("\t")[:3] == ["placement", "3", "0.00"]


def test_read_points_qupath_geojson(tmp_path):
    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [12.0, 34.0]},
        "properties": {"objectType": "annotation", "name": "L1"},
    }
    multi = {
        "type": "Feature",
        "geometry": {"type": "MultiPoint", "coordinates": [[1.0, 2.0], [3.0, 4.0]]},
        "properties": {"name": "M"},
    }
    centre = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [0.5, 0.5]},
        "properties": {"name": "C"},
    }
    path = tmp_path / "points.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature, multi, centre]}))
    # QuPath puts 0 at the top-left pixel's corner, he_frames at its centre: (0.5, 0.5) is 0 µm.
    assert read_points(path, 0.5) == {
        "L1": (5.75, 16.75),
        "M.1": (0.25, 0.75),
        "M.2": (1.25, 1.75),
        "C": (0.0, 0.0),
    }
    path.write_text(json.dumps([feature]))  # QuPath may export a bare list of features
    assert read_points(path, 1.0) == {"L1": (11.5, 33.5)}


def point(name, xy=(1.0, 1.0), kind="Point"):
    coords = list(xy) if kind == "Point" else [list(xy), list(xy)]
    geometry = {"type": kind, "coordinates": coords}
    return {"type": "Feature", "geometry": geometry, "properties": {"name": name}}


@pytest.mark.parametrize(
    "features, message",
    [
        ([point("L1"), point(None)], "a point has no name"),
        ([point("L1"), {"type": "Feature", "geometry": {"type": "Point", "coordinates": [1, 1]}}], "no name"),
        ([point(""), point("")], "no name"),
        ([point("L1"), point("L1")], "two points are named L1"),
        ([point("M", kind="MultiPoint"), point("M.1")], "two points are named M.1"),
    ],
)
def test_read_points_stops_on_unnamed_or_duplicate(tmp_path, features, message):
    path = tmp_path / "pts.geojson"
    path.write_text(json.dumps(features))
    with pytest.raises(SystemExit, match=message) as e:
        read_points(path, 1.0)
    assert str(path) in str(e.value)
