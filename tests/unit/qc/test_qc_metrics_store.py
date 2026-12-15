"""The half of qc_metrics.py that reads a SpatialData store.

Split from test_qc_metrics.py because these need zarr and pyarrow while the metric
arithmetic needs only numpy. Keeping them apart means a failure here points at the
store layout and a failure there points at the maths.

Every store is built in tmp_path rather than mocked. The encodings under test are
exactly the ones real pipeline output uses -- AnnData writes a dataframe column
three different ways depending on dtype -- and a mock would assert what this file
already believes rather than what spatialdata writes.
"""

import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import zarr
from qc_metrics import (
    channel_histograms,
    collect,
    image_channel_labels,
    mean_columns,
    read_column,
    row_areas,
    segmentation_image_element,
)


def make_image(store, element, data):
    """One image element with an s0 array and the omero channel labels beside it.

    Mirrors the layout verified against real output: the array lives at
    `images/<element>/s0`, and channel names live in the group metadata under
    `attributes.ome.omero.channels[].label`.
    """
    images = store / "images" / element
    images.mkdir(parents=True)
    arr = zarr.create_array(store=str(images / "s0"), shape=data.shape, dtype=data.dtype, chunks=(1, 4, 4))
    arr[:] = data
    labels = [f"ch{i}" for i in range(data.shape[0])]
    (images / "zarr.json").write_text(
        json.dumps(
            {
                "zarr_format": 3,
                "node_type": "group",
                "attributes": {"ome": {"omero": {"channels": [{"label": name} for name in labels]}}},
            }
        )
    )
    return labels


def write_strings(root, path, values, encoding):
    """One string column in AnnData's nullable-string or categorical encoding."""
    group = root.create_group(path)
    if encoding == "nullable-string-array":
        group.attrs["encoding-type"] = encoding
        group.create_array("values", shape=(len(values),), dtype="<U32")[:] = np.array(values, dtype="<U32")
        group.create_array("mask", shape=(len(values),), dtype="bool")[:] = False
        return
    cats = sorted(set(values))
    group.attrs["encoding-type"] = "categorical"
    group.create_array("categories", shape=(len(cats),), dtype="<U32")[:] = np.array(cats, dtype="<U32")
    group.create_array("codes", shape=(len(values),), dtype="i1")[:] = [cats.index(v) for v in values]


def make_table(store, areas, centroids, channel_names, name="table", shapes_name="cellpose_boundaries"):
    """A minimal 3.0 AnnData table: {marker}_mean then {marker}_median columns in X."""
    root = zarr.open_group(str(store / "tables" / name), mode="w")
    root.create_array("obs/cell_area", shape=(len(areas),), dtype="f8")[:] = areas
    root.create_array("obsm/spatial", shape=centroids.shape, dtype="f8")[:] = centroids

    n = len(channel_names)
    write_strings(
        root,
        "var/_index",
        [f"{c}_mean" for c in channel_names] + [f"{c}_median" for c in channel_names],
        "nullable-string-array",
    )
    write_strings(root, "var/marker", list(channel_names) * 2, "categorical")
    write_strings(root, "var/statistic", ["mean"] * n + ["median"] * n, "categorical")
    # Means are 1..n, medians 100+; a wrong column choice changes any ratio.
    x = np.tile(np.concatenate([np.arange(1, n + 1), 100 + np.arange(n)]).astype("f4"), (len(areas), 1))
    root.create_array("X", shape=x.shape, dtype="f4")[:] = x

    # obs/region as categorical, the other real encoding.
    write_strings(root, "obs/region", [shapes_name] * len(areas), "categorical")


def make_patches(store, bboxes):
    """The image_patches shapes element, as a geopandas-written parquet would be."""
    d = store / "shapes" / "image_patches"
    d.mkdir(parents=True)
    table = pa.table({"bboxes": pa.array([list(b) for b in bboxes], type=pa.list_(pa.int64()))})
    pq.write_table(table, d / "shapes.parquet")


