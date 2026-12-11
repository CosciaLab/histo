"""Window selection, intensity scaling and compositing.

The parts of qc_images.py that decide *what* gets shown and *how bright*, which are
the parts that can be wrong without looking wrong. Polygon drawing is not here: it
needs PIL and is exercised against the real store.
"""

import numpy as np
import pytest
from qc_images import (
    boundaries_name,
    composite,
    pick_windows,
    select_nuclear_channels,
    stretch,
    window_counts,
)


class TestWindowCounts:
    def test_counts_into_the_right_cell(self):
        centroids = np.array([[10.0, 10.0], [1500.0, 10.0], [1500.0, 1500.0]])
        counts = window_counts(centroids, (2000, 2000), 1000)
        assert counts.shape == (2, 2)
        assert counts[0, 0] == 1
        assert counts[0, 1] == 1
        assert counts[1, 1] == 1

    def test_grid_covers_a_ragged_edge(self):
        """An image not divisible by the window still gets a cell for the remainder."""
        counts = window_counts(np.array([[2100.0, 50.0]]), (300, 2200), 1000)
        assert counts.shape == (1, 3)
        assert counts[0, 2] == 1

    def test_centroid_on_the_far_edge_is_clamped(self):
        """A centroid exactly at the image width would index one cell past the end."""
        counts = window_counts(np.array([[2000.0, 2000.0]]), (2000, 2000), 1000)
        assert counts.sum() == 1

    def test_empty_windows_are_zero(self):
        counts = window_counts(np.array([[10.0, 10.0]]), (2000, 2000), 1000)
        assert counts.sum() == 1
        assert (counts == 0).sum() == 3


class TestPickWindows:
    def test_spans_the_density_range(self):
        """The whole point: dense, middling and sparse, not six crowded ones."""
        counts = np.arange(1, 101).reshape(10, 10)
        picks = pick_windows(counts, 6)
        assert len(picks) == 6
        bands = {p["density_band"] for p in picks}
        assert {"dense", "medium", "sparse"} <= bands

    def test_densest_first(self):
        counts = np.arange(1, 101).reshape(10, 10)
        picks = pick_windows(counts, 6)
        assert picks[0]["n_cells"] == 100
        assert picks[0]["density_rank"] == 1
        assert picks[-1]["n_cells"] < picks[0]["n_cells"]

    def test_empty_windows_are_never_picked(self):
        """There is nothing to inspect in an empty frame."""
        counts = np.zeros((10, 10), dtype=int)
        counts[3, 4] = 12
        counts[7, 1] = 5
        picks = pick_windows(counts, 6)
        assert len(picks) == 2
        assert all(p["n_cells"] > 0 for p in picks)

    def test_all_empty_gives_nothing(self):
        assert pick_windows(np.zeros((4, 4), dtype=int), 6) == []

    def test_fewer_windows_than_asked_for(self):
        counts = np.zeros((4, 4), dtype=int)
        counts[0, 0] = 3
        assert len(pick_windows(counts, 6)) == 1

    def test_reports_the_pool_it_chose_from(self):
        """A rank means nothing without the number of candidates."""
        counts = np.arange(1, 26).reshape(5, 5)
        picks = pick_windows(counts, 3)
        assert all(p["n_nonempty_windows"] == 25 for p in picks)

    def test_coordinates_match_the_count(self):
        counts = np.zeros((5, 5), dtype=int)
        counts[2, 3] = 99
        pick = pick_windows(counts, 1)[0]
        assert (pick["grid_x"], pick["grid_y"]) == (3, 2)
        assert pick["n_cells"] == 99


class TestStretch:
    def test_maps_bounds_onto_the_full_range(self):
        out = stretch(np.array([[100, 2365]]), 100.0, 2365.0)
        assert out[0, 0] == 0
        assert out[0, 1] == 255

    def test_clips_outside_the_bounds(self):
        """Values past the display range saturate rather than wrapping."""
        out = stretch(np.array([[0, 99999]]), 100.0, 2365.0)
        assert out[0, 0] == 0
        assert out[0, 1] == 255

    def test_degenerate_bounds_do_not_divide_by_zero(self):
        """A uniform window has lo == hi, which a naive scale would divide by."""
        out = stretch(np.array([[7, 7]]), 7.0, 7.0)
        assert out.dtype == np.uint8
        assert out[0, 0] == 0

    def test_returns_eight_bit(self):
        assert stretch(np.array([[0, 1000]]), 0.0, 2000.0).dtype == np.uint8

    def test_is_linear_between_the_bounds(self):
        out = stretch(np.array([[0, 50, 100]]), 0.0, 100.0)
        assert out[0, 1] == pytest.approx(127, abs=1)


