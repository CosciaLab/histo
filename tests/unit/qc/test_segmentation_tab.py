"""The Segmentation tab: overview with the segmented region, and the projection for Cellpose."""

import numpy as np
from PIL import Image
from qc_html import segmentation
from qc_html.page import CoreContext
from qc_report import build
from test_qc_report import minimal_metrics


def jpeg(path):
    Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(path)
    return path.name


def overview(tmp_path, area=16.0):
    return {"file": jpeg(tmp_path / "overview.jpg"), "scale": 4, "region_area_px": area,
            "region_shapes": None if area is None else "region_of_interest"}  # fmt: skip


def summary(dominant=()):
    return {
        "source_element": "s",
        "element": "s_projected",
        "selected_by": "segmentation column",
        "method": "max",
        "low_percentile": 1.0,
        "high_percentile": 99.5,
        "sigma": 1.0,
        "percentile_level": 2,
        "tissue_masked": True,
        "channels": {
            "nuclear": [{"marker": "DAPI", "lo": 120.0, "hi": 4100.5, "win_share": 1.0}],
            "cell": [
                {"marker": "CD45", "lo": 80.0, "hi": 2000.0, "win_share": 0.8},
                {"marker": "PanCK", "lo": 95.5, "hi": 3000.0, "win_share": 0.2},
            ],
        },
        "dropped_constant": ["Empty"],
        "dominant": list(dominant),
    }


def projection(tmp_path, dominant=()):
    return {
        "preview": jpeg(tmp_path / "projection_preview.jpg"),
        "summary": summary(dominant),
        "crops": [{"file": jpeg(tmp_path / "proj_dense_0_0.jpg"), "x0": 0, "y0": 0, "width": 8, "height": 8}],
    }


def tab(metrics, images, tmp_path):
    return segmentation.core(CoreContext(metrics=metrics, images=images, asset_dir=tmp_path))


def test_overview_area_note(tmp_path):
    t = tab(minimal_metrics(), {"overview": overview(tmp_path)}, tmp_path)
    assert "Region segmented: 16 px² (25% of the image)" in t.body  # 16 of 8 × 8 px
    assert t.body.count("@@img") == 1


def test_overview_without_region_has_no_area(tmp_path):
    t = tab(minimal_metrics(), {"overview": overview(tmp_path, area=None)}, tmp_path)
    assert "Region segmented" not in t.body and "@@img" in t.body


def test_tma_core_leaves_overview_to_dearray(tmp_path):
    m = {**minimal_metrics(), "region": {"core": 1, "crop_hw": [8, 8], "clipped": False}}
    t = tab(m, {"overview": overview(tmp_path)}, tmp_path)
    assert "Region segmented" not in t.body and "@@img" not in t.body


def test_projection_tables_and_images(tmp_path):
    t = tab(minimal_metrics(), {"projection": projection(tmp_path)}, tmp_path)
    assert "Projection for Cellpose" in t.body
    assert "<td>CD45</td><td>80.0</td><td>2,000.0</td><td>80%</td>" in t.body
    assert "<caption>nuclear</caption>" in t.body and "<caption>cell</caption>" in t.body
    assert "Empty" in t.body  # left out as constant
    assert t.body.count("@@img") == 2  # preview and one crop
    assert "Projection, whole image" in t.body  # not a second "Whole image" heading
    assert "brightest marker" not in t.body


def test_projection_dominant_warns(tmp_path):
    dom = [{"channel": "cell", "marker": "CD45", "win_share": 0.8}]
    t = tab(minimal_metrics(), {"projection": projection(tmp_path, dom)}, tmp_path)
    text = "CD45 is the brightest marker in 80% of &#x27;cell&#x27; pixels, so that channel is mostly CD45."
    assert text in t.body and "&#9888;" in t.body
    assert any(text in r for r in t.checks)  # reaches Overview's integrity list


def test_no_projection_no_block():
    t = segmentation.core(CoreContext(metrics=minimal_metrics()))
    assert "Projection" not in t.body


def test_page_with_projection_and_overview(tmp_path):
    images = {"overview": overview(tmp_path), "projection": projection(tmp_path)}
    html = build(minimal_metrics(), images=images, asset_dir=tmp_path)
    assert "Projection for Cellpose" in html and "Region segmented" in html
    assert "@@img" not in html


def test_overview_error_is_a_warning_row(tmp_path):
    t = tab(minimal_metrics(), {"overview": {"error": "ValueError: boom"}}, tmp_path)
    assert "Whole image" in t.body and "ValueError: boom" in t.body and "&#9888;" in t.body
    assert any("ValueError: boom" in r for r in t.checks)


def test_projection_error_is_a_warning_row(tmp_path):
    t = tab(minimal_metrics(), {"projection": {"error": "ValueError: no X"}}, tmp_path)
    assert "Projection for Cellpose" in t.body and "ValueError: no X" in t.body
    assert any("ValueError: no X" in r and "&#9888;" in r for r in t.checks)
