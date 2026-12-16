"""Tests for core IDs, element naming and table relinking in merge_spatialdata.py."""

import pytest
from merge_spatialdata import SEP, core_id_from_path, retarget_table

pd = pytest.importorskip("pandas", reason="retarget_table needs pandas")

from pathlib import Path  # noqa: E402


class TestCoreIdFromPath:
    def test_strips_zarr(self):
        assert core_id_from_path(Path("exemplar-002_core001.zarr")) == "exemplar-002_core001"

    def test_ignores_parent_directories(self):
        assert core_id_from_path(Path("/a/b/c/slide_core012.zarr")) == "slide_core012"

    def test_tolerates_missing_suffix(self):
        assert core_id_from_path(Path("slide_core001")) == "slide_core001"

    def test_keeps_internal_dots(self):
        assert core_id_from_path(Path("slide.v2_core001.zarr")) == "slide.v2_core001"


class FakeTable:
    """Enough of an AnnData for retarget_table: .uns and .obs."""

    def __init__(self, region, region_key="region", n=3):
        self.uns = {"spatialdata_attrs": {"region": region, "region_key": region_key}}
        self.obs = pd.DataFrame({region_key: [region if isinstance(region, str) else region[0]] * n})


class TestRetargetTable:
    def test_string_region_is_renamed(self):
        core = "slide_core001"
        rename = {"cellpose_boundaries": f"{core}{SEP}cellpose_boundaries"}
        t = retarget_table(FakeTable("cellpose_boundaries"), rename, core)

        assert t.uns["spatialdata_attrs"]["region"] == f"{core}{SEP}cellpose_boundaries"
        assert set(t.obs["region"]) == {f"{core}{SEP}cellpose_boundaries"}

    def test_region_stays_a_string_not_a_list(self):
        """SpatialData treats str and list differently; the shape must survive."""
        core = "c1"
        t = retarget_table(FakeTable("b"), {"b": f"{core}{SEP}b"}, core)
        assert isinstance(t.uns["spatialdata_attrs"]["region"], str)

    def test_list_region_stays_a_list(self):
        core = "c1"
        rename = {"b1": f"{core}{SEP}b1", "b2": f"{core}{SEP}b2"}
        t = retarget_table(FakeTable(["b1", "b2"]), rename, core)
        assert t.uns["spatialdata_attrs"]["region"] == [f"{core}{SEP}b1", f"{core}{SEP}b2"]

    def test_unknown_region_refused(self):
        """A table annotating an element the core lacks must raise."""
        with pytest.raises(ValueError, match="not found"):
            retarget_table(FakeTable("some_other_element"), {"b": "c1__b"}, "c1")

    def test_unannotated_table_copied_unchanged(self):
        t = FakeTable("b")
        t.uns = {}
        assert retarget_table(t, {"b": "c1__b"}, "c1") is t
        assert t.uns == {}

    def test_table_with_no_region_unchanged(self):
        t = FakeTable("b")
        t.uns = {"spatialdata_attrs": {"region": None}}
        assert retarget_table(t, {}, "c1").uns == {"spatialdata_attrs": {"region": None}}


class TestMergeTwoTablesInOneCore:
    def test_both_tables_survive_retargeted(self, tmp_path):
        sd = pytest.importorskip("spatialdata", reason="merge() needs spatialdata")
        import anndata as ad
        import geopandas as gpd
        import numpy as np
        from merge_spatialdata import merge
        from shapely.geometry import Point
        from spatialdata.models import Image2DModel, ShapesModel, TableModel

        core = "slide_c1"
        n = 3
        sdata = sd.SpatialData()
        sdata[core] = Image2DModel.parse(np.zeros((1, 8, 8), dtype="uint16"), dims=("c", "y", "x"))
        tables = {}
        for method in ("cellpose", "instanseg"):
            gdf = gpd.GeoDataFrame(geometry=[Point(i, i) for i in range(n)])
            gdf["radius"] = 1.0
            sdata[f"{method}_cells"] = ShapesModel.parse(gdf)
            adata = ad.AnnData(np.ones((n, 2), dtype="float32"))
            adata.obs["region"] = f"{method}_cells"
            adata.obs["cell_id"] = np.arange(n)
            tables[f"{method}_table"] = TableModel.parse(
                adata, region=f"{method}_cells", region_key="region", instance_key="cell_id"
            )
        for name, tbl in tables.items():
            sdata[name] = tbl
        core_dir = tmp_path / f"{core}.zarr"
        sdata.write(core_dir)

        out = tmp_path / "merged.zarr"
        merge(out, [core_dir])
        merged = sd.read_zarr(out)

        assert sorted(merged.tables) == [f"{core}{SEP}cellpose_table", f"{core}{SEP}instanseg_table"]
        for method in ("cellpose", "instanseg"):
            t = merged.tables[f"{core}{SEP}{method}_table"]
            want = f"{core}{SEP}{method}_cells"
            assert want in merged.shapes
            assert t.uns["spatialdata_attrs"]["region"] == want
            assert set(t.obs["region"]) == {want}