class TestComposite:
    def test_single_grey_plane(self):
        plane = np.array([[0, 255]], dtype=np.uint8)
        rgb = composite([(plane, (1.0, 1.0, 1.0))])
        assert rgb.shape == (1, 2, 3)
        assert tuple(rgb[0, 1]) == (255, 255, 255)

    def test_two_channels_land_in_their_own_hues(self):
        """Marker into magenta, nuclear into green, which is the pair that is drawn."""
        marker = np.array([[255, 0]], dtype=np.uint8)
        nuclear = np.array([[0, 255]], dtype=np.uint8)
        rgb = composite([(marker, (1.0, 0.0, 1.0)), (nuclear, (0.0, 1.0, 0.0))])
        assert tuple(rgb[0, 0]) == (255, 0, 255)
        assert tuple(rgb[0, 1]) == (0, 255, 0)

    def test_overlap_saturates_without_wrapping(self):
        """Two bright channels sum past 255, which must clip and not overflow uint8."""
        a = np.array([[255]], dtype=np.uint8)
        rgb = composite([(a, (1.0, 0.0, 1.0)), (a, (1.0, 1.0, 0.0))])
        assert tuple(rgb[0, 0]) == (255, 255, 255)
        assert rgb.dtype == np.uint8

    def test_output_is_uint8(self):
        assert composite([(np.zeros((2, 2), dtype=np.uint8), (1.0, 1.0, 1.0))]).dtype == np.uint8


def _rows(*spec):
    """Marker rows as (name, role, compartment, background) tuples."""
    return [
        {
            "channel_number": i + 1,
            "cycle_number": 1,
            "marker_name": name,
            "channel_role": role,
            "channel_compartment": comp,
            "background": bg,
        }
        for i, (name, role, comp, bg) in enumerate(spec)
    ]


class TestSelectNuclearChannels:
    def test_the_exemplar001_regression(self):
        """Three nuclear stains, none named DAPI.

        This is the case that failed the run: the old code matched the literal
        "DAPI" against the channel names, found nothing, and raised "no channel
        matching 'DAPI'" while the sheet in the same task said `dna` three times.
        """
        names = ["DNA_6", "ELANE", "DNA_7", "CD11B", "DNA_8", "ECAD"]
        rows = _rows(
            ("DNA_6", "dna", "nuclear", None),
            ("ELANE", "marker", "cytoplasm", None),
            ("DNA_7", "dna", "nuclear", None),
            ("CD11B", "marker", "cytoplasm", None),
            ("DNA_8", "dna", "nuclear", None),
            ("ECAD", "marker", "cytoplasm", None),
        )
        got, how = select_nuclear_channels(names, rows)
        assert got == ["DNA_6", "DNA_7", "DNA_8"]
        assert how == "channel_role 'dna'"

    def test_ordered_by_the_store_not_the_sheet(self):
        """The table's column order is what indexes the pixels."""
        names = ["DNA_8", "DNA_6"]
        rows = _rows(("DNA_6", "dna", None, None), ("DNA_8", "dna", None, None))
        got, _ = select_nuclear_channels(names, rows)
        assert got == ["DNA_8", "DNA_6"]

    def test_channel_dropped_from_the_store_is_not_returned(self):
        """The sheet says what was acquired; the table says what survived."""
        rows = _rows(("DNA_6", "dna", None, None), ("DNA_7", "dna", None, None))
        got, _ = select_nuclear_channels(["DNA_6"], rows)
        assert got == ["DNA_6"]

    def test_no_marker_sheet_falls_back_to_dapi(self):
        got, how = select_nuclear_channels(["DAPI_1", "CD45"], None)
        assert got == ["DAPI_1"]
        assert "no marker sheet given" in how

    def test_explicit_pattern_without_a_sheet(self):
        got, how = select_nuclear_channels(["Hoechst", "CD45"], None, pattern="hoechst")
        assert got == ["Hoechst"]
        assert "hoechst" in how

    def test_empty_when_nothing_matches(self):
        """Empty rather than raising, so the caller can name the route in the error."""
        rows = _rows(("CD45", "marker", None, None))
        got, how = select_nuclear_channels(["CD45"], rows)
        assert got == []
        assert how == "channel_role 'dna'"


