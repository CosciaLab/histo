"""The Preprocessing tab's BaSiC block: per cycle, the profiles as small images and their range."""

import numpy as np
import tifffile
from qc_html import preprocessing
from qc_html.page import CoreContext, SlideContext
from test_merge_report import core
from test_qc_report import minimal_metrics


def profiles(d, cycle, shape=(2, 64, 64)):
    """A smooth flatfield around 1 and a small darkfield, as BaSiCPy writes them."""
    yy, xx = np.mgrid[0 : shape[-2], 0 : shape[-1]]
    flat = (1.2 - ((yy - 32) ** 2 + (xx - 32) ** 2) / 4096).astype(np.float32)
    ffp = np.broadcast_to(flat, shape).copy()
    dfp = np.full(shape, 3.0, np.float32)
    paths = d / f"c{cycle}-dfp.ome.tif", d / f"c{cycle}-ffp.ome.tif"
    tifffile.imwrite(paths[0], dfp)
    tifffile.imwrite(paths[1], ffp)
    return paths


def test_no_profiles_no_block():
    assert preprocessing.core(CoreContext(metrics=minimal_metrics())) is None


def test_basic_block_renders_per_cycle(tmp_path):
    basic = [profiles(tmp_path, 1), profiles(tmp_path, 2)]
    ctx = SlideContext("S", [core("S_core001")], basic=basic)
    body = preprocessing.slide(ctx).body
    assert body.count("<table>") == 2
    assert body.count("@@img") == 2
    assert "Cycle 2" in body and "fitted to tissue, not illumination" in body
    # Two channels per cycle; ffp min and max, dfp max.
    assert "<td>0.700</td><td>1.200</td><td>3.00</td>" in body


def test_composite_stacks_dfp_over_ffp(tmp_path):
    dfp, ffp = profiles(tmp_path, 1)
    img = preprocessing.basic_composite(preprocessing.read_profile(dfp), preprocessing.read_profile(ffp))
    assert img.dtype == np.uint8 and img.shape[0] > 2 * 128 and img.shape[1] > 2 * 128


def test_two_dimensional_profile_is_one_channel(tmp_path):
    tifffile.imwrite(tmp_path / "d.tif", np.zeros((32, 32), np.float32))
    tifffile.imwrite(tmp_path / "f.tif", np.ones((32, 32), np.float32))
    ctx = CoreContext(metrics=minimal_metrics(), basic=[(tmp_path / "d.tif", tmp_path / "f.tif")])
    body = preprocessing.core(ctx).body
    assert body.count("<tr>") == 2  # header and one channel


def test_unreadable_profile_is_a_note(tmp_path):
    (tmp_path / "d.tif").write_bytes(b"not a tiff")
    (tmp_path / "f.tif").write_bytes(b"not a tiff")
    ctx = CoreContext(metrics=minimal_metrics(), basic=[(tmp_path / "d.tif", tmp_path / "f.tif")])
    assert "could not be read" in preprocessing.core(ctx).body


def test_flat_zero_darkfield_is_named_and_not_drawn(tmp_path):
    dfp, ffp = profiles(tmp_path, 1)
    tifffile.imwrite(dfp, np.zeros((2, 64, 64), np.float32))
    budget_ctx = CoreContext(metrics=minimal_metrics(), basic=[(dfp, ffp)])
    body = preprocessing.core(budget_ctx).body
    assert "darkfield not fitted (all zero)" in body
    assert "darkfield (top)" not in body
    # Only the flatfield row is drawn: one panel high.
    img = budget_ctx.budget._images[0]
    assert img.size[1] == preprocessing.PANEL