@pytest.fixture
def store(tmp_path):
    """A two-channel 1x8x8 store with four cells and two patches."""
    s = tmp_path / "sample.zarr"
    s.mkdir()
    data = np.zeros((2, 8, 8), dtype=np.uint16)
    data[0, 0, 0] = 100
    data[0, 1, 1] = 300
    data[1, :, :] = 7
    names = make_image(s, "sample", data)
    # sopa's reader names the segmentation image in the root attributes.
    (s / "zarr.json").write_text(
        json.dumps(
            {"zarr_format": 3, "node_type": "group", "attributes": {"cell_segmentation_image": "sample"}}
        )
    )
    areas = np.array([4.0, 50.0, 900.0, 1000.0])
    centroids = np.array([[1.0, 1.0], [2.0, 2.0], [6.0, 6.0], [7.0, 7.0]])
    make_table(s, areas, centroids, names)
    make_patches(s, [[0, 0, 4, 4], [4, 4, 8, 8]])
    return s


class TestReadColumn:
    def test_plain_array(self, store):
        col = read_column(zarr.open_group(str(store / "tables/table"), mode="r")["obs"]["cell_area"])
        assert list(col) == [4.0, 50.0, 900.0, 1000.0]

    def test_categorical_is_expanded(self, store):
        """obs/region and obs/slide arrive as categories plus codes, not strings."""
        col = read_column(zarr.open_group(str(store / "tables/table"), mode="r")["obs"]["region"])
        assert list(col) == ["cellpose_boundaries"] * 4

    def test_nullable_string(self, store):
        col = read_column(zarr.open_group(str(store / "tables/table"), mode="r")["var"]["_index"])
        assert list(col) == ["ch0_mean", "ch1_mean", "ch0_median", "ch1_median"]

    def test_unknown_encoding_refused(self, tmp_path):
        """Guessing from the group's keys would break on the first added key."""
        g = zarr.open_group(str(tmp_path / "x.zarr"), mode="w")
        node = g.create_group("weird")
        node.attrs["encoding-type"] = "something-new"
        with pytest.raises(ValueError, match="unsupported AnnData column encoding"):
            read_column(node)


class TestMeanColumns:
    def test_mean_columns_select_means(self, store):
        table = zarr.open_group(str(store / "tables/table"), mode="r")
        assert mean_columns(table) == (["ch0", "ch1"], [0, 1])

    def test_mean_columns_marker_with_underscore(self, tmp_path):
        s = tmp_path / "u.zarr"
        s.mkdir()
        make_table(s, np.array([1.0]), np.array([[0.0, 0.0]]), ["CD45_RO", "DAPI"])
        table = zarr.open_group(str(s / "tables/table"), mode="r")
        assert mean_columns(table) == (["CD45_RO", "DAPI"], [0, 1])

    def test_real_anndata_table(self, tmp_path):
        pytest.importorskip("spatialdata")
        from aggregate_compartments import obs_columns
        from test_aggregate_compartments import table as real_table, three_cells

        t = real_table(obs_extra=obs_columns(three_cells(), "cells", None, None))
        t.write_zarr(str(tmp_path / "store" / "tables" / "t"))
        table = zarr.open_group(str(tmp_path / "store" / "tables" / "t"), mode="r")
        assert mean_columns(table) == (["DAPI", "CD3"], [0, 1])
        assert isinstance(table["X"], zarr.Array)
        assert list(row_areas(table)) == list(t.obs["cell_area"])

    def test_2x_table_refused(self, store):
        table = zarr.open_group(str(store / "tables/table"), mode="r+")
        del table["var"]["statistic"]
        with pytest.raises(ValueError, match="before 3.0"):
            mean_columns(table)

    def test_nuclei_only_areas(self, store):
        table = zarr.open_group(str(store / "tables/table"), mode="r+")
        del table["obs"]["cell_area"]
        table.create_array("obs/nucleus_area", shape=(4,), dtype="f8")[:] = [1.0, 2.0, 3.0, 4.0]
        assert list(row_areas(table)) == [1.0, 2.0, 3.0, 4.0]