class TestBoundariesName:
    @pytest.mark.parametrize("region", ["instanseg_cells", "cellpose_nuclei", "cellpose_boundaries"])
    def test_is_the_tables_region(self, region):
        assert boundaries_name([region, region], "t", [region, "other"]) == region

    def test_more_than_one_region_is_an_error(self):
        with pytest.raises(ValueError, match="'t'.*one shapes element"):
            boundaries_name(["a", "b"], "t", ["a", "b"])

    def test_no_region_is_an_error(self):
        with pytest.raises(ValueError, match="'t'.*one shapes element"):
            boundaries_name([], "t", ["a"])

    def test_region_absent_from_store_is_an_error(self):
        with pytest.raises(ValueError, match="'t'.*gone_cells"):
            boundaries_name(["gone_cells"], "t", ["a"])


# Store-backed images ------------------------------------------------------------------------


def write_store(path, data, names, shapes=None):
    """A real spatialdata store with one 2-level image `core` and optional shapes elements."""
    import spatialdata as sd
    from spatialdata.models import Image2DModel

    image = Image2DModel.parse(
        data, dims=("c", "y", "x"), c_coords=names, scale_factors=[2], chunks=(1, 32, 32)
    )
    sdata = sd.SpatialData(images={"core": image}, shapes=shapes or {})
    sdata.attrs["cell_segmentation_image"] = "core"
    sdata.write(path)
    return path


def decode(path):
    from PIL import Image

    with Image.open(path) as im:
        assert im.format == "JPEG"
        return np.asarray(im.convert("L"), dtype=np.float64)


class TestOverview:
    def test_overview_without_region(self, tmp_path):
        from qc_images import render_overview

        data = np.random.default_rng(0).integers(0, 1000, size=(2, 64, 64), dtype=np.uint16)
        store = write_store(tmp_path / "s.zarr", data, ["DNA", "CD45"])
        out = render_overview(store, "core", 0, tmp_path)
        assert out == {"file": "overview.jpg", "scale": 1, "region_area_px": None, "region_shapes": None}
        assert decode(tmp_path / "overview.jpg").shape == (64, 64)

    def test_region_area_is_in_full_resolution_pixels(self, tmp_path):
        """sopa keeps the tissue ROI in coarse pixels with a scale to global; the area is in image pixels."""
        import geopandas as gpd
        from qc_images import render_overview
        from shapely.geometry import box
        from spatialdata.models import ShapesModel
        from spatialdata.transformations import Scale

        roi = ShapesModel.parse(
            gpd.GeoDataFrame(geometry=[box(2, 2, 12, 7)]),
            transformations={"global": Scale([2.0, 2.0], axes=("x", "y"))},
        )
        data = np.zeros((1, 64, 64), dtype=np.uint16)
        store = write_store(tmp_path / "s.zarr", data, ["DNA"], {"region_of_interest": roi})
        out = render_overview(store, "core", 0, tmp_path)
        assert out["region_shapes"] == "region_of_interest"
        assert out["region_area_px"] == pytest.approx(200.0)  # 20 x 10 at full resolution
        # The outline is drawn in yellow on a black image.
        from PIL import Image

        rgb = np.asarray(Image.open(tmp_path / "overview.jpg").convert("RGB"), dtype=int)
        assert rgb[4, 10, 0] > 150 and rgb[4, 10, 1] > 150 and rgb[4, 10, 2] < 100


def write_before(path, data):
    import tifffile

    tifffile.imwrite(path, data, ome=True, photometric="minisblack", metadata={"axes": "CYX"})
    return path


WINDOWS = [{"x0": 0, "y0": 0, "width": 32, "height": 32}, {"x0": 32, "y0": 32, "width": 32, "height": 32}]


