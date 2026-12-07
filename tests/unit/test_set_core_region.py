"""Tests for bin/set_core_region.py on real SpatialData stores built in tmp_path."""

import json

import numpy as np
import pytest
from shapely.geometry import box

pytest.importorskip("spatialdata")

KEY = "region_of_interest"
TISSUE_COPY = "region_of_interest_tissue"


def write_store(tmp_path, transform=None, roi=None, roi_scale=1, shape=(2, 100, 100)):
    """A 2-level store; the ROI is kept 1/roi_scale in size with Scale(roi_scale), as sopa's tissue() does."""
    import geopandas as gpd
    import spatialdata as sd
    from shapely.affinity import scale
    from spatialdata.models import Image2DModel, ShapesModel
    from spatialdata.transformations import Scale

    image = Image2DModel.parse(
        np.zeros(shape, dtype=np.uint16),
        dims=("c", "y", "x"),
        c_coords=["DNA_1", "CD45"],
        scale_factors=[2],
        transformations=transform,
    )
    shapes = {}
    if roi is not None:
        shapes[KEY] = ShapesModel.parse(
            gpd.GeoDataFrame(geometry=[scale(roi, 1 / roi_scale, 1 / roi_scale, origin=(0, 0))]),
            transformations={"global": Scale([roi_scale, roi_scale], axes=("x", "y"))},
        )
    path = tmp_path / "C3.zarr"
    sd.SpatialData(images={"C3": image}, shapes=shapes).write(path)
    return path


def write_region(tmp_path, polygons, core=3, crop_hw=(100, 100)):
    """A CORE_REGIONS JSON; polygons in crop pixels, possibly overshooting the crop."""
    p = tmp_path / f"slide_core{core}_region.json"
    region = {"core": core, "origin_yx": [500, 700], "crop_hw": list(crop_hw), "clipped": False}
    p.write_text(json.dumps({**region, "polygons": [list(map(list, g.exterior.coords)) for g in polygons]}))
    return p


def run(store, region, *flags):
    from set_core_region import main

    main(["--sdata", str(store), "--region", str(region), *flags])


def put_tissue(store, roi, roi_scale):
    """Overwrite region_of_interest as sopa's tissue segmentation does: unmarked, at a coarse scale."""
    import geopandas as gpd
    import spatialdata as sd
    from shapely.affinity import scale
    from spatialdata.models import ShapesModel
    from spatialdata.transformations import Scale

    s = sd.read_zarr(store)
    del s[KEY]
    s.delete_element_from_disk(KEY)
    s[KEY] = ShapesModel.parse(
        gpd.GeoDataFrame(geometry=[scale(roi, 1 / roi_scale, 1 / roi_scale, origin=(0, 0))]),
        transformations={"global": Scale([roi_scale, roi_scale], axes=("x", "y"))},
    )
    s.write_element(KEY)


def tissue_in_pixels(sdata):
    from virtues_stats import to_image_pixels

    image = next(iter(sdata.images["C3"]["scale0"].values()))
    return to_image_pixels(sdata.shapes[TISSUE_COPY], image)[0]


def read_roi(store):
    import spatialdata as sd

    s = sd.read_zarr(store)
    return s, s.shapes[KEY]


def test_writes_region_in_image_pixels(tmp_path):
    """One row in image pixels, clipped to the image, fragments unioned, with the image's transformations."""
    from spatialdata.transformations import Scale, get_transformation

    transform = {"global": Scale([0.5, 0.5], axes=("x", "y"))}
    store = write_store(tmp_path, transform=transform)
    region = write_region(tmp_path, [box(-30, -30, 60, 60), box(70, 70, 80, 80)])

    run(store, region)
    run(store, region)  # a retried task meets its own ROI and must leave it unchanged

    s, roi = read_roi(store)
    assert len(roi) == 1
    assert roi["source"].tolist() == ["core_region"]
    assert roi.geometry.iloc[0].equals(box(0, 0, 60, 60).union(box(70, 70, 80, 80)))
    assert TISSUE_COPY not in s.shapes
    image = next(iter(s.images["C3"]["scale0"].values()))
    on_roi, on_image = get_transformation(roi, get_all=True), get_transformation(image, get_all=True)
    assert on_roi.keys() == on_image.keys()
    xy = ("x", "y")
    for cs, t in on_image.items():
        assert np.array_equal(on_roi[cs].to_affine_matrix(xy, xy), t.to_affine_matrix(xy, xy))