class TestSegmentationImageElement:
    def test_names_the_attribute_element(self, store):
        assert segmentation_image_element(store) == "sample"

    def test_a_kept_projection_beside_it_is_ignored(self, store):
        make_image(store, "sample_projected", np.zeros((2, 8, 8), dtype=np.uint16))
        assert segmentation_image_element(store) == "sample"

    def test_missing_attribute_refused(self, store):
        (store / "zarr.json").write_text('{"zarr_format": 3, "node_type": "group", "attributes": {}}')
        with pytest.raises(ValueError, match="no 'cell_segmentation_image' attribute"):
            segmentation_image_element(store)

    def test_attribute_naming_an_absent_element_refused(self, store):
        (store / "zarr.json").write_text(
            json.dumps(
                {"zarr_format": 3, "node_type": "group", "attributes": {"cell_segmentation_image": "gone"}}
            )
        )
        with pytest.raises(ValueError, match=r"'gone'.*\['sample'\]"):
            segmentation_image_element(store)

    def test_not_a_store_refused(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="not a SpatialData store"):
            segmentation_image_element(tmp_path / "nope.zarr")


class TestImageChannelLabels:
    def test_reads_omero_labels(self, store):
        assert image_channel_labels(store, "sample") == ["ch0", "ch1"]

    def test_missing_element_refused(self, store):
        with pytest.raises(FileNotFoundError, match="not an image element"):
            image_channel_labels(store, "absent")

    def test_missing_omero_block_refused(self, store):
        (store / "images" / "sample" / "zarr.json").write_text('{"attributes": {}}')
        with pytest.raises(ValueError, match="no attributes.ome.omero.channels"):
            image_channel_labels(store, "sample")


class TestChannelHistograms:
    def test_counts_every_pixel_exactly(self, store):
        arr = zarr.open_array(str(store / "images/sample/s0"), mode="r")
        hists, dtype_max = channel_histograms(arr)
        assert dtype_max == 65535
        assert len(hists) == 2
        # Channel 0: 62 zeros, one 100, one 300, over 64 pixels.
        assert hists[0][0] == 62
        assert hists[0][100] == 1
        assert hists[0][300] == 1
        assert hists[0].sum() == 64
        assert hists[1][7] == 64

    def test_band_size_does_not_change_the_result(self, store):
        """Streaming is an implementation detail; the histogram must not depend on it.

        This is the property that makes the row-band loop safe to tune for memory.
        """
        arr = zarr.open_array(str(store / "images/sample/s0"), mode="r")
        one_band, _ = channel_histograms(arr, band_rows=8)
        many_bands, _ = channel_histograms(arr, band_rows=1)
        assert np.array_equal(one_band[0], many_bands[0])
        assert np.array_equal(one_band[1], many_bands[1])

    def test_non_3d_refused(self, tmp_path):
        arr = zarr.create_array(store=str(tmp_path / "flat.zarr"), shape=(4, 4), dtype="u2")
        with pytest.raises(ValueError, match=r"expected a \(c, y, x\) image"):
            channel_histograms(arr)

    def test_signed_dtype_refused(self, tmp_path):
        """Exact histograms index by value, so a negative value has no bin."""
        arr = zarr.create_array(store=str(tmp_path / "signed.zarr"), shape=(1, 4, 4), dtype="i2")
        with pytest.raises(ValueError, match="is signed"):
            channel_histograms(arr)


