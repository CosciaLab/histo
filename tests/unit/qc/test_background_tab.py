"""The Background tab: per-cell before/after density per channel, and cores × channels on the slide."""

import re

import numpy as np
from merge_report import build as build_slide
from PIL import Image
from qc_html import background
from qc_html.charts import density_heatmap, matrix_heatmap
from qc_html.page import CoreContext, SlideContext
from test_merge_report import core
from test_qc_report import minimal_metrics

RECT = re.compile(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"')


def view_box(svg):
    w, h = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups()
    return float(w), float(h)


def hist(n=32, fill=5):
    """Counts on and below the diagonal, as subtraction lowers values, plus the top corner."""
    h = [[0] * n for _ in range(n)]
    for i in range(n):
        h[i][i] = fill
        h[0][i] = fill * 10  # after bin 0: pushed to zero
    h[n - 1][n - 1] = 1
    return h


def cells_block(names=("B",)):
    return {
        "n_cells": 400,
        "n_windows": 3,
        "window": 1024,
        "bins": 32,
        "per_channel": {
            n: {
                "median_before": 120.0,
                "median_after": 30.0,
                "fraction_zero_after": 0.25,
                "log1p_upper": 8.0,
                "hist2d": hist(),
            }
            for n in names
        },
    }


def ctx(metrics, images=None, asset_dir=None):
    return CoreContext(metrics=metrics, images=images, asset_dir=asset_dir)


def with_before(m, **before):
    return {
        **m,
        "before": {"image": "x.tif", "shape_cyx": [3, 8, 8], "n_channels": 3, "matched_by": "name", **before},
    }


def images_for(d, names=("B",)):
    for f in ("before", "after", "z0b", "z0a", "z1b", "z1a"):
        Image.fromarray(np.zeros((16, 16), np.uint8)).save(d / f"{f}.jpg")
    return {
        "backsub": {
            "channels": [
                {
                    "name": n,
                    "before": "before.jpg",
                    "after": "after.jpg",
                    "display_min": 10.0,
                    "display_max": 900.0,
                    "zooms": [
                        {"before": "z0b.jpg", "after": "z0a.jpg", "x0": 100, "y0": 200, "size": 400},
                        {"before": "z1b.jpg", "after": "z1a.jpg", "x0": 1500, "y0": 2500, "size": 400},
                    ],
                }
                for n in names
            ]
        }
    }


# --- charts ---------------------------------------------------------------------------------


def test_density_heatmap_marks_stay_in_plot():
    svg = density_heatmap(hist(), 8.0, "before", "after")
    w, h = view_box(svg)
    rects = [tuple(map(float, r)) for r in RECT.findall(svg)]
    assert rects
    for x, y, rw, rh in rects:
        assert x >= 0 and y >= 0
        assert x + rw <= w and y + rh <= h


def test_density_heatmap_one_mark_per_non_empty_bin():
    h = hist()
    svg = density_heatmap(h, 8.0, "before", "after")
    assert svg.count("data-tip=") == sum(1 for row in h for c in row if c)


def test_density_heatmap_tip_names_both_ranges_and_count():
    h = [[0] * 32 for _ in range(32)]
    h[0][0] = 7
    h[31][31] = 3
    svg = density_heatmap(h, float(np.log1p(1000)), "before", "after")
    first = float(np.expm1(np.log1p(1000) / 32))
    assert f"before 0 to {first:.1f}" in svg and "7 cells" in svg
    # The last bin also holds every value above the upper edge.
    assert "before ≥ " in svg and "after ≥ " in svg and "3 cells" in svg


def test_density_heatmap_draws_the_diagonal():
    assert "<line" in density_heatmap(hist(), 8.0, "before", "after")


def test_matrix_heatmap_outlines_missing_values_and_links_rows():
    svg = matrix_heatmap(
        ["c1", "c2"],
        ["A", "B", "C"],
        [[0.1, None, 0.9], [0.0, 0.5, 1.0]],
        lambda v: f"{v:.0%}",
        ["c1.html", "c2.html"],
    )
    assert svg.count("data-tip=") == 6
    assert 'href="c1.html"' in svg and 'href="c2.html"' in svg
    assert 'fill="none"' in svg  # the None cell
    assert "c1, B: not measured" in svg and "c2, C: 100%" in svg
    w, h = view_box(svg)
    for x, y, rw, rh in (tuple(map(float, r)) for r in RECT.findall(svg)):
        assert x + rw <= w and y + rh <= h


# --- core tab -------------------------------------------------------------------------------


def test_core_tab_absent_without_backsub():
    assert background.core(ctx(minimal_metrics())) is None


def test_core_tab_shows_error_and_removed():
    m = with_before(minimal_metrics(), error="the sheet has 4 rows and the image 3 channels")
    tab = background.core(ctx(m))
    assert "the sheet has 4 rows and the image 3 channels" in tab.body
    assert len(tab.checks) == 1 and "&#10007;" in tab.checks[0]
    assert "compared by channel name" in tab.checks[0]

    tab = background.core(ctx(with_before(minimal_metrics(), removed=["AF488", "AF555"])))
    assert "AF488, AF555" in tab.body
    assert "&#10003;" in tab.checks[0]


def test_core_tab_channel_block(tmp_path):
    m = {**with_before(minimal_metrics(), removed=[]), "backsub_cells": cells_block(["B"])}
    tab = background.core(ctx(m, images_for(tmp_path), tmp_path))
    assert "median 120 → 30; 25.0% of cells pushed to zero" in tab.body
    assert tab.body.count("@@img") == 6
    assert "<svg" in tab.body


def test_core_tab_images_without_metrics(tmp_path):
    tab = background.core(ctx(minimal_metrics(), images_for(tmp_path), tmp_path))
    assert tab.body.count("@@img") == 6 and tab.checks == []


def test_core_tab_cells_error_is_a_note():
    m = {**with_before(minimal_metrics()), "backsub_cells": {"error": "grids differ"}}
    assert "grids differ" in background.core(ctx(m)).body


# --- slide tab ------------------------------------------------------------------------------


def slide_cores():
    cs = [core(f"S_core00{i}", table="cellpose_table") for i in (1, 2, 3)]
    for c in cs[:2]:
        c["before"] = {"image": "x.tif", "n_channels": 5, "matched_by": "name", "removed": []}
        c["backsub_cells"] = cells_block(["AF488", "AF555"])
        for name in c["channels"]["per_channel"]:
            c["channels"]["per_channel"][name]["before"] = {"fraction_zero": 0.001}
    return cs


def test_slide_heatmap_links_cores():
    tab = background.slide(SlideContext("S", slide_cores()))
    assert 'href="S_core001_cellpose_qc_report.html#background"' in tab.body
    assert 'href="S_core002_cellpose_qc_report.html#background"' in tab.body
    # A core with no per-cell comparison has no row.
    assert "S_core003_cellpose_qc_report.html" not in tab.body
    assert "<details><summary>Zero pixels per channel and core</summary>" in tab.body
    assert "<details><summary>Show as table</summary>" in tab.body


def test_slide_page_has_background_tab():
    assert 'id="tab-background"' in build_slide("S", slide_cores())


# --- review fixes ---------------------------------------------------------------------------


def test_density_heatmap_legend_spans_the_counts_drawn():
    h = [[0] * 32 for _ in range(32)]
    h[0][0], h[5][5], h[9][9] = 1, 40, 1000
    svg = density_heatmap(h, 8.0, "before", "after")
    assert 'class="legend"' in svg
    assert ">1&ndash;1<" not in svg and ">1</span>" in svg and ">1,000</span>" in svg


def test_matrix_heatmap_fixed_scale_when_all_zero():
    svg = matrix_heatmap(["c1"], ["A", "B"], [[0.0, 0.0]], lambda v: f"{v:.0%}", upper=1.0)
    assert "0%&ndash;20%" in svg and "80%&ndash;100%" in svg
    assert svg.count('fill="var(--heat-0)"') == 2


def test_slide_scale_is_zero_to_one_hundred_percent():
    assert "80.0%&ndash;100.0%" in background.slide(SlideContext("S", slide_cores())).body


def test_slide_tab_when_every_core_failed_to_pair():
    cs = [core(f"S_core00{i}") for i in (1, 2)]
    for c in cs:
        c["before"] = {"image": "x.tif", "n_channels": 7, "matched_by": "name", "error": "sheet has 7 rows"}
    tab = background.slide(SlideContext("S", cs))
    assert tab is not None
    assert "&#10007;" in tab.checks[0] and "S_core001" in tab.checks[0]
    assert "&#10007;" in tab.body


def test_notes_do_not_name_a_shade():
    """Dark mode reverses the ramp, so 'dark' means fewer cells there."""
    m = {**with_before(minimal_metrics()), "backsub_cells": cells_block()}
    body = background.core(ctx(m)).body + background.slide(SlideContext("S", slide_cores())).body
    assert "dark" not in body.lower()


def test_core_tab_images_error_is_a_warning_row(tmp_path):
    m = {**with_before(minimal_metrics(), removed=[]), "backsub_cells": cells_block(["B"])}
    tab = background.core(ctx(m, {"backsub": {"error": "OSError: unreadable"}}, tmp_path))
    assert "OSError: unreadable" in tab.body and "&#9888;" in tab.body
    assert any("OSError: unreadable" in r for r in tab.checks)
    assert "<svg" in tab.body  # the per-cell plot still shows


def test_slide_names_cores_whose_cells_failed_when_none_measured():
    cs = slide_cores()
    for c in cs[:2]:
        c["backsub_cells"] = {"error": "ValueError: grids differ"}
    body = background.slide(SlideContext("S", cs)).body
    assert "Per-cell comparison not measured on S_core001 (ValueError: grids differ)" in body