def test_intersects_existing_roi(tmp_path):
    """sopa's ROI lives in its coarsest level's pixels; it must be brought to image pixels first."""
    store = write_store(tmp_path, roi=box(40, 0, 100, 100), roi_scale=4)
    run(store, write_region(tmp_path, [box(0, 0, 60, 60)]), "--use-tissue")

    s, roi = read_roi(store)
    assert len(roi) == 1
    assert roi.geometry.iloc[0].normalize().equals(box(40, 0, 60, 60).normalize())
    assert tissue_in_pixels(s).normalize().equals(box(40, 0, 100, 100).normalize())


@pytest.mark.parametrize("tissue", [None, box(0, 0, 90, 100)])
def test_rerun_replaces_previous_core_region(tmp_path, tissue):
    """On -resume the store holds the last core ROI; a new region must replace it, not shrink it."""
    store = write_store(tmp_path, roi=tissue, roi_scale=4)
    run(store, write_region(tmp_path, [box(0, 0, 60, 60)]), "--use-tissue")
    run(store, write_region(tmp_path, [box(40, 40, 100, 100)]), "--use-tissue")

    s, roi = read_roi(store)
    expected = box(40, 40, 100, 100) if tissue is None else box(40, 40, 90, 100)
    assert roi.geometry.iloc[0].normalize().equals(expected.normalize())
    if tissue is None:
        assert TISSUE_COPY not in s.shapes
    else:
        assert tissue_in_pixels(s).normalize().equals(tissue.normalize())


def test_no_existing_roi_writes_core_region(tmp_path):
    store = write_store(tmp_path)
    run(store, write_region(tmp_path, [box(10, 20, 50, 130)]))

    _, roi = read_roi(store)
    assert roi.geometry.iloc[0].equals(box(10, 20, 50, 100))


def test_new_tissue_roi_replaces_stale_copy(tmp_path):
    """Tissue segmentation re-run on -resume writes a fresh unmarked ROI; it must win over the old copy."""
    store = write_store(tmp_path, roi=box(0, 0, 90, 100), roi_scale=4)
    region = write_region(tmp_path, [box(0, 0, 100, 100)])
    run(store, region, "--use-tissue")
    put_tissue(store, box(0, 0, 50, 100), roi_scale=4)
    run(store, region, "--use-tissue")

    s, roi = read_roi(store)
    assert roi.geometry.iloc[0].normalize().equals(box(0, 0, 50, 100).normalize())
    assert tissue_in_pixels(s).normalize().equals(box(0, 0, 50, 100).normalize())


def test_no_use_tissue_ignores_and_removes_tissue(tmp_path):
    """Tissue segmentation turned off: a stale copy or unmarked ROI must not cut the core region."""
    store = write_store(tmp_path, roi=box(0, 0, 50, 100), roi_scale=4)
    region = write_region(tmp_path, [box(0, 0, 100, 100)])
    run(store, region)  # default: no tissue, though an unmarked ROI exists

    s, roi = read_roi(store)
    assert roi.geometry.iloc[0].equals(box(0, 0, 100, 100))
    assert TISSUE_COPY not in s.shapes

    put_tissue(store, box(0, 0, 50, 100), roi_scale=4)
    run(store, region, "--use-tissue")  # leaves a copy behind
    run(store, region, "--no-use-tissue")

    s, roi = read_roi(store)
    assert roi.geometry.iloc[0].equals(box(0, 0, 100, 100))
    assert TISSUE_COPY not in s.shapes


def test_crop_shape_mismatch_exits(tmp_path):
    """A region mapped into another core's crop must not be applied."""
    store = write_store(tmp_path)
    with pytest.raises(SystemExit) as e:
        run(store, write_region(tmp_path, [box(0, 0, 50, 50)], crop_hw=(100, 120)))
    msg = str(e.value)
    assert "core 3" in msg and "100x100" in msg and "100x120" in msg


