"""The H&E section of the per-store report and the per-core H&E table of the slide report.

The he/ directory mirrors what QC_REPORT stages: he_qc/, registration_qc/ (absent when
HE_REGISTER did not finish), he_warp.json and placement.json, as Tasks 5, 6, 9 and 10 write them.
"""

import io
import json
import re

from merge_report import build as build_slide
from PIL import Image
from qc_html import he as he_tab
from qc_html.he import he_cores_section, he_section, load_he
from qc_html.images import ImageBudget
from qc_html.page import CoreContext, SlideContext
from qc_html.slide_files import load_slide_files
from qc_report import build
from test_merge_report import core
from test_qc_report import minimal_metrics


def tiny_jpeg():
    """A real image: the report re-encodes it."""
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "JPEG")
    return buf.getvalue()


JPEG = tiny_jpeg()


def render(he, **kw):
    """The section with its images resolved, as the page would embed them."""
    budget = ImageBudget()
    return budget.resolve(he_section(he, budget, **kw))


def he_dir(tmp_path, stage="nonrigid", status="ok", error=None, ambiguous=False, unfinished=False):
    d = tmp_path / "he"
    (d / "he_qc").mkdir(parents=True)
    (d / "he_qc" / "he_qc.json").write_text(
        json.dumps(
            {
                "level_used": 2,
                "level_um": 1.0,
                "model_mpp": 1.5,
                "tissue_fraction": 0.31,
                "classes": [
                    {"index": 1, "name": "tissue", "area_percent_of_tissue": 91.5},
                    {"index": 2, "name": "fold", "area_percent_of_tissue": 6.25},
                    {"index": 6, "name": "out of focus", "area_percent_of_tissue": None},
                ],
            }
        )
    )
    (d / "he_qc" / "overlay.jpg").write_bytes(JPEG)
    if not unfinished:
        (d / "registration_qc").mkdir()
        (d / "registration_qc" / "summary.json").write_text(
            json.dumps(
                {
                    "stage_used": stage,
                    "status": status,
                    "error": error,
                    "auto_landmark_median_um": {"placement": 9.5, "rigid": 3.25, "nonrigid": 1.125},
                    "auto_landmark_n": {"placement": 40, "rigid": 120, "nonrigid": 131},
                    "auto_landmark_tried": {"placement": 150, "rigid": 150, "nonrigid": 150},
                    "folded_tissue_percent": 0.5,
                    "round_trip_p95_um": 0.75,
                }
            )
        )
        (d / "registration_qc" / "overview.jpg").write_bytes(JPEG)
        (d / "registration_qc" / "crops.jpg").write_bytes(JPEG)
    (d / "he_warp.json").write_text(
        json.dumps(
            {
                "stage_used": "placement" if unfinished else stage,
                "registration": "did_not_finish" if unfinished else status,
                "n": 2,
                "output_um": 0.25,
                "shape": [3, 100, 100],
            }
        )
    )
    (d / "placement.json").write_text(
        json.dumps(
            {
                "method": "search",
                "reference_um_to_moving_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                "gap": 0.04 if ambiguous else 0.42,
                "ambiguous": ambiguous,
                "angle_deg": 90.0,
                "mirror": False,
                "score": 0.6,
                "rival_score": 0.35,
            }
        )
    )
    return d


def test_he_section_ok(tmp_path):
    page = render(load_he(he_dir(tmp_path)))
    assert "nonrigid" in page
    assert "placement only" not in page
    assert "1.12 µm" in page  # auto-landmark median at the stage used
    assert "131 of 150 landmarks found" in page and "<td>40 of 150</td>" in page
    assert "fold" in page and "6.2%" in page  # GrandQC class table
    assert "Advisory only" in page  # GrandQC is unvalidated on Zeiss scans; it never gates
    assert page.count("data:image/jpeg;base64,") == 3  # overlay, overview, crops
    assert "he_landmark_error.py" in page
    # And in the full page, under the Ashlar section's peers.
    assert page in build(minimal_metrics(), he=load_he(he_dir(tmp_path / "again")))


