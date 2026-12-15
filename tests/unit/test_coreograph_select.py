"""Tests for scoring and choosing the Coreograph downsample factor in coreograph_select.py."""

import csv
import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pytest
from coreograph_select import buffer_for, choose, main, score, warning

V9 = Path(__file__).parent / "fixtures" / "tma1_v9"


def m(k, n, ce, de, cv):
    core_px = 1500 / 0.65 / 2**k
    return {
        "k": k, "n_cores": n, "count_error": ce, "diam_error": de, "size_cv": cv,
        "um_per_px": 0.65 * 2**k, "diam_mm": None if de is None else 1.5, "crop_ratio": None,
        "core_px_at_k": core_px, "blob_radius_px": 0.5 * core_px if n else None,
        "crop_needed_px": 1.5 * core_px if n else None,
    }  # fmt: skip


def write_sweep(tmp_path, metrics):
    jsons, pngs = [], []
    for d in metrics:
        j = tmp_path / f"s_k{d['k']}_metrics.json"
        j.write_text(json.dumps(d))
        p = tmp_path / f"s_k{d['k']}_overlay.png"
        plt.imsave(p, np.zeros((8, 8)))
        jsons.append(str(j))
        pngs.append(str(p))
    return ["--metrics", *jsons, "--overlays", *pngs, "--prefix", "s"]


class TestChoose:
    def test_lowest_score_wins(self):
        assert choose([m(3, 6, 0.5, 0.4, 0.3), m(4, 4, 0, 0.05, 0.02), m(5, 4, 0, 0.3, 0.1)])["k"] == 4

    def test_zero_cores_never_wins(self):
        assert score(m(7, 0, 1, None, None)) == math.inf
        assert choose([m(6, 0, 1, None, None), m(7, 9, 1.25, 0.9, 0.8)])["k"] == 7

    def test_tie_goes_to_smaller_k(self):
        assert choose([m(5, 4, 0, 0.1, 0.1), m(4, 4, 0, 0.1, 0.1)])["k"] == 4

    def test_count_error_weighted_three_times(self):
        assert score(m(6, 79, 0.0128, 0.0767, 0.4479)) == pytest.approx(0.5631, abs=1e-3)

    def test_v9_picks_k6(self):
        """TMA1 v9: k=7 drops 10 of 78 cores yet won on the unweighted score."""
        metrics = [json.loads(p.read_text()) for p in sorted(V9.glob("TMA1_k*_metrics.json"))]
        assert len(metrics) == 5
        assert choose(metrics)["k"] == 6


class TestBuffer:
    def test_buffer_reproduces_crop(self):
        # Coreograph's crop is round(1.2 * blob_radius * buffer); it must not undershoot.
        b = buffer_for({"crop_needed_px": 50, "core_px_at_k": 100, "blob_radius_px": 30})
        assert round(30 * 1.2 * b) >= 50
        assert round(b, 2) == b

    def test_fractional_crop_rounds_up(self):
        # 50.4 px must crop 51, not round(1.2 * 42 * 1.0) = 50.
        b = buffer_for({"crop_needed_px": 50.4, "core_px_at_k": 100, "blob_radius_px": 42})
        assert round(1.2 * 42 * b) >= 51

    def test_buffer_capped_at_two_diameters(self):
        b = buffer_for({"crop_needed_px": 500, "core_px_at_k": 100, "blob_radius_px": 50})
        assert b == math.ceil(100 * 200 / 60) / 100


class TestWarning:
    @pytest.mark.parametrize("ce,de,warns", [(0.1, 0.25, False), (0.11, 0, True), (0, 0.26, True)])
    def test_thresholds(self, ce, de, warns):
        assert (warning(m(4, 4, ce, de, 0)) is not None) == warns


class TestMain:
    def test_outputs(self, tmp_path, monkeypatch):
        args = write_sweep(
            tmp_path, [m(3, 5, 0.25, 0.07, 0.34), m(4, 4, 0, 0.03, 0.02), m(5, 4, 0, 0.2, 0.1)]
        )
        monkeypatch.chdir(tmp_path)
        main(args)
        assert json.loads((tmp_path / "s_selection.json").read_text()) == {
            "downsample_factor": 4,
            "buffer": buffer_for(m(4, 4, 0, 0.03, 0.02)),
            "warning": None,
        }
        with (tmp_path / "s_sweep.tsv").open() as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        assert list(rows[0]) == [
            "k", "um_per_px", "n_cores", "count_error", "diam_mm", "diam_error", "size_cv",
            "crop_ratio", "buffer", "crop_needed_px", "core_px_at_k", "score", "selected",
            "warning",
        ]  # fmt: skip
        assert [r["k"] for r in rows] == ["4", "5", "3"]
        assert [r["selected"] for r in rows] == ["true", "false", "false"]
        assert (tmp_path / "s_sweep_overlays.png").stat().st_size > 0

    def test_selection_json_has_buffer(self, tmp_path, monkeypatch):
        args = write_sweep(tmp_path, [m(4, 4, 0, 0.03, 0.02)])
        monkeypatch.chdir(tmp_path)
        main(args)
        assert json.loads((tmp_path / "s_selection.json").read_text())["buffer"] > 0
        with (tmp_path / "s_sweep.tsv").open() as f:
            assert "buffer" in next(csv.reader(f, delimiter="\t"))

    def test_poor_winner_warns_but_selects(self, tmp_path, monkeypatch, capsys):
        args = write_sweep(tmp_path, [m(4, 6, 0.5, 0.4, 0.3), m(5, 7, 0.75, 0.5, 0.4)])
        monkeypatch.chdir(tmp_path)
        main(args)
        selection = json.loads((tmp_path / "s_selection.json").read_text())
        assert selection["downsample_factor"] == 4
        assert "6 cores" in selection["warning"]
        assert "6 cores" in capsys.readouterr().err

    def test_metrics_before_crop_keys_exit(self, tmp_path, monkeypatch):
        old = {
            k: v for k, v in m(4, 4, 0, 0.03, 0.02).items() if k not in ("blob_radius_px", "crop_needed_px")
        }
        args = write_sweep(tmp_path, [old])
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit, match="predate this pipeline version"):
            main(args)

    def test_all_zero_cores_exits(self, tmp_path, monkeypatch):
        args = write_sweep(tmp_path, [m(k, 0, 1, None, None) for k in (3, 4, 5)])
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit, match="no downsample factor detected any core"):
            main(args)

    def test_tsv_rounds_floats(self, tmp_path, monkeypatch):
        """Pixel sizes come from float32 OME metadata; 20.799999237 should read 20.8."""
        noisy = {**m(5, 4, 0, 0.0329391436, 0.1120454839), "um_per_px": 20.799999237060547}
        args = write_sweep(tmp_path, [noisy])
        monkeypatch.chdir(tmp_path)
        main(args)
        with (tmp_path / "s_sweep.tsv").open() as f:
            row = next(csv.DictReader(f, delimiter="\t"))
        assert row["um_per_px"] == "20.8"
        assert row["diam_error"] == "0.0329"
