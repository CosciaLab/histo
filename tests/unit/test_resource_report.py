"""Tests for tools/resource_report.py: proposed requests per process and tier from traces."""

import pytest
from resource_report import (
    main,
    parse_duration,
    parse_log,
    parse_memory,
    report,
    sample_of,
    tier_from_gb,
    tier_of,
)

HEADER = (
    "task_id\thash\tname\tstatus\texit\tattempt\tcpus\tmemory\ttime\tduration\trealtime\t%cpu\tpeak_rss\t"
    "peak_vmem\trchar\twchar"
)


def write_trace(tmp_path, rows, name="trace.txt"):
    """rows: (process, tag, status, %cpu, peak_rss, realtime), as Nextflow writes them."""
    lines = [HEADER]
    for i, (process, tag, status, cpu, rss, realtime) in enumerate(rows, start=1):
        lines.append(
            f"{i}\taa/{i:06d}\tHISTO_PIPELINE:HISTO:{process} ({tag})\t{status}\t0\t1\t2\t8 GB\t1h\t"
            f"{realtime}\t{realtime}\t{cpu}\t{rss}\t1 GB\t1 MB\t1 MB"
        )
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n")
    return path


def row(rows, process, tier):
    (match,) = [r for r in rows if r["process"] == process and r["tier"] == tier]
    return match


def test_parsers():
    assert parse_duration("1h 2m 3s") == 3723
    assert parse_duration("45.3s") == pytest.approx(45.3)
    assert parse_duration("500ms") == pytest.approx(0.5)
    assert parse_duration("-") is None
    assert parse_memory("3.5 GB") == 3.5
    assert parse_memory("512 MB") == 0.5
    assert parse_memory("-") is None
    assert parse_memory("1 PB") == 1024**2


def test_core_memory_is_peak_plus_quarter(tmp_path):
    trace = write_trace(tmp_path, [("BACKSUB", "S_core001", "COMPLETED", "100%", "3.5 GB", "2m")])
    assert row(report([trace], {"S": 10}), "BACKSUB", "core")["proposed_memory_gb"] == 5


def test_slide_memory_scales_to_tier_top(tmp_path):
    trace = write_trace(tmp_path, [("BACKSUB", "S", "COMPLETED", "100%", "4 GB", "2m")])
    # 0.4 GB per input GB x 50 GB (small's top) x 1.25
    assert row(report([trace], {"S": 10}), "BACKSUB", "small")["proposed_memory_gb"] == 25


def test_memory_floor_is_2_gb(tmp_path):
    trace = write_trace(tmp_path, [("RESOLVE", "S_core001", "COMPLETED", "100%", "100 MB", "2m")])
    assert row(report([trace], {"S": 10}), "RESOLVE", "core")["proposed_memory_gb"] == 2


def test_time_is_twice_runtime_rounded_to_half_hour_min_1h(tmp_path):
    trace = write_trace(
        tmp_path,
        [
            ("RESOLVE", "S_core001", "COMPLETED", "100%", "1 GB", "2m 24s"),
            ("AGGREGATE", "S_core001", "COMPLETED", "100%", "1 GB", "50m"),
        ],
    )
    rows = report([trace], {"S": 10})
    assert row(rows, "RESOLVE", "core")["proposed_time_h"] == 1.0
    assert row(rows, "AGGREGATE", "core")["proposed_time_h"] == 2.0


def test_slide_time_scales_to_tier_top(tmp_path):
    trace = write_trace(tmp_path, [("BACKSUB", "S", "COMPLETED", "100%", "1 GB", "23m")])
    # 23 min / 11 GB x 50 GB x 2 = 3.48 h, rounded up to 3.5
    assert row(report([trace], {"S": 11}), "BACKSUB", "small")["proposed_time_h"] == 3.5


def test_cpus_p95_plus_quarter_min_1(tmp_path):
    trace = write_trace(
        tmp_path,
        [
            ("RESOLVE", "S_core001", "COMPLETED", "130%", "1 GB", "2m"),
            ("AGGREGATE", "S_core001", "COMPLETED", "40%", "1 GB", "2m"),
        ],
    )
    rows = report([trace], {"S": 10})
    assert row(rows, "RESOLVE", "core")["proposed_cpus"] == 2
    assert row(rows, "AGGREGATE", "core")["proposed_cpus"] == 1