class TestCollect:
    def test_reads_the_named_table(self, store):
        import shutil

        shutil.rmtree(store / "tables" / "table")
        make_table(
            store,
            np.array([4.0, 50.0]),
            np.array([[1.0, 1.0], [2.0, 2.0]]),
            ["ch0", "ch1"],
            name="instanseg_table",
            shapes_name="instanseg_cells",
        )
        assert (
            collect(store, table="instanseg_table", min_cell_area=10.0, markers=None)["cells"]["n_cells"] == 2
        )

    def test_records_the_table_it_read(self, store):
        """With two methods a sample has two JSONs; each says which table it measured."""
        assert collect(store, table="table", min_cell_area=10.0, markers=None)["table"] == "table"

    def test_missing_table_names_it(self, store):
        with pytest.raises(FileNotFoundError, match="nope"):
            collect(store, table="nope", min_cell_area=10.0, markers=None)

    def test_end_to_end(self, store):
        m = collect(store, table="table", min_cell_area=10.0, markers=None)
        assert m["image_element"] == "sample"
        assert m["image"]["shape_cyx"] == [2, 8, 8]
        assert m["image"]["dtype"] == "uint16"
        assert m["cells"]["n_cells"] == 4
        assert m["cells"]["n_below_min_cell_area"] == 1
        assert m["channels"]["n_channels"] == 2
        assert m["channels"]["table_matches_image"] is True
        assert sorted(m["channels"]["per_channel"]) == ["ch0", "ch1"]
        assert m["patches"]["n_patches"] == 2
        assert m["patches"]["n_empty_patches"] == 0

    def test_output_is_json_serialisable(self, store):
        """The whole point is a machine-readable file, so numpy scalars must not leak.

        json.dumps on a np.int64 raises, and it would only be discovered on a real
        run rather than here.
        """
        json.dumps(collect(store, table="table", min_cell_area=10.0, markers=None))

    def test_marker_mismatch_is_reported_not_raised(self, store):
        """QC observes; it does not decide. A mismatch is a field, not an exception."""
        m = collect(store, table="table", min_cell_area=10.0, markers=["wrong", "names"])
        assert m["channels"]["matches_marker_sheet"] is False
        assert m["channels"]["marker_sheet_names"] == ["wrong", "names"]

    def test_marker_match_reported(self, store):
        m = collect(store, table="table", min_cell_area=10.0, markers=["ch0", "ch1"])
        assert m["channels"]["matches_marker_sheet"] is True

    def test_untiled_run_has_no_patches(self, store):
        """Absent, not zero: a reader must tell "not tiled" from "tiled and empty"."""
        (store / "shapes" / "image_patches" / "shapes.parquet").unlink()
        assert collect(store, table="table", min_cell_area=10.0, markers=None)["patches"] is None

    def test_table_image_disagreement_is_caught(self, store):
        """If the table and image disagree, every per-cell intensity is ambiguous."""
        meta = store / "images" / "sample" / "zarr.json"
        meta.write_text(
            json.dumps(
                {"attributes": {"ome": {"omero": {"channels": [{"label": "other"}, {"label": "names"}]}}}}
            )
        )
        m = collect(store, table="table", min_cell_area=10.0, markers=None)
        assert m["channels"]["table_matches_image"] is False

    def test_histograms_named_by_the_image(self, store):
        """Pixels come from the image, so its labels name them even when the table's order differs."""
        meta = store / "images" / "sample" / "zarr.json"
        meta.write_text(
            json.dumps({"attributes": {"ome": {"omero": {"channels": [{"label": "ch1"}, {"label": "ch0"}]}}}})
        )
        m = collect(store, table="table", min_cell_area=10.0, markers=None)
        assert m["channels"]["table_matches_image"] is False
        # Image channel 0 holds the 100 and 300 pixels; it is labelled ch1.
        assert m["channels"]["per_channel"]["ch1"]["max"] == 300
        assert m["channels"]["per_channel"]["ch0"]["max"] == 7

    def test_table_with_fewer_channels_is_reported_not_raised(self, store):
        import shutil

        shutil.rmtree(store / "tables" / "table")
        make_table(store, np.array([4.0]), np.array([[1.0, 1.0]]), ["ch0"])
        m = collect(store, table="table", min_cell_area=10.0, markers=None)
        assert m["channels"]["table_matches_image"] is False
        assert sorted(m["channels"]["per_channel"]) == ["ch0", "ch1"]


class TestCycleRatio:
    def test_cycles_are_the_compared_pair(self, store):
        """DNA in cycles 2 and 4 of 1..5: the labels name the pair's cycles, not the sheet's span."""
        rows = [
            {"channel_number": i + 1, "cycle_number": c, "marker_name": n, "channel_role": role}
            for i, (n, c, role) in enumerate(
                [("CD3", 1, "marker"), ("ch0", 2, "dna"), ("ch1", 4, "dna"), ("CD8", 5, "marker")]
            )
        ]
        r = collect(store, table="table", min_cell_area=10.0, marker_rows=rows)["cycle_ratio"]
        assert (r["first_channel"], r["last_channel"]) == ("ch0", "ch1")
        assert (r["first_cycle"], r["last_cycle"]) == (2, 4)


