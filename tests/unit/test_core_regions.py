"""Tests for growing Coreograph core labels into disjoint regions (core_regions.py)."""

import numpy as np
import pytest
from core_regions import crop_needed_px, grow_labels

R = 10
D = 2 * R


def discs(centres, r, shape):
    yy, xx = np.mgrid[: shape[0], : shape[1]]
    labels = np.zeros(shape, dtype=np.int32)
    for i, (cy, cx) in enumerate(centres, start=1):
        labels[(yy - cy) ** 2 + (xx - cx) ** 2 <= r**2] = i
    return labels


def grid(spacing_d, n=3):
    """n x n discs of radius R, centres spacing_d * D apart, with room to grow by D."""
    step = spacing_d * D
    margin = 2 * D
    centres = [(round(margin + i * step), round(margin + j * step)) for i in range(n) for j in range(n)]
    size = round(2 * margin + (n - 1) * step) + 1
    return discs(centres, R, (size, size)), centres


@pytest.mark.parametrize("spacing_d", [1.0, 1.18, 1.5])
def test_grow_keeps_disjoint_on_tight_grid(spacing_d):
    labels, centres = grid(spacing_d)
    grown = grow_labels(labels, R)
    assert set(np.unique(grown)) == set(np.unique(labels))
    assert np.array_equal(grown[labels > 0], labels[labels > 0])
    for i, (cy, cx) in enumerate(centres, start=1):
        assert grown[cy, cx] == i


def test_grow_stops_at_cap():
    labels = discs([(50, 50)], R, (100, 100))
    grown = grow_labels(labels, 5)
    assert (grown == 1).sum() == pytest.approx(np.pi * 15**2, rel=0.05)


def test_split_core_stays_two_regions():
    labels = discs([(50, 50)], R, (100, 100))
    labels[:, 50:][labels[:, 50:] == 1] = 2
    grown = grow_labels(labels, R)
    assert set(np.unique(grown)) == {0, 1, 2}
    # One label image out, so the two regions cannot intersect; both keep their half.
    assert np.array_equal(grown[labels > 0], labels[labels > 0])
    for i in (1, 2):
        assert (grown == i).sum() > (labels == i).sum()


def test_crop_needed_px_grid():
    labels, _ = grid(1.18)
    # +2: edge cores grow outward to the cap, and the far box edge (max+1) adds one pixel.
    assert 1.18 * D <= crop_needed_px(labels, 0.5 * D) <= 2 * D + 2


def test_crop_needed_px_empty():
    assert crop_needed_px(np.zeros((50, 50), dtype=np.int32), 10) == 0.0
