"""Tests for bin/segment_patches.py: the image element a spec names, sopa's CLI defaults, the patch loop."""

from pathlib import Path

import pytest
from segment_patches import (
    check_weights,
    image_key_for,
    method_arguments,
    require_image,
    segmentation_arguments,
    write_patches,
)


def test_image_key_full_and_projected():
    attrs = {"cell_segmentation_image": "img"}
    assert image_key_for(attrs, "full") == "img"
    assert image_key_for(attrs, "projected") == "img_projected"


def test_image_key_missing_attribute_names_it():
    with pytest.raises(ValueError, match="cell_segmentation_image"):
        image_key_for({}, "full")


def test_image_key_unknown_image():
    with pytest.raises(ValueError, match="sideways"):
        image_key_for({"cell_segmentation_image": "img"}, "sideways")


def test_missing_projection_says_how_to_recover():
    with pytest.raises(ValueError, match="projection removed by an earlier run; rerun without -resume"):
        require_image("img_projected", {"img": None}, "projected")
    require_image("img_projected", {"img": None, "img_projected": None}, "projected")


def test_missing_full_image_lists_the_images():
    with pytest.raises(ValueError, match=r"image 'img' is not in the store; images: \['other'\]"):
        require_image("img", {"other": None}, "full")


def test_cellpose_defaults_follow_sopa_cli_except_model_and_benchmarked():
    spec = {"method": "cellpose", "channels": ["a"], "method_kwargs": {"diameter": 30}}
    kw = method_arguments(spec)
    assert kw["flow_threshold"] == 0.6
    assert kw["cellprob_threshold"] == -1
    assert kw["model_type"] == "cyto3"
    assert kw["pretrained_model"] == "cpsam_v2"  # ours; sopa's is None
    assert kw["gpu"] is False
    assert kw["diameter"] == 30
    assert kw["channels"] == ["a"]


def test_spec_value_overrides_default():
    spec = {"method": "cellpose", "channels": ["a"], "method_kwargs": {"flow_threshold": 0.4}}
    assert method_arguments(spec)["flow_threshold"] == 0.4


def test_instanseg_defaults():
    kw = method_arguments({"method": "instanseg", "channels": None, "method_kwargs": {}})
    assert kw["model_type"] == "fluorescence_nuclei_and_cells"
    assert kw["target"] == "cells"
    assert kw["pixel_size"] is None
    assert "channels" not in kw


def test_unknown_method():
    with pytest.raises(ValueError, match="stardist"):
        method_arguments({"method": "stardist", "method_kwargs": {}})


def test_method_arguments_does_not_mutate_spec():
    spec = {"method": "cellpose", "channels": ["a"], "method_kwargs": {"diameter": 30}}
    method_arguments(spec)
    assert spec["method_kwargs"] == {"diameter": 30}


def test_extra_kwargs_are_parsed_and_merged_flat():
    spec = {
        "method": "cellpose",
        "channels": ["a"],
        "method_kwargs": {"diameter": 30},
        "method_kwargs_extra": "{'niter': 10, 'model_type': 'nuclei'}",
    }
    kw = method_arguments(spec)
    assert kw["niter"] == 10 and kw["model_type"] == "nuclei" and kw["diameter"] == 30


@pytest.mark.parametrize("extra", [None, ""])
def test_no_extra_kwargs(extra):
    spec = {"method": "instanseg", "method_kwargs": {"target": "cells"}, "method_kwargs_extra": extra}
    assert method_arguments(spec)["target"] == "cells"


@pytest.mark.parametrize(
    "method,key",
    [("cellpose", "diameter"), ("cellpose", "channels"), ("cellpose", "gpu"), ("instanseg", "device")],
)
def test_extra_kwarg_colliding_with_an_explicit_one_fails_naming_it(method, key):
    spec = {"method": method, "method_kwargs": {"diameter": 30}, "method_kwargs_extra": f"{{'{key}': 1}}"}
    with pytest.raises(ValueError, match=f"{method}_kwargs key '{key}' collides"):
        method_arguments(spec)


@pytest.mark.parametrize("text", ["[1, 2]", "niter=10", "{'a': open}"])
def test_extra_kwargs_must_be_a_dict_literal(text):
    spec = {"method": "instanseg", "method_kwargs": {}, "method_kwargs_extra": text}
    with pytest.raises(ValueError, match="instanseg_kwargs"):
        method_arguments(spec)


def test_segmentation_defaults_per_method():
    cp = segmentation_arguments({"method": "cellpose"})
    assert cp == {"min_area": 0, "clip_limit": 0, "clahe_kernel_size": None, "gaussian_sigma": 0}
    ins = segmentation_arguments({"method": "instanseg", "segmentation_kwargs": {}})
    assert ins == {"min_area": 0, "clip_limit": 0, "clahe_kernel_size": None, "gaussian_sigma": 0}


def test_segmentation_override():
    spec = {"method": "instanseg", "segmentation_kwargs": {"gaussian_sigma": 2, "min_area": 15}}
    kw = segmentation_arguments(spec)
    assert kw["gaussian_sigma"] == 2
    assert kw["min_area"] == 15
    assert kw["clip_limit"] == 0


def test_cellpose_defaults_to_cpsam_v2():
    assert method_arguments({"method": "cellpose"})["pretrained_model"] == "cpsam_v2"


def test_missing_weights_name_the_model(tmp_path):
    with pytest.raises(
        ValueError, match=r"pretrained_model 'cpsam_v2' has no weights in .*CELLPOSE_LOCAL_MODELS_PATH"
    ):
        check_weights("cpsam_v2", str(tmp_path))


def test_weights_present_or_path_pass(tmp_path):
    (tmp_path / "cpsam_v2").write_bytes(b"x")
    check_weights("cpsam_v2", str(tmp_path))
    check_weights(str(tmp_path / "cpsam_v2"), None)  # an existing path needs no models dir


def test_unset_models_dir_fails_for_a_name():
    with pytest.raises(ValueError, match="CELLPOSE_LOCAL_MODELS_PATH is not set"):
        check_weights("cpsam_v2", None)


class FakeSegmentation:
    def __init__(self, skip=()):
        self.calls, self.skip = [], set(skip)

    def write_patch_cells(self, tmp, i):
        self.calls.append(i)
        if i not in self.skip:
            (Path(tmp) / f"{i}.parquet").write_bytes(b"x")


def test_write_patches_writes_each_index_in_order(tmp_path):
    seg = FakeSegmentation()
    out = write_patches(seg, [4, 5, 6], tmp_path)
    assert seg.calls == [4, 5, 6]
    assert [p.name for p in out] == ["4.parquet", "5.parquet", "6.parquet"]
    assert all(p.parent == tmp_path for p in out)


def test_write_patches_names_a_missing_patch(tmp_path):
    with pytest.raises(ValueError, match="patch 5"):
        write_patches(FakeSegmentation(skip={5}), [4, 5, 6], tmp_path)