def add_links(store, table, n_nuclei, cytoplasm_area, nuclei_name, linked):
    """obs columns from LINK_COMPARTMENTS and the nuclei element with its link column."""
    root = zarr.open_group(str(store / "tables" / table), mode="a")
    root.create_array("obs/n_nuclei", shape=(len(n_nuclei),), dtype="i8")[:] = n_nuclei
    root.create_array("obs/cytoplasm_area", shape=(len(n_nuclei),), dtype="f8")[:] = cytoplasm_area
    d = store / "shapes" / nuclei_name
    d.mkdir(parents=True)
    pq.write_table(pa.table({"linked_cell_id": pa.array(linked, type=pa.string())}), d / "shapes.parquet")


class TestLinking:
    def test_counts_from_table_and_nuclei(self, store):
        add_links(
            store,
            "table",
            [0, 1, 2, 1],
            [np.nan, 5.0, 0.0, 3.0],
            "m_nuclei",
            ["a", None, "b", "b", None, "c"],
        )
        (store / "tables" / "table").rename(store / "tables" / "m_table")
        m = collect(store, table="m_table", min_cell_area=10.0, markers=None)
        assert m["linking"] == {
            "cells_by_n_nuclei": {"0": 1, "1": 2, "2+": 1},
            "unlinked_nuclei": 2,
            "empty_cytoplasm": 1,
        }
        json.dumps(m)

    def test_absent_without_nuclei(self, store):
        assert "linking" not in collect(store, table="table", min_cell_area=10.0, markers=None)

    def test_missing_nuclei_element_names_it(self, store):
        add_links(store, "table", [1, 1, 1, 1], [1.0] * 4, "other_nuclei", [])
        (store / "tables" / "table").rename(store / "tables" / "m_table")
        with pytest.raises(FileNotFoundError, match="m_nuclei"):
            collect(store, table="m_table", min_cell_area=10.0, markers=None)

    def test_no_nucleus_anywhere_and_no_element_is_zero_unlinked(self, store):
        """An empty nuclei frame writes no element; with no linked nucleus none is expected."""
        add_links(store, "table", [0, 0, 0, 0], [np.nan] * 4, "other_nuclei", [])
        (store / "tables" / "table").rename(store / "tables" / "m_table")
        m = collect(store, table="m_table", min_cell_area=10.0, markers=None)
        assert m["linking"]["unlinked_nuclei"] == 0
        assert m["linking"]["cells_by_n_nuclei"] == {"0": 4, "1": 0, "2+": 0}


# Four 6x6 square cells on a 40x40 grid, one per 20 px window quadrant.
SQUARES = [(2, 2, 8, 8), (24, 2, 30, 8), (2, 24, 8, 30), (24, 24, 30, 30)]


def make_cell_store(tmp_path, after, names, squares=SQUARES):
    """A store whose image is `after` (c, y, x), named `names`, with one square cell per square."""
    import geopandas as gpd
    from shapely.geometry import box

    s = tmp_path / "core.zarr"
    s.mkdir()
    make_image(s, "core", after)
    meta = s / "images" / "core" / "zarr.json"
    attrs = json.loads(meta.read_text())
    attrs["attributes"]["ome"]["omero"]["channels"] = [{"label": n} for n in names]
    meta.write_text(json.dumps(attrs))
    (s / "zarr.json").write_text(
        json.dumps(
            {"zarr_format": 3, "node_type": "group", "attributes": {"cell_segmentation_image": "core"}}
        )
    )
    cells = [box(*q) for q in squares]
    centroids = np.array([[c.centroid.x, c.centroid.y] for c in cells])
    make_table(s, np.array([c.area for c in cells]), centroids, names, name="cellpose_table")
    (s / "shapes" / "cellpose_boundaries").mkdir(parents=True)
    gpd.GeoDataFrame(geometry=cells).to_parquet(s / "shapes" / "cellpose_boundaries" / "shapes.parquet")
    return s


def write_before(path, data):
    import tifffile

    tifffile.imwrite(path, data, ome=True, photometric="minisblack", metadata={"axes": "CYX"})
    return path


def sheet_rows(*specs):
    """Original marker sheet rows, as read_marker_cycles returns them, from (name, background)."""
    return [
        {"channel_number": i + 1, "cycle_number": 1, "marker_name": n, "background": bg}
        for i, (n, bg) in enumerate(specs)
    ]


