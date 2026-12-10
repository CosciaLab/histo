"""The tabbed page: which tabs render, how they link, and where their checks land."""

import re
from pathlib import Path

import pytest
from merge_report import build as build_slide
from qc_html import overview
from qc_html.overview import core_label
from qc_html.page import CoreContext
from qc_html.slide_files import pair_profiles
from qc_report import build
from test_merge_report import core, exemplar_cores
from test_qc_report import minimal_metrics


def tabs(html):
    return re.findall(r'id="tab-(\w+)"', html)


def panel(html, key):
    """The HTML of one tab's panel, up to the next panel or the footer."""
    start = html.index(f'id="panel-{key}"')
    nxt = html.find('id="panel-', start + 1)
    return html[start : nxt if nxt != -1 else html.index("<footer")]


def test_minimal_core_has_only_three_tabs():
    html = build(minimal_metrics())
    assert tabs(html) == ["overview", "segmentation", "features"]


def test_first_tab_checked_and_panels_match_tabs():
    html = build(minimal_metrics())
    assert re.findall(r'<input[^>]*id="tab-(\w+)"[^>]*\bchecked\b', html) == ["overview"]
    assert re.findall(r'id="panel-(\w+)"', html) == tabs(html)


def test_stub_images_render(tmp_path):
    html = build(minimal_metrics(), images={"stub": True, "crops": []}, asset_dir=tmp_path)
    assert "<html" in html


def test_core_links_back_to_slide():
    html = build(minimal_metrics(), slide_report="S_cellpose_slide_report.html")
    assert 'href="S_cellpose_slide_report.html"' in panel(html, "overview")
    # The link's markup, not just its file name, is absent on a whole-slide report.
    alone = panel(build(minimal_metrics()), "overview")
    assert "<a href" not in alone and "slide report" not in alone


def test_slide_links_each_core():
    html = build_slide("S", exemplar_cores())
    for c in exemplar_cores():
        assert f'href="{core_label(c)}_' in panel(html, "overview")


def test_slide_links_name_the_method():
    html = build_slide("S", [core("S_core001", table="cellpose_table")])
    assert 'href="S_core001_cellpose_qc_report.html"' in html


def test_tab_checks_reach_overview():
    tab = overview.core(CoreContext(metrics=minimal_metrics()), ['<div class="statusrow">probe</div>'])
    assert tab.key == "overview" and "probe" in tab.body
    # Segmentation's own checks are listed under the Overview tab, not its own.
    html = build(minimal_metrics())
    assert "No cells below" in panel(html, "overview")
    assert "No cells below" not in panel(html, "segmentation")


def test_comparison_link_only_when_given():
    html = build(minimal_metrics(), comparison="s_comparison.html")
    assert 'href="s_comparison.html"' in panel(html, "segmentation")
    assert "comparison.html" not in build(minimal_metrics())


def test_pair_profiles_odd_count_raises():
    a, b, c, d = (Path(f"{n}.tif") for n in "abcd")
    assert pair_profiles([a, b, c, d]) == [(a, b), (c, d)]
    with pytest.raises(ValueError):
        pair_profiles([a, b, c])


def explode(*_args, **_kw):
    raise RuntimeError("x broke")


def test_core_tab_that_raises_becomes_a_panel_and_a_critical_row(monkeypatch, capsys):
    from qc_html import segmentation

    monkeypatch.setattr(segmentation, "core", explode)
    html = build(minimal_metrics())
    assert tabs(html) == ["overview", "segmentation", "features"]
    assert "This tab could not be rendered: RuntimeError: x broke" in panel(html, "segmentation")
    ov = panel(html, "overview")
    assert "Segmentation tab rendered" in ov and "&#10007;" in ov
    err = capsys.readouterr().err
    assert err.startswith("[qc_html] Segmentation tab could not be rendered") and err.count("\n") == 1


def test_slide_tab_that_raises_becomes_a_panel_and_a_critical_row(monkeypatch):
    from qc_html import he

    monkeypatch.setattr(he, "slide", explode)
    html = build_slide("S", exemplar_cores())
    assert "This tab could not be rendered: RuntimeError: x broke" in panel(html, "he")
    assert "H&amp;E tab rendered" in panel(html, "overview")


def test_overview_that_raises_keeps_the_other_tabs_checks(monkeypatch):
    monkeypatch.setattr(overview, "core", explode)
    html = build(minimal_metrics())
    ov = panel(html, "overview")
    assert "This tab could not be rendered: RuntimeError: x broke" in ov
    assert "No cells below" in ov
