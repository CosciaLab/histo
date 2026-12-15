"""Tests for bin/add_he.py: the warped H&E joins a sample's store in place, mIF untouched."""

import numpy as np
import pytest

sd = pytest.importorskip("spatialdata", reason="add_he needs spatialdata")

from add_he import add_he  # noqa: E402
from spatialdata.models import Image2DModel  # noqa: E402
from spatialdata.transformations import Scale, get_transformation  # noqa: E402

N = 2


def yx(element):
    # Read back with a c axis, so compared as a yx matrix.
    return get_transformation(element, "global").to_affine_matrix(("y", "x"), ("y", "x"))


@pytest.fixture
def store(tmp_path):
    mif = Image2DModel.parse(
        np.arange(2 * 16 * 16, dtype=np.uint16).reshape(2, 16, 16),
        dims=("c", "y", "x"),
        c_coords=["DNA", "CD3"],
    )
    sdata = sd.SpatialData(images={"sample": mif})
    sdata.attrs["cell_segmentation_image"] = "sample"
    path = tmp_path / "sample.zarr"
    sdata.write(path)
    return path


def warped(tmp_path, multiscale: bool, seed: int = 0):
    # HE_WARP writes a DataTree, or a single-scale DataArray when N = 1 and the image is small.
    rgb = np.random.default_rng(seed).integers(0, 255, (3, 16 * N, 16 * N), dtype=np.uint8)
    he = Image2DModel.parse(
        rgb,
        dims=("c", "y", "x"),
        c_coords=["r", "g", "b"],
        scale_factors=[N] if multiscale else None,
        transformations={"global": Scale([1 / N, 1 / N], axes=("y", "x"))},
    )
    path = tmp_path / f"sample_he_{multiscale}_{seed}.zarr"
    sd.SpatialData(images={"he": he}).write(path)
    return path, rgb


@pytest.mark.parametrize("multiscale", [True, False])
def test_add_he(store, tmp_path, multiscale):
    before = sd.read_zarr(store).images["sample"]
    mif_before = before.values.copy()
    tf_before = get_transformation(before, get_all=True)
    he_path, rgb = warped(tmp_path, multiscale)

    add_he(store, he_path)

    out = sd.read_zarr(store)
    assert sorted(out.images) == ["he", "sample"]
    he = out.images["he"]
    np.testing.assert_allclose(yx(he), np.diag([1 / N, 1 / N, 1]))
    level0 = he["scale0"]["image"] if multiscale else he
    np.testing.assert_array_equal(level0.values, rgb)
    assert list(level0.coords["c"].values) == ["r", "g", "b"]

    # The mIF image, its transformation and the segmentation attribute are untouched.
    np.testing.assert_array_equal(out.images["sample"].values, mif_before)
    assert get_transformation(out.images["sample"], get_all=True) == tf_before
    np.testing.assert_allclose(yx(out.images["sample"]), np.eye(3))
    assert out.attrs["cell_segmentation_image"] == "sample"


def test_add_he_twice_replaces(store, tmp_path):
    # A retry or -resume finds "he" already written into the store.
    first, _ = warped(tmp_path, True)
    second, rgb = warped(tmp_path, False, seed=1)
    add_he(store, first)
    add_he(store, second)
    he = sd.read_zarr(store).images["he"]
    np.testing.assert_array_equal(he.values, rgb)


def test_add_he_refuses_a_store_without_he(store, tmp_path):
    other = tmp_path / "other.zarr"
    sd.SpatialData(
        images={"x": Image2DModel.parse(np.zeros((1, 4, 4), np.uint8), dims=("c", "y", "x"))}
    ).write(other)
    with pytest.raises(ValueError, match="no image 'he'"):
        add_he(store, other)
    assert "he" not in sd.read_zarr(store).images