def three_channel_before(tmp_path):
    """Before image A=10, AF=20, B=30 everywhere; store after backsub removed AF: A=4, B=12."""
    before = np.stack([np.full((40, 40), v, dtype=np.uint16) for v in (10, 20, 30)])
    after = np.stack([np.full((40, 40), v, dtype=np.uint16) for v in (4, 12)])
    store = make_cell_store(tmp_path, after, ["A", "B"])
    return store, write_before(tmp_path / "before.ome.tif", before)


class TestBeforePairing:
    def test_pairs_by_position_without_original_sheet(self, tmp_path):
        store, _ = three_channel_before(tmp_path)
        tif = write_before(tmp_path / "two.ome.tif", np.full((2, 40, 40), 9, dtype=np.uint16))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif)
        assert m["before"]["matched_by"] == "position"
        assert m["channels"]["per_channel"]["B"]["before"]["max"] == 9
        assert "backsub_cells" not in m

    def test_pairs_by_name_when_backsub_removed_a_channel(self, tmp_path):
        store, tif = three_channel_before(tmp_path)
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert m["before"]["matched_by"] == "name"
        assert m["before"]["removed"] == ["AF"]
        assert "error" not in m["before"]
        # B is the third before channel, not the second: paired by name, not position.
        assert m["channels"]["per_channel"]["B"]["before"]["max"] == 30
        assert m["channels"]["per_channel"]["A"]["before"]["max"] == 10
        json.dumps(m)

    def test_removed_read_from_the_image_labels(self, tmp_path):
        """The pairs index the image by its labels, so `removed` must name channels from them too."""
        store, tif = three_channel_before(tmp_path)
        root = zarr.open_group(str(store / "tables" / "cellpose_table"), mode="r+")
        del root["var/marker"]
        write_strings(root, "var/marker", ["A", "B2"] * 2, "categorical")
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert m["channels"]["table_names"] == ["A", "B2"]
        assert m["before"]["removed"] == ["AF"]

    def test_count_mismatch_records_error_not_crash(self, tmp_path):
        store, tif = three_channel_before(tmp_path)
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"), ("C", None))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert "4" in m["before"]["error"] and "3" in m["before"]["error"]
        assert "backsub_cells" not in m
        assert "before" not in m["channels"]["per_channel"]["A"]


