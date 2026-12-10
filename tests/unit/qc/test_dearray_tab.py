"""The Dearray tab: Coreograph's sweep and choice, the core regions, and each core's crop."""

import json

import numpy as np
from merge_report import build as build_slide
from PIL import Image
from qc_html import dearray
from qc_html.page import CoreContext, SlideContext
from qc_html.slide_files import load_slide_files
from qc_report import build
from test_merge_report import core
from test_qc_report import minimal_metrics

HEADER = (
    "k\tum_per_px\tn_cores\tcount_error\tdiam_mm\tdiam_error\tsize_cv\tcrop_ratio\tbuffer\t"
    "crop_needed_px\tcore_px_at_k\tscore\tselected\twarning\n"
)


def region(n, clipped=False, others=()):
    return {"core": n, "origin_yx": [10, 20], "crop_hw": [300, 310], "clipped": clipped,
            "other_cores_in_crop": list(others)}  # fmt: skip


def write_sweep(d):
    (d / "S_sweep.tsv").write_text(
        HEADER
        + "6\t20.8\t4\t0.0\t1.1\t0.05\t0.1\t1.2\t2.5\t300\t50\t0.25\ttrue\t\n"
        + "5\t10.4\t3\t0.25\t0.9\t0.2\t0.3\t1.4\t2.0\t280\t90\t1.25\tfalse\t\n"
    )
    (d / "S_selection.json").write_text(json.dumps({"downsample_factor": 6, "buffer": 2.5, "warning": None}))
    Image.fromarray(np.zeros((20, 60, 3), np.uint8)).save(d / "S_sweep_overlays.png")


def write_regions(d):
    summary = {"scale": 32, "crop_px": 300, "median_diameter_px": 250.0, "n_cores": 2}
    (d / "S_core_regions.json").write_text(json.dumps({**summary, "clipped": [], "with_other_cores": []}))
    Image.fromarray(np.zeros((40, 40, 3), np.uint8)).save(d / "S_core_regions.png")


def cores():
    return [core("S_core001", region=region(1)), core("S_core002", region=region(2))]


def test_no_files_no_tab():
    assert dearray.slide(SlideContext("S", cores())) is None
    assert load_slide_files(None) is None


def test_empty_stub_files_count_as_missing(tmp_path):
    (tmp_path / "S_sweep.tsv").touch()
    (tmp_path / "S_sweep_overlays.png").touch()
    files = load_slide_files(tmp_path)
    assert files.sweep is None and files.sweep_png is None and files.regions is None
    assert dearray.slide(SlideContext("S", cores(), files=files)) is None


def test_sweep_selected_row_marked(tmp_path):
    write_sweep(tmp_path)
    files = load_slide_files(tmp_path)
    assert [r["selected"] for r in files.sweep] == ["true", "false"]
    body = dearray.slide(SlideContext("S", cores(), files=files)).body
    assert "<td><strong>6</strong></td>" in body and "<td>5</td>" in body
    assert "<th>warning</th>" not in body and "<th>selected</th>" in body
    assert "chosen k=6, buffer 2.5" in body
    assert "tma_map" in body


def test_sweep_warning_is_a_warning_row(tmp_path):
    write_sweep(tmp_path)
    (tmp_path / "S_selection.json").write_text(
        json.dumps({"downsample_factor": 6, "buffer": 2.5, "warning": "best k=6 still finds 3 cores"})
    )
    body = dearray.slide(SlideContext("S", cores(), files=load_slide_files(tmp_path))).body
    assert "best k=6 still finds 3 cores" in body and "&#9888;" in body


def test_pinned_coreograph_regions_only(tmp_path):
    write_regions(tmp_path)
    files = load_slide_files(tmp_path)
    tab = dearray.slide(SlideContext("S", cores(), files=files))
    assert "sweep" not in tab.body.lower() and "core regions" in tab.body.lower()


def test_core_table_links_each_core_report(tmp_path):
    write_regions(tmp_path)
    body = dearray.slide(SlideContext("S", cores(), files=load_slide_files(tmp_path))).body
    assert 'href="S_core001_qc_report.html#dearray"' in body
    assert "300 × 310" in body


def test_other_cores_check_warns(tmp_path):
    write_regions(tmp_path)
    cs = [core("S_core001", region=region(1, others=[3])), core("S_core003", region=region(3, clipped=True))]
    tab = dearray.slide(SlideContext("S", cs, files=load_slide_files(tmp_path)))
    others = next(r for r in tab.checks if "another core" in r)
    assert "S_core001" in others and "S_core003" in others and "&#9888;" in others
    clipped = next(r for r in tab.checks if "clipped" in r)
    assert "S_core003" in clipped and "&#9888;" in clipped


def test_checks_pass_when_clean(tmp_path):
    write_regions(tmp_path)
    tab = dearray.slide(SlideContext("S", cores(), files=load_slide_files(tmp_path)))
    assert len(tab.checks) == 2 and all("&#10003;" in r for r in tab.checks)


def test_core_tab_only_with_region(tmp_path):
    assert dearray.core(CoreContext(metrics=minimal_metrics())) is None
    m = {**minimal_metrics(), "region": region(1, others=[2])}
    Image.fromarray(np.zeros((30, 30), np.uint8)).save(tmp_path / "overview.jpg")
    images = {"overview": {"file": "overview.jpg", "scale": 1, "region_area_px": 4500.0,
                           "region_shapes": "region_of_interest"}}  # fmt: skip
    tab = dearray.core(CoreContext(metrics=m, images=images, asset_dir=tmp_path))
    assert "300 × 310" in tab.body and "@@img" in tab.body and "core 2" in tab.body


def test_slide_page_has_dearray_tab(tmp_path):
    write_sweep(tmp_path)
    write_regions(tmp_path)
    html = build_slide("S", cores(), files=load_slide_files(tmp_path))
    assert 'id="tab-dearray"' in html
    assert 'id="tab-dearray"' in build({**minimal_metrics(), "region": region(1)})


def test_sweep_selection_reaches_overview(tmp_path):
    write_sweep(tmp_path)
    tab = dearray.slide(SlideContext("S", cores(), files=load_slide_files(tmp_path)))
    assert any("chosen k=6, buffer 2.5" in r for r in tab.checks)


def test_malformed_json_is_absent(tmp_path, capsys):
    write_regions(tmp_path)
    (tmp_path / "S_selection.json").write_text("{not json")
    files = load_slide_files(tmp_path)
    assert files.selection is None and files.regions is not None
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "S_selection.json" in err


def test_core_overview_error_is_a_warning_row(tmp_path):
    m = {**minimal_metrics(), "region": region(1)}
    images = {"overview": {"error": "ValueError: boom"}}
    tab = dearray.core(CoreContext(metrics=m, images=images, asset_dir=tmp_path))
    assert "ValueError: boom" in tab.body and "&#9888;" in tab.body and "@@img" not in tab.body
    assert any("ValueError: boom" in r for r in tab.checks)


def test_undecodable_json_is_absent(tmp_path, capsys):
    write_regions(tmp_path)
    (tmp_path / "S_selection.json").write_bytes(b'{"k": "\xff\xfe"}')
    files = load_slide_files(tmp_path)
    assert files.selection is None and files.regions is not None
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "S_selection.json" in err


def test_unreadable_json_is_absent(tmp_path, capsys):
    from qc_html.slide_files import _json

    assert _json(tmp_path) is None  # a directory: IsADirectoryError, an OSError
    assert capsys.readouterr().err.count("\n") == 1
