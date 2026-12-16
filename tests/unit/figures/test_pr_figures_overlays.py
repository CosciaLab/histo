import geopandas as gpd
import numpy as np
import pytest
import shapely
from shapely.geometry import box

from pr_figures import add_labels, add_shapes, from_store

YELLOW = (255, 214, 0)
RED = (208, 59, 59)


def make_store(path, shapes=None, labels=None, bright=(256, 384)):
    import spatialdata as sd
    from spatialdata.models import Image2DModel, Labels2DModel, ShapesModel
    from spatialdata.transformations import Scale

    data = np.full((1, 512, 512), 100, dtype=np.uint16)
    data[:, bright[0] : bright[1], bright[0] : bright[1]] = 4000
    image = Image2DModel.parse(data, dims=("c", "y", "x"), c_coords=["DNA"], scale_factors=[2, 2, 2])
    shp = {}
    for name, (geoms, factor) in (shapes or {}).items():
        shp[name] = ShapesModel.parse(
            gpd.GeoDataFrame(geometry=geoms),
            transformations={"global": Scale([factor, factor], axes=("x", "y"))},
        )
    lab = {}
    if labels is not None:
        lab["cells"] = Labels2DModel.parse(labels, dims=("y", "x"), scale_factors=[2, 2])
    sdata = sd.SpatialData(images={"img": image}, shapes=shp, labels=lab)
    sdata.write(path)
    return path


def where(view, colour):
    ys, xs = np.nonzero((view.rgb == colour).all(axis=-1))
    return xs, ys


def test_coarse_roi_lands_on_tissue(tmp_path):
    # ROI kept at 1/16 size with Scale(16) to global, as sopa writes it.
    store = make_store(tmp_path / "s.zarr", shapes={"region_of_interest": ([box(16, 16, 24, 24)], 16)})
    view = from_store(store, "img", ["DNA"], max_side=128)
    assert add_shapes(view, store, "region_of_interest", "img") == 1
    xs, ys = where(view, YELLOW)
    assert len(xs) > 0
    assert xs.min() >= 62 and xs.max() <= 98 and ys.min() >= 62 and ys.max() <= 98
    assert not (view.rgb[:16, :16] == YELLOW).all(axis=-1).any()


def test_as_stored_draws_raw_coordinates(tmp_path):
    # The misreading #167 fixed: Scale(16) ignored, so the ROI shrinks into the top-left corner.
    store = make_store(tmp_path / "s.zarr", shapes={"region_of_interest": ([box(16, 16, 24, 24)], 16)})
    view = from_store(store, "img", ["DNA"], max_side=128)
    assert add_shapes(view, store, "region_of_interest", "img", as_stored=True) == 1
    xs, ys = where(view, YELLOW)
    assert len(xs) > 0
    assert xs.max() <= 8 and ys.max() <= 8


def test_only_shapes_in_view_are_drawn(tmp_path):
    rng = np.random.default_rng(0)
    xy = rng.integers(0, 500, size=(1000, 2))
    squares = [box(x, y, x + 8, y + 8) for x, y in xy]
    store = make_store(tmp_path / "s.zarr", shapes={"cells": (squares, 1)})
    view = from_store(store, "img", ["DNA"], box=(0, 0, 128, 128), max_side=128)
    expected = sum(shapely.box(0, 0, 128, 128).intersects(s) for s in squares)
    assert 0 < expected < 1000
    assert add_shapes(view, store, "cells", "img") == expected


def test_shapes_land_in_a_non_aligned_box_at_a_coarse_level(tmp_path):
    store = make_store(tmp_path / "s.zarr", shapes={"cells": ([box(200, 150, 300, 250)], 1)})
    view = from_store(store, "img", ["DNA"], box=(101, 51, 400, 300), max_side=40)
    assert view.scale > 1 and view.origin != (101, 51)
    assert add_shapes(view, store, "cells", "img", width=1) == 1
    xs, ys = where(view, YELLOW)
    want_x = [(200 - view.origin[0]) / view.scale, (300 - view.origin[0]) / view.scale]
    want_y = [(150 - view.origin[1]) / view.scale, (250 - view.origin[1]) / view.scale]
    assert abs(xs.min() - want_x[0]) <= 1 and abs(xs.max() - want_x[1]) <= 1
    assert abs(ys.min() - want_y[0]) <= 1 and abs(ys.max() - want_y[1]) <= 1


def test_labels_boundaries(tmp_path):
    lab = np.zeros((512, 512), dtype=np.uint32)
    lab[100:300, 100:200] = 1
    lab[100:300, 200:300] = 2
    store = make_store(tmp_path / "s.zarr", labels=lab)
    view = from_store(store, "img", ["DNA"], max_side=256)
    assert add_labels(view, store, "cells") == 2
    xs, ys = where(view, RED)
    assert len(xs) > 0
    s = view.scale
    assert not (
        (view.rgb[int(150 / s) : int(250 / s), int(120 / s) : int(180 / s)] == RED).all(axis=-1)
    ).any()
    assert ((view.rgb[int(150 / s), int(98 / s) : int(104 / s)] == RED).all(axis=-1)).any()


def test_missing_labels_element_raises(tmp_path):
    store = make_store(tmp_path / "s.zarr")
    view = from_store(store, "img", ["DNA"], max_side=128)
    with pytest.raises(FileNotFoundError):
        add_labels(view, store, "nope")