class TestBacksubCells:
    def test_medians_and_histogram_shape(self, tmp_path):
        store, tif = three_channel_before(tmp_path)
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(
            store,
            table="cellpose_table",
            min_cell_area=1.0,
            before_image=tif,
            original_rows=rows,
            backsub_window=20,
        )
        b = m["backsub_cells"]
        assert (b["n_cells"], b["n_windows"], b["window"], b["bins"]) == (4, 4, 20, 32)
        assert sorted(b["per_channel"]) == ["A", "B"]
        ch = b["per_channel"]["B"]
        assert (ch["median_before"], ch["median_after"], ch["fraction_zero_after"]) == (30.0, 12.0, 0.0)
        assert ch["log1p_upper"] == pytest.approx(np.log1p(30))
        assert len(ch["hist2d"]) == 32 and all(len(r) == 32 for r in ch["hist2d"])
        json.dumps(m)

    def test_only_channels_with_a_background(self, tmp_path):
        store, tif = three_channel_before(tmp_path)
        rows = sheet_rows(("A", None), ("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert sorted(m["backsub_cells"]["per_channel"]) == ["B"]

    def test_backsub_cells_fraction_zero(self, tmp_path):
        before = np.full((2, 40, 40), 50, dtype=np.uint16)
        after = np.full((1, 40, 40), 8, dtype=np.uint16)
        after[0, :20, :] = 0  # the top two cells subtracted to nothing
        store = make_cell_store(tmp_path, after, ["B"])
        tif = write_before(tmp_path / "before.ome.tif", before)
        rows = sheet_rows(("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        ch = m["backsub_cells"]["per_channel"]["B"]
        assert ch["fraction_zero_after"] == 0.5
        hist = np.array(ch["hist2d"])
        assert hist.sum() == m["backsub_cells"]["n_cells"] == 4
        # Rows are after bins: the two zero cells sit in row 0, the before bin at the top edge.
        assert hist[0, -1] == 2 and hist[:, -1].sum() == 4

    def test_cell_cap(self, tmp_path):
        store, tif = three_channel_before(tmp_path)
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(
            store,
            table="cellpose_table",
            min_cell_area=1.0,
            before_image=tif,
            original_rows=rows,
            backsub_cells=2,
        )
        assert m["backsub_cells"]["n_cells"] == 2

    def test_grid_mismatch_records_error(self, tmp_path, capsys):
        store, _ = three_channel_before(tmp_path)
        tif = write_before(tmp_path / "small.ome.tif", np.full((3, 30, 40), 9, dtype=np.uint16))
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert m["backsub_cells"] == {
            "error": "ValueError: the pre-subtraction image is [30, 40] (y, x) and the store image "
            "[40, 40], so the cell polygons do not fit both"
        }
        err = capsys.readouterr().err
        assert err.startswith("[qc_metrics] backsub_cells skipped: ") and err.count("\n") == 1

    def test_polygon_count_mismatch_records_error(self, tmp_path, capsys):
        import geopandas as gpd
        from shapely.geometry import box

        store, tif = three_channel_before(tmp_path)
        shapes = store / "shapes" / "cellpose_boundaries" / "shapes.parquet"
        gpd.GeoDataFrame(geometry=[box(*q) for q in SQUARES[:3]]).to_parquet(shapes)
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert m["backsub_cells"]["error"].startswith(
            "ValueError: shapes 'cellpose_boundaries' has 3 polygons"
        )
        # The rest of the metrics still stand.
        assert m["before"]["removed"] == ["AF"] and m["cells"]["n_cells"] == 4
        err = capsys.readouterr().err
        assert err.startswith("[qc_metrics] backsub_cells skipped: ") and err.count("\n") == 1

    def test_missing_boundaries_records_error(self, tmp_path):
        import shutil

        store, tif = three_channel_before(tmp_path)
        shutil.rmtree(store / "shapes" / "cellpose_boundaries")
        rows = sheet_rows(("A", "AF"), ("AF", None), ("B", "AF"))
        m = collect(store, table="cellpose_table", min_cell_area=1.0, before_image=tif, original_rows=rows)
        assert m["backsub_cells"]["error"].startswith("ValueError: table 'cellpose_table' annotates")


class TestRegion:
    def test_region_copied_without_polygons(self, store):
        region = {
            "core": 3,
            "origin_yx": [10, 20],
            "crop_hw": [8, 8],
            "clipped": False,
            "polygons": [[[0, 0], [1, 0], [1, 1]]],
            "other_cores_in_crop": [4],
        }
        m = collect(store, table="table", min_cell_area=10.0, region=region)
        assert m["region"] == {
            "core": 3,
            "origin_yx": [10, 20],
            "crop_hw": [8, 8],
            "clipped": False,
            "other_cores_in_crop": [4],
        }

    def test_absent_without_region(self, store):
        assert "region" not in collect(store, table="table", min_cell_area=10.0)


def test_cli_reads_original_sheet_and_region(tmp_path, monkeypatch, capsys):
    import sys

    import qc_metrics

    store, tif = three_channel_before(tmp_path)
    sheet = tmp_path / "markers.csv"
    sheet.write_text(
        "channel_number,cycle_number,marker_name,background,remove\n1,1,A,AF,\n2,1,AF,,TRUE\n3,1,B,AF,\n"
    )
    region = tmp_path / "core_region.json"
    region.write_text(json.dumps({"core": 1, "polygons": []}))
    out = tmp_path / "m.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "qc_metrics.py",
            "--sdata",
            str(store),
            "--table",
            "cellpose_table",
            "--out",
            str(out),
            "--before-image",
            str(tif),
            "--original-markers",
            str(sheet),
            "--region",
            str(region),
            "--backsub-cells",
            "3",
            "--backsub-window",
            "20",
            "--backsub-windows",
            "2",
        ],
    )
    assert qc_metrics.main() == 0
    m = json.loads(out.read_text())
    assert m["before"]["removed"] == ["AF"] and m["region"] == {"core": 1}
    assert (m["backsub_cells"]["n_windows"], m["backsub_cells"]["window"]) == (2, 20)
    assert "backsub    : 2 cells in 2 windows" in capsys.readouterr().out