def test_region_outside_image_exits(tmp_path):
    store = write_store(tmp_path)
    with pytest.raises(SystemExit) as e:
        run(store, write_region(tmp_path, [box(200, 200, 300, 300)]))
    assert "core 3" in str(e.value) and "outside" in str(e.value)


def test_source_image_choice():
    import spatialdata as sd
    from set_core_region import source_image
    from spatialdata.models import Image2DModel

    def image():
        return Image2DModel.parse(np.zeros((1, 4, 4), dtype=np.uint16), dims=("c", "y", "x"))

    s = sd.SpatialData(images={"a": image(), "b": image()})
    s.attrs["cell_segmentation_image"] = "b"
    assert source_image(s) == "b"
    assert source_image(sd.SpatialData(images={"a": image(), "a_projected": image()})) == "a"
    with pytest.raises(SystemExit) as e:
        source_image(sd.SpatialData(images={"a": image(), "b": image()}))
    assert "cannot tell the source image apart" in str(e.value)


def test_empty_intersection_exits(tmp_path):
    store = write_store(tmp_path, roi=box(80, 80, 100, 100), roi_scale=4)
    with pytest.raises(SystemExit) as e:
        run(store, write_region(tmp_path, [box(0, 0, 50, 50)], core=3), "--use-tissue")
    msg = str(e.value)
    assert "core 3" in msg and "C3.zarr" in msg
    assert "tissue segmentation found no tissue inside" in msg


def test_project_channels_mask_matches(tmp_path):
    """project_channels reads the ROI assuming Identity; its mask must cover the region only."""
    from project_channels import _tissue_mask

    store = write_store(tmp_path)
    run(store, write_region(tmp_path, [box(10, 20, 50, 130)]))

    s, _ = read_roi(store)
    image = next(iter(s.images["C3"]["scale0"].values()))
    mask = _tissue_mask(s, image, (100, 100), 1.0)
    assert mask is not None
    expected = np.zeros((100, 100), dtype=bool)
    expected[20:101, 10:51] = True  # skimage's fill includes pixels on the polygon's edge
    inner = np.zeros_like(expected)
    inner[21:99, 11:49] = True
    assert mask[inner].all()
    assert not mask[~expected].any()


def test_ring_region_keeps_its_hole():
    """A core grown around another: the ring's hole is a contour too and must stay a hole."""
    from core_regions import grow_labels, region_polygons
    from set_core_region import core_region
    from shapely.geometry import Point

    yy, xx = np.mgrid[:100, :100]
    r = np.hypot(yy - 50, xx - 50)
    labels = np.zeros((100, 100), dtype=np.int32)
    labels[(r >= 20) & (r <= 30)] = 1
    labels[r <= 8] = 2
    grown = grow_labels(labels, 5)

    regions = {i: core_region(region_polygons(grown, i, 1, (0, 0)), 100, 100) for i in (1, 2)}
    assert regions[1].intersection(regions[2]).area < 1e-6
    for i, roi in regions.items():
        assert all(roi.contains(Point(x, y)) for y, x in np.argwhere(labels == i))


@pytest.mark.filterwarnings("error::DeprecationWarning:shapely")
def test_island_in_own_hole_is_kept():
    """Three nested contours of one label: the innermost island is part of the region again."""
    from core_regions import region_polygons
    from set_core_region import core_region
    from shapely.geometry import Point

    yy, xx = np.mgrid[:100, :100]
    r = np.hypot(yy - 50, xx - 50)
    grown = ((r <= 8) | ((r >= 20) & (r <= 30))).astype(np.int32)
    polygons = region_polygons(grown, 1, 1, (0, 0))
    assert len(polygons) == 3  # outer edge, hole, island

    roi = core_region(polygons, 100, 100)
    assert all(roi.contains(Point(x, y)) for y, x in np.argwhere(grown == 1))
    assert not roi.contains(Point(50, 35))  # the gap between ring and island