def test_he_section_placement_only(tmp_path):
    he = load_he(
        he_dir(tmp_path, stage="placement", status="failed", error="ValueError: no overlap", ambiguous=True)
    )
    page = render(he)
    assert "placement only" in page
    assert "ValueError: no overlap" in page
    assert "ambiguous, check the registration overview" in page
    assert "the next distinct pose scored 4% below the best" in page
    # A warning row, not a pass: the warning glyph is drawn.
    assert "&#9888;" in page


def test_he_section_did_not_finish(tmp_path):
    page = render(load_he(he_dir(tmp_path, unfinished=True)))
    assert "did not finish (killed or crashed; see the HE_REGISTER task log)" in page
    assert "twice" not in page
    assert "nothing to measure" not in page
    assert "placement only" in page
    # No registration QC, so no overview or crops; the GrandQC overlay is still shown.
    assert page.count("data:image/jpeg;base64,") == 1


def test_he_section_ambiguous_without_overview(tmp_path):
    page = render(load_he(he_dir(tmp_path, unfinished=True, ambiguous=True)))
    assert "; ambiguous" in page and "check the overview" not in page


def test_he_section_absent():
    assert he_section(None, ImageBudget()) == ""
    assert "H&amp;E" not in build(minimal_metrics())


def test_no_he_no_tab():
    assert 'id="tab-he"' not in build(minimal_metrics())
    assert 'id="tab-he"' not in build_slide("s", [core("a"), core("b")])


def test_core_of_a_slide_leaves_grandqc_to_the_slide(tmp_path):
    he = load_he(he_dir(tmp_path))
    assert "GrandQC" not in render(he, grandqc=False)
    page = build(minimal_metrics(), he=he, slide_report="s_cellpose_slide_report.html")
    assert "H&amp;E registration" in page and "GrandQC" not in page


def test_merge_report_he_table(tmp_path):
    """One row per core, each with the stage its warp used; cores read from their metrics JSON."""
    stages = {"s_core001": "nonrigid", "s_core002": "rigid", "s_core003": "placement"}
    cores = []
    for name, stage in stages.items():
        he = load_he(he_dir(tmp_path / name, stage=stage, unfinished=stage == "placement"))
        cores.append(core(name, he={k: v for k, v in he.items() if k != "images"}))
    section = he_cores_section(cores)
    rows = re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td>", section)
    assert rows == [
        (name, stage if stage != "placement" else "placement only") for name, stage in stages.items()
    ]
    assert "1.12 µm (131 of 150)" in section
    assert "did not finish" in section
    assert section in build_slide("s", cores)
    assert he_cores_section([core("s_core001")]) == ""


def slide_he_dir(tmp_path):
    """The slide directory's H&E files, as MERGE_REPORT stages them."""
    d = tmp_path / "slide"
    (d / "he_qc").mkdir(parents=True)
    src = he_dir(tmp_path / "src") / "he_qc"
    (d / "he_qc" / "he_qc.json").write_text((src / "he_qc.json").read_text())
    (d / "he_qc" / "overlay.jpg").write_bytes(JPEG)
    (d / "placement.jpg").write_bytes(JPEG)
    return d


def test_slide_he_without_registration_shows_placement(tmp_path):
    he = {k: v for k, v in load_he(he_dir(tmp_path / "c", unfinished=True)).items() if k != "images"}
    del he["registration_qc"]
    cores = [core("s_core001", he=he), core("s_core002")]
    budget = ImageBudget()
    tab = he_tab.slide(
        SlideContext("s", cores, files=load_slide_files(slide_he_dir(tmp_path)), budget=budget)
    )
    body = budget.resolve(tab.body)
    assert "Whole-slide placement" in body and "gap 0.42" in body
    assert "GrandQC" in body and "6.2%" in body  # restored on the slide
    assert body.count("data:image/jpeg;base64,") == 2  # placement and GrandQC overlay
    assert "H&amp;E registration per core" in body
    assert "GrandQC table are in each core" not in body


