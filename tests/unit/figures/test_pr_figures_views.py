import numpy as np
import pytest
import zarr

from pr_figures import from_store, from_tiff

H, W = 512, 768


def make_store(path):
    import spatialdata as sd
    from spatialdata.models import Image2DModel

    data = np.random.default_rng(0).integers(1, 4000, size=(2, H, W), dtype=np.uint16)
    image = Image2DModel.parse(
        data, dims=("c", "y", "x"), c_coords=["DNA_1", "CD45"], scale_factors=[2, 2, 2], chunks=(1, 64, 64)
    )
    sd.SpatialData(images={"img": image}).write(path)
    return path


@pytest.fixture
def store(tmp_path):
    return make_store(tmp_path / "s.zarr")


def test_view_reads_a_coarse_level(store, monkeypatch):
    read = []

    class Spy:
        def __init__(self, arr, name):
            self.arr, self.name = arr, name
            self.shape, self.dtype = arr.shape, arr.dtype

        def __getitem__(self, key):
            read.append(self.name)
            return self.arr[key]

    real = zarr.open_array
    monkeypatch.setattr(zarr, "open_array", lambda p, **kw: Spy(real(p, **kw), str(p).rsplit("/", 1)[-1]))
    view = from_store(store, "img", ["DNA_1"], max_side=200)
    assert view.rgb.shape[2] == 3
    assert max(view.rgb.shape[:2]) <= 200
    assert view.scale >= 768 / 200
    assert read and "s0" not in read


def test_view_box_is_in_full_resolution(store):
    view = from_store(store, "img", ["DNA_1"], box=(100, 50, 300, 250))
    assert view.origin == (100, 50)
    assert abs(round(view.rgb.shape[1] * view.scale) - 200) <= 1


def test_box_clips_at_edge(store):
    view = from_store(store, "img", ["DNA_1"], box=(700, 400, 900, 600))
    assert view.origin == (700, 400)
    assert round(view.rgb.shape[1] * view.scale) == 68
    assert round(view.rgb.shape[0] * view.scale) == 112


def test_box_outside_the_image_raises(store):
    with pytest.raises(ValueError, match="outside"):
        from_store(store, "img", ["DNA_1"], box=(800, 600, 900, 700))


def test_unknown_channel_names_the_channels(store):
    with pytest.raises(ValueError, match="DNA_1.*CD45"):
        from_store(store, "img", ["DAPI"])


def test_two_channels_composite(store):
    view = from_store(store, "img", ["DNA_1", "CD45"], colors=[(0, 0, 1), (1, 0, 0)])
    assert view.rgb[..., 0].any() and view.rgb[..., 2].any()
    assert not view.rgb[..., 1].any()
    assert view.label == "img · DNA_1+CD45"


def spy_aszarr_levels(monkeypatch):
    """Record the `level` of every TiffPageSeries.aszarr call."""
    import tifffile

    seen = []
    real = tifffile.TiffPageSeries.aszarr

    def spy(self, *args, **kwargs):
        seen.append(kwargs.get("level", 0))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(tifffile.TiffPageSeries, "aszarr", spy)
    return seen


def test_from_tiff_reads_a_level(tmp_path, monkeypatch):
    import tifffile

    data = np.random.default_rng(1).integers(0, 4000, size=(2, H, W), dtype=np.uint16)
    path = tmp_path / "x.ome.tif"
    with tifffile.TiffWriter(path, ome=True) as tw:
        tw.write(data, subifds=1, metadata={"axes": "CYX"})
        tw.write(data[:, ::2, ::2], subfiletype=1)
    levels = spy_aszarr_levels(monkeypatch)
    view = from_tiff(path, [0], max_side=200)
    assert max(view.rgb.shape[:2]) <= 200
    assert view.scale == 768 / 200  # resizing makes scale level-blind, so check the level read
    assert levels == [1]


def test_from_tiff_box_does_not_decode_a_full_level(tmp_path, monkeypatch):
    import tifffile

    data = np.random.default_rng(2).integers(0, 4000, size=(2, H, W), dtype=np.uint16)
    path = tmp_path / "x.ome.tif"
    with tifffile.TiffWriter(path, ome=True) as tw:
        tw.write(data, subifds=1, metadata={"axes": "CYX"})
        tw.write(data[:, ::2, ::2], subfiletype=1)

    def boom(*_args, **_kwargs):
        raise AssertionError("full level decoded")

    monkeypatch.setattr(tifffile.TiffPageSeries, "asarray", boom)
    levels = spy_aszarr_levels(monkeypatch)
    view = from_tiff(path, [1], box=(0, 0, 400, 300), max_side=150)
    assert max(view.rgb.shape[:2]) <= 150
    assert levels == [1]  # only the coarse level was opened, never s0


def test_bounds_replace_the_per_view_stretch(store):
    # Fixed bounds: two views of different contrast map the same value to the same grey.
    fixed = from_store(store, "img", ["DNA_1"], bounds=[(0, 8000)])
    assert fixed.rgb[..., 0].max() <= 128  # data tops out near 4000, half the range
    auto = from_store(store, "img", ["DNA_1"])
    assert auto.rgb[..., 0].max() == 255


def test_bounds_need_one_pair_per_channel(store):
    with pytest.raises(ValueError, match="one .lo, hi. per channel"):
        from_store(store, "img", ["DNA_1", "CD45"], bounds=[(0, 1)])


def test_from_tiff_takes_bounds(tmp_path):
    import tifffile

    path = tmp_path / "x.ome.tif"
    tifffile.imwrite(path, np.full((1, 64, 64), 1000, dtype=np.uint16), ome=True, metadata={"axes": "CYX"})
    view = from_tiff(path, [0], bounds=[(0, 2000)])
    assert abs(int(view.rgb[0, 0, 0]) - 127) <= 1