class TestMergeLearnedFeaturesTable:
    def test_nimbus_table_keeps_uns_and_is_retargeted(self, tmp_path):
        sd = pytest.importorskip("spatialdata", reason="merge() needs spatialdata")
        import anndata as ad
        import geopandas as gpd
        import numpy as np
        from merge_spatialdata import merge
        from shapely.geometry import Point
        from spatialdata.models import Image2DModel, ShapesModel, TableModel

        core, n = "slide_c1", 3
        prov = {
            "channels": ["CD45", "FOXP3"],
            "factors": {"CD45": 1.5, "FOXP3": 2.5},
            "halo": 96,
            "test_time_aug": True,
        }
        sdata = sd.SpatialData()
        sdata[core] = Image2DModel.parse(np.zeros((1, 8, 8), dtype="uint16"), dims=("c", "y", "x"))
        gdf = gpd.GeoDataFrame(geometry=[Point(i, i) for i in range(n)])
        gdf["radius"] = 1.0
        sdata["m_cells"] = ShapesModel.parse(gdf)
        for name in ("m_table", "m_nimbus"):
            adata = ad.AnnData(np.ones((n, 2), dtype="float32"))
            adata.obs["region"] = "m_cells"
            adata.obs["cell_id"] = np.arange(n)
            if name == "m_nimbus":
                adata.uns["nimbus"] = prov
            sdata[name] = TableModel.parse(
                adata, region="m_cells", region_key="region", instance_key="cell_id"
            )
        core_dir = tmp_path / f"{core}.zarr"
        sdata.write(core_dir)

        out = tmp_path / "merged.zarr"
        merge(out, [core_dir])
        t = sd.read_zarr(out).tables[f"{core}{SEP}m_nimbus"]

        want = f"{core}{SEP}m_cells"
        assert t.uns["spatialdata_attrs"]["region"] == want
        assert set(t.obs["region"]) == {want}
        assert list(t.uns["nimbus"]["channels"]) == prov["channels"]
        assert dict(t.uns["nimbus"]["factors"]) == prov["factors"]
        assert t.uns["nimbus"]["halo"] == 96


class TestElementNaming:
    """The rule that keeps core identity visible without doubling it."""

    @staticmethod
    def new_name(core, name):
        return name if name == core else f"{core}{SEP}{name}"

    def test_shapes_get_the_core_prefix(self):
        assert self.new_name("c1", "cellpose_boundaries") == "c1__cellpose_boundaries"

    def test_image_named_after_the_core_is_not_doubled(self):
        """sopa names the image after the sample, which for a core IS the core ID."""
        assert self.new_name("exemplar-002_core001", "exemplar-002_core001") == ("exemplar-002_core001")

    def test_names_stay_unique_across_cores(self):
        cores = ["s_core001", "s_core002", "s_core003"]
        names = ["cellpose_boundaries", "image_patches", "table"]
        out = [self.new_name(c, n) for c in cores for n in names]
        out += [self.new_name(c, c) for c in cores]
        assert len(set(out)) == len(out)


def test_tissue_table_renamed_per_core(tmp_path):
    sd = pytest.importorskip("spatialdata", reason="merge() needs spatialdata")
    import anndata as ad
    import numpy as np
    from merge_spatialdata import merge
    from spatialdata.models import Image2DModel, TableModel

    cores = []
    for core in ("slide_c1", "slide_c2"):
        sdata = sd.SpatialData()
        sdata[core] = Image2DModel.parse(np.zeros((1, 8, 8), dtype="uint16"), dims=("c", "y", "x"))
        adata = ad.AnnData(np.ones((1, 2), dtype="float32"), obs=pd.DataFrame(index=["tissue_0"]))
        sdata["virtues_tissue"] = TableModel.parse(adata)
        cores.append(tmp_path / f"{core}.zarr")
        sdata.write(cores[-1])

    out = tmp_path / "merged.zarr"
    merge(out, cores)
    merged = sd.read_zarr(out)
    assert sorted(merged.tables) == [f"slide_c1{SEP}virtues_tissue", f"slide_c2{SEP}virtues_tissue"]


