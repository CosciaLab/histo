"""The H&E section of the per-store report and the per-core H&E table of the slide report.

The he/ directory mirrors what QC_REPORT stages: he_qc/, registration_qc/ (absent when
HE_REGISTER did not finish), he_warp.json and placement.json, as Tasks 5, 6, 9 and 10 write them.
"""

import json
import re

from merge_report import build as build_slide
from merge_report import he_cores_section
from qc_report import build, he_section, load_he
from test_merge_report import core
from test_qc_report import minimal_metrics

JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 16  # inline_png only base64-encodes the bytes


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
    page = he_section(load_he(he_dir(tmp_path)))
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
    page = he_section(he)
    assert "placement only" in page
    assert "ValueError: no overlap" in page
    assert "ambiguous, check the overview below" in page
    assert "the next distinct pose scored 4% below the best" in page
    # A warning row, not a pass: the warning glyph is drawn.
    assert "&#9888;" in page


def test_he_section_did_not_finish(tmp_path):
    page = he_section(load_he(he_dir(tmp_path, unfinished=True)))
    assert "did not finish (killed or crashed; see the HE_REGISTER task log)" in page
    assert "twice" not in page
    assert "nothing to measure" not in page
    assert "placement only" in page
    # No registration QC, so no overview or crops; the GrandQC overlay is still shown.
    assert page.count("data:image/jpeg;base64,") == 1


def test_he_section_ambiguous_without_overview(tmp_path):
    page = he_section(load_he(he_dir(tmp_path, unfinished=True, ambiguous=True)))
    assert "; ambiguous" in page and "check the overview" not in page


def test_he_section_absent():
    assert he_section(None) == ""
    assert "H&amp;E" not in build(minimal_metrics())


def test_no_he_leaves_the_pages_as_before():
    # Byte-identical to the pre-H&E reports (775daeb): the empty H&E placeholders add no blank lines.
    assert re.search(r"(\n*)<section>\n  <h2>Cell area", build(minimal_metrics())).group(1) == "\n" * 5
    assert re.search(r"(\n*)<footer>", build_slide("s", [core("a"), core("b")])).group(1) == "\n" * 9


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