def test_failed_and_publish_are_left_out(tmp_path):
    trace = write_trace(
        tmp_path,
        [
            ("BACKSUB", "S_core001", "FAILED", "100%", "40 GB", "5h"),
            ("BACKSUB", "S_core001", "COMPLETED", "100%", "3.5 GB", "2m"),
            ("PUBLISH_SPATIALDATA", "S", "COMPLETED", "-", "-", "-"),
        ],
    )
    rows = report([trace], {"S": 10})
    assert row(rows, "BACKSUB", "core")["n"] == 1
    assert row(rows, "BACKSUB", "core")["max_peak_gb"] == 3.5
    assert not [r for r in rows if r["process"] == "PUBLISH_SPATIALDATA"]


def test_sample_of_prefers_longest():
    assert sample_of("K10a_Subset1_cycle2", ["K10a", "K10a_Subset1"]) == "K10a_Subset1"
    assert sample_of("other", ["K10a"]) is None


def test_sample_of_needs_a_boundary():
    # TMA1 must not claim TMA10's tasks.
    assert sample_of("TMA10_core001", ["TMA1"]) is None
    assert sample_of("TMA10_core001", ["TMA1", "TMA10"]) == "TMA10"
    assert sample_of("TMA1", ["TMA1"]) == "TMA1"
    # Method and sweep tags: QC on a method, COREOGRAPH_DETECT per factor.
    assert sample_of("TMA1:instanseg", ["TMA1"]) == "TMA1"
    assert sample_of("TMA1 k=3", ["TMA1"]) == "TMA1"


def test_slide_memory_uses_highest_peak_per_input_gb(tmp_path):
    trace = write_trace(
        tmp_path,
        [
            # 8 GB on 40 GB is 0.2 GB per GB; 3 GB on 10 GB is 0.3, the highest, though its peak is lower.
            ("BACKSUB", "BIG", "COMPLETED", "100%", "8 GB", "2m"),
            ("BACKSUB", "SMALL", "COMPLETED", "100%", "3 GB", "2m"),
        ],
    )
    r = row(report([trace], {"BIG": 40, "SMALL": 10}), "BACKSUB", "small")
    assert r["max_peak_gb"] == 8
    assert r["peak_gb_per_input_gb"] == pytest.approx(0.3)
    # 0.3 x 50 x 1.25 = 18.75
    assert r["proposed_memory_gb"] == 19


def test_tier_of_core_tag():
    assert tier_of("HISTO:BACKSUB (TMA1_core012)", "small") == "core"
    assert tier_of("HISTO:BACKSUB (TMA1)", "small") == "small"


def test_tier_from_gb_matches_size_tier_bounds():
    assert [tier_from_gb(g) for g in (0.999, 1, 49.9, 50, 199.9, 200)] == [
        "tiny",
        "small",
        "small",
        "medium",
        "medium",
        "huge",
    ]


def test_huge_has_no_proposal(tmp_path):
    trace = write_trace(tmp_path, [("BACKSUB", "S", "COMPLETED", "100%", "40 GB", "2h")])
    r = row(report([trace], {"S": 250}), "BACKSUB", "huge")
    assert r["max_peak_gb"] == 40
    assert r["proposed_cpus"] is None
    assert r["proposed_memory_gb"] is None
    assert r["proposed_time_h"] is None


def test_log_line_parsed():
    text = (
        "Dec-15 09:25:13.123 [main] INFO  nextflow.Nextflow - mDVP17_K10a: inputs 107.1 GB -> size tier medium\n"
        "Dec-15 09:25:13.124 [main] WARN  nextflow.Nextflow - other: input size unreadable -> size tier huge\n"
    )
    assert parse_log(text) == {"mDVP17_K10a": (107.1, "medium")}


def test_logged_tier_wins_over_rounded_gb(tmp_path):
    # 49.96 GB is logged as 50.0 GB but its tier is small; re-deriving it from 50.0 would give medium.
    trace = write_trace(tmp_path, [("BACKSUB", "S", "COMPLETED", "100%", "4 GB", "2m")])
    rows = report([trace], {"S": 50.0}, {"S": "small"})
    assert [r["tier"] for r in rows] == ["small"]


def test_log_cli(tmp_path):
    trace = write_trace(tmp_path, [("BACKSUB", "S", "COMPLETED", "100%", "4 GB", "2m")])
    log = tmp_path / ".nextflow.log"
    log.write_text(
        "Dec-15 09:25:13.123 [main] INFO  nextflow.Nextflow - S: inputs 50.0 GB -> size tier small\n"
    )
    out = tmp_path / "rows.tsv"
    main(["--trace", str(trace), "--log", str(log), "--out", str(out)])
    header, line = out.read_text().splitlines()
    got = dict(zip(header.split("\t"), line.split("\t"), strict=True))
    assert (got["process"], got["tier"]) == ("BACKSUB", "small")
    # 4 GB / 50 GB x 50 GB x 1.25
    assert got["proposed_memory_gb"] == "5"