def test_merge_keeps_he_scale(tmp_path):
    # ADD_HE puts the H&E on an N× finer grid; the merge must carry Scale(1/N), not reset it.
    sd = pytest.importorskip("spatialdata", reason="merge() needs spatialdata")
    import numpy as np
    from merge_spatialdata import merge
    from spatialdata.models import Image2DModel
    from spatialdata.transformations import Scale, get_transformation

    scale = Scale([0.5, 0.5], axes=("y", "x"))
    cores = []
    for core in ("core001", "core002"):
        sdata = sd.SpatialData()
        sdata[core] = Image2DModel.parse(np.zeros((1, 8, 8), dtype="uint16"), dims=("c", "y", "x"))
        sdata["he"] = Image2DModel.parse(
            np.zeros((3, 16, 16), dtype="uint8"),
            dims=("c", "y", "x"),
            c_coords=["r", "g", "b"],
            scale_factors=[2],
            transformations={"global": scale},
        )
        cores.append(tmp_path / f"{core}.zarr")
        sdata.write(cores[-1])

    out = tmp_path / "merged.zarr"
    merge(out, cores)
    merged = sd.read_zarr(out)
    assert sorted(merged.images) == ["core001", f"core001{SEP}he", "core002", f"core002{SEP}he"]

    # Read back with a c axis, so compared as yx matrices.
    def yx(element):
        return get_transformation(element, "global").to_affine_matrix(("y", "x"), ("y", "x"))

    np.testing.assert_allclose(yx(merged.images[f"core001{SEP}he"]), np.diag([0.5, 0.5, 1]))
    np.testing.assert_allclose(yx(merged.images["core001"]), np.eye(3))


def _write_shapes_core(path, core, n=3):
    import anndata as ad
    import geopandas as gpd
    import numpy as np
    import spatialdata as sd
    from shapely.geometry import Point
    from spatialdata.models import Image2DModel, ShapesModel, TableModel

    sdata = sd.SpatialData()
    sdata[core] = Image2DModel.parse(np.zeros((1, 8, 8), dtype="uint16"), dims=("c", "y", "x"))
    gdf = gpd.GeoDataFrame(geometry=[Point(i, i) for i in range(n)])
    gdf["radius"] = 1.0
    sdata["cells"] = ShapesModel.parse(gdf)
    adata = ad.AnnData(np.ones((n, 2), dtype="float32"))
    adata.obs["region"] = "cells"
    adata.obs["cell_id"] = np.arange(n)
    sdata["table"] = TableModel.parse(adata, region="cells", region_key="region", instance_key="cell_id")
    sdata.write(path)


def test_merge_holds_one_element_and_one_core_in_memory(tmp_path, monkeypatch):
    # Peak RAM must not grow with the number of cores (#157).
    sd = pytest.importorskip("spatialdata", reason="merge() needs spatialdata")
    import weakref

    from merge_spatialdata import merge

    cores = [f"slide_c{i}" for i in range(3)]
    paths = []
    for core in cores:
        paths.append(tmp_path / f"{core}.zarr")
        _write_shapes_core(paths[-1], core)

    in_memory_at_write = []

    class SpyData(sd.SpatialData):
        def write_element(self, element_name, **kwargs):
            in_memory_at_write.append(sum(1 for _ in self.gen_elements()))
            return super().write_element(element_name, **kwargs)

    reads = []
    alive_at_read = []
    real_read = sd.read_zarr

    def spy_read(path, *args, **kwargs):
        alive_at_read.append(sum(r() is not None for r in reads))
        sdata = real_read(path, *args, **kwargs)
        reads.append(weakref.ref(sdata))
        return sdata

    monkeypatch.setattr(sd, "SpatialData", SpyData)
    monkeypatch.setattr(sd, "read_zarr", spy_read)

    out = tmp_path / "merged.zarr"
    merge(out, paths)

    # Image, shapes and table per core, each alone in memory when written.
    assert in_memory_at_write == [1] * 3 * len(cores)
    # No earlier core still alive when the next is read.
    assert alive_at_read == [0] * len(cores)

    monkeypatch.undo()
    merged = sd.read_zarr(out)
    assert sorted(merged.images) == cores
    assert sorted(merged.shapes) == [f"{c}{SEP}cells" for c in cores]
    assert sorted(merged.tables) == [f"{c}{SEP}table" for c in cores]
    for c in cores:
        assert merged.tables[f"{c}{SEP}table"].uns["spatialdata_attrs"]["region"] == f"{c}{SEP}cells"