def backsub_case(tmp_path, after_of):
    """Before A, AF, B; the store keeps A and B, as after `after_of(before plane)`."""
    rng = np.random.default_rng(1)
    before = rng.integers(100, 4000, size=(3, 64, 64), dtype=np.uint16)
    after = np.stack([after_of(before[0]), after_of(before[2])]).astype(np.uint16)
    store = write_store(tmp_path / "s.zarr", after, ["A", "B"])
    return store, write_before(tmp_path / "before.ome.tif", before), before


class TestBacksub:
    def test_backsub_pairs_only_subtracted_channels(self, tmp_path):
        from qc_images import render_backsub
        from qc_metrics import backsub_pairs

        rows = [
            {"channel_number": 1, "cycle_number": 1, "marker_name": "A", "background": "AF"},
            {"channel_number": 2, "cycle_number": 1, "marker_name": "AF", "background": None},
            {"channel_number": 3, "cycle_number": 1, "marker_name": "B", "background": None},
        ]
        pairs = backsub_pairs(rows, ["A", "B"])
        assert pairs == [("A", 0, 0)]
        store, before, _ = backsub_case(tmp_path, lambda p: p)
        out = render_backsub(before, store, "core", pairs, WINDOWS, tmp_path)
        assert [c["name"] for c in out["channels"]] == ["A"]
        ch = out["channels"][0]
        assert (ch["before"], ch["after"]) == ("bs_0_before.jpg", "bs_0_after.jpg")
        for f in (ch["before"], ch["after"]):
            assert decode(tmp_path / f).shape == (64, 64)
        assert len(ch["zooms"]) == 2
        assert {z["size"] for z in ch["zooms"]} == {32}  # the image is smaller than 400 px

    def test_backsub_shared_display_bounds(self, tmp_path):
        """Halving the signal must look darker, which a per-image stretch would hide."""
        from qc_images import render_backsub

        store, before, raw = backsub_case(tmp_path, lambda p: p // 2)
        out = render_backsub(before, store, "core", [("A", 0, 0)], WINDOWS, tmp_path)
        ch = out["channels"][0]
        zoomed = np.concatenate([raw[0, :32, :32].ravel(), raw[0, 32:, 32:].ravel()])  # both windows, whole
        assert ch["display_min"] == pytest.approx(np.percentile(zoomed, 1.0))
        assert ch["display_max"] == pytest.approx(np.percentile(zoomed, 99.5))
        for z in ch["zooms"]:
            assert decode(tmp_path / z["after"]).mean() < 0.75 * decode(tmp_path / z["before"]).mean()
        assert decode(tmp_path / ch["after"]).mean() < 0.75 * decode(tmp_path / ch["before"]).mean()


class TestProjection:
    def test_projection_crop_matches_full_projection(self, tmp_path, monkeypatch):
        import geopandas as gpd
        import spatialdata as sd
        from project_channels import project
        from qc_images import project_window, render_projection
        from shapely.geometry import box

        rng = np.random.default_rng(2)
        names = ["DNA_1", "DNA_2", "CD45", "ECAD"]
        store = write_store(
            tmp_path / "s.zarr", rng.integers(0, 1000, size=(4, 64, 64), dtype=np.uint16), names
        )
        sheet = tmp_path / "m.csv"
        sheet.write_text(
            "channel_number,cycle_number,marker_name,segmentation\n"
            "1,1,DNA_1,nuclear\n2,2,DNA_2,nuclear\n3,1,CD45,cell\n4,1,ECAD,cell\n"
        )
        monkeypatch.chdir(tmp_path)
        summary = project(store, sheet, method="max", low=1, high=99, sigma=1.5, prefix="core")
        full = np.asarray(next(iter(sd.read_zarr(store)["core_projected"]["scale0"].values())).data) / 65535

        import zarr

        image = zarr.open_array(str(store / "images" / "core" / "s0"), mode="r")
        # Inside, across the 32 px chunk seam, and against the image edge.
        for x0, y0, w, h in [(10, 12, 30, 25), (40, 40, 24, 24), (0, 0, 20, 64)]:
            nuclear, cell = project_window(image, summary, names, x0, y0, w, h)
            np.testing.assert_allclose(nuclear, full[0, y0 : y0 + h, x0 : x0 + w], atol=1 / 255)
            np.testing.assert_allclose(cell, full[1, y0 : y0 + h, x0 : x0 + w], atol=1 / 255)

        windows = [
            {"x0": 10, "y0": 12, "width": 30, "height": 25, "density_band": "dense", "grid_x": 0, "grid_y": 1}
        ]
        cells = gpd.GeoDataFrame(geometry=[box(15, 15, 25, 25)])
        (tmp_path / "out").mkdir()
        out = render_projection(store, "core", summary, names, windows, cells, tmp_path / "out")
        assert out["summary"] == summary
        assert out["crops"] == [{"file": "proj_dense_0_1.jpg", "x0": 10, "y0": 12, "width": 30, "height": 25}]
        assert decode(tmp_path / "out" / "proj_dense_0_1.jpg").shape == (25, 30)


# main(): optional sections ------------------------------------------------------------------


def run_main(tmp_path, monkeypatch, *extra, store=None):
    """qc_images.main on a four-cell store (by default its image is A, B); returns the index."""
    import json
    import sys

    import qc_images
    from test_qc_metrics_store import make_cell_store

    if store is None:
        store = make_cell_store(tmp_path, np.full((2, 40, 40), 50, dtype=np.uint16), ["A", "B"])
    out = tmp_path / "out"
    argv = ["qc_images.py", "--sdata", str(store), "--table", "cellpose_table", "--out-dir", str(out)]
    monkeypatch.setattr(sys, "argv", [*argv, "--nuclear-pattern", "A", *map(str, extra)])
    assert qc_images.main() == 0
    return json.loads((out / "qc_images.json").read_text())


def boom(*_args, **_kw):
    raise ValueError("boom")


class TestMainOptionalSections:
    def test_overview_error_is_recorded(self, tmp_path, monkeypatch, capsys):
        import qc_images

        monkeypatch.setattr(qc_images, "region_polygons", boom)
        index = run_main(tmp_path, monkeypatch)
        assert index["overview"] == {"error": "ValueError: boom"}
        assert len(index["crops"]) == 1
        err = capsys.readouterr().err
        assert err.startswith("[qc_images] overview skipped: ") and err.count("\n") == 1

    def test_backsub_error_is_recorded(self, tmp_path, monkeypatch, capsys):
        import qc_images

        before = write_before(tmp_path / "before.ome.tif", np.full((3, 40, 40), 90, dtype=np.uint16))
        sheet = tmp_path / "original.csv"
        sheet.write_text("channel_number,cycle_number,marker_name,background\n1,1,A,\n2,1,AF,\n3,1,B,AF\n")
        monkeypatch.setattr(qc_images, "render_backsub", boom)
        index = run_main(tmp_path, monkeypatch, "--before-image", before, "--original-markers", sheet)
        assert index["backsub"] == {"error": "ValueError: boom"}
        assert "file" in index["overview"]
        err = capsys.readouterr().err
        assert err.startswith("[qc_images] backsub skipped: ") and err.count("\n") == 1

    def test_projection_error_is_recorded(self, tmp_path, monkeypatch, capsys):
        import json

        summary = {"sigma": 0, "method": "max", "channels": {"nuclear": [{"marker": "X", "lo": 0, "hi": 1}]}}
        (tmp_path / "p.json").write_text(json.dumps(summary))
        index = run_main(tmp_path, monkeypatch, "--projection-json", tmp_path / "p.json")
        assert index["projection"]["error"].startswith("ValueError: the projection summary uses 'X'")
        err = capsys.readouterr().err
        assert err.startswith("[qc_images] projection skipped: ") and err.count("\n") == 1


def test_nuclear_channel_indexed_by_the_image_labels(tmp_path, monkeypatch):
    """The table lists A, B; the image holds B, A. A's pixels are the ramp, B's are zero."""
    import json

    from test_qc_metrics_store import make_cell_store

    ramp = np.arange(1600, dtype=np.uint16).reshape(40, 40)
    store = make_cell_store(tmp_path, np.stack([np.zeros_like(ramp), ramp]), ["A", "B"])
    meta = store / "images" / "core" / "zarr.json"
    attrs = json.loads(meta.read_text())
    attrs["attributes"]["ome"]["omero"]["channels"] = [{"label": "B"}, {"label": "A"}]
    meta.write_text(json.dumps(attrs))
    index = run_main(tmp_path, monkeypatch, store=store)
    assert index["crops"][0]["display_max"] > 0
    assert decode(tmp_path / "out" / index["overview"]["file"]).mean() > 0