def test_slide_he_from_files_alone(tmp_path):
    tab = he_tab.slide(SlideContext("s", [core("a")], files=load_slide_files(slide_he_dir(tmp_path))))
    assert "Whole-slide placement" in tab.body and "per core" not in tab.body
    assert he_tab.slide(SlideContext("s", [core("a")], files=load_slide_files(tmp_path / "src"))) is None


def test_whole_slide_core_shows_placement(tmp_path):
    d = he_dir(tmp_path)
    (d / "placement.jpg").write_bytes(JPEG)
    he = load_he(d)
    assert "placement" in he["images"]
    tab = he_tab.core(CoreContext(metrics=minimal_metrics(), he=he))
    assert "Whole-slide placement" in tab.body and "GrandQC" in tab.body
    tma = he_tab.core(CoreContext(metrics=minimal_metrics(), he=he, slide_report="s_slide_report.html"))
    assert "Whole-slide placement" not in tma.body and "GrandQC" not in tma.body


def test_empty_placement_stub_is_absent(tmp_path):
    d = he_dir(tmp_path)
    (d / "placement.jpg").touch()
    assert "placement" not in load_he(d)["images"]


def no_landmarks(d, stage="nonrigid"):
    """Rewrite the registration summary so the stage used found 0 of 2 landmarks."""
    p = d / "registration_qc" / "summary.json"
    reg = json.loads(p.read_text())
    reg["auto_landmark_n"][stage] = 0
    reg["auto_landmark_tried"][stage] = 2
    reg["auto_landmark_median_um"][stage] = None
    p.write_text(json.dumps(reg))
    return d


def test_zero_landmarks_warns(tmp_path):
    page = render(load_he(no_landmarks(he_dir(tmp_path))))
    assert "Automatic landmarks found at the stage used" in page
    assert "0 of 2: the registration could not be checked automatically; look at the crops" in page
    assert "&#9888;" in page
    assert "Automatic landmarks found" not in render(load_he(he_dir(tmp_path / "ok")))


def test_slide_names_cores_without_landmarks(tmp_path):
    he = load_he(no_landmarks(he_dir(tmp_path / "a")))
    ok = load_he(he_dir(tmp_path / "b"))
    cores = [core(n, he={k: v for k, v in h.items() if k != "images"}) for n, h in [("s_a", he), ("s_b", ok)]]
    section = he_cores_section(cores)
    assert "Every core found automatic landmarks" in section
    assert "none found on 1: s_a" in section
    assert "Every core found automatic landmarks" not in he_cores_section(cores[1:])


def test_core_he_rows_reach_overview_and_gap_shows_once(tmp_path):
    d = no_landmarks(he_dir(tmp_path))
    (d / "placement.jpg").write_bytes(JPEG)
    tab = he_tab.core(CoreContext(metrics=minimal_metrics(), he=load_he(d)))
    labels = [
        "H&amp;E registration finished",
        "H&amp;E registered to this image",
        "H&amp;E placement is unambiguous",
    ]
    for label in [*labels, "Automatic landmarks found at the stage used"]:
        assert any(label in r for r in tab.checks), label
    assert tab.body.count("gap 0.42") == 1
    html = build(minimal_metrics(), he=load_he(d))
    ov = html[html.index('id="panel-overview"') : html.index('id="panel-segmentation"')]
    assert "H&amp;E registration finished" in ov


def test_slide_he_rows_reach_overview_and_gap_shows_once(tmp_path):
    he = {k: v for k, v in load_he(no_landmarks(he_dir(tmp_path / "c"))).items() if k != "images"}
    cores = [core("s_core001", he=he), core("s_core002")]
    tab = he_tab.slide(SlideContext("s", cores, files=load_slide_files(slide_he_dir(tmp_path))))
    for label in [
        "Every core&#x27;s H&amp;E registration finished",
        "Every core&#x27;s H&amp;E registered, not only placed",
        "Every core found automatic landmarks",
        "The slide&#x27;s H&amp;E placement is unambiguous",
    ]:
        assert any(label in r for r in tab.checks), label
    assert tab.body.count("gap 0.42") == 1
