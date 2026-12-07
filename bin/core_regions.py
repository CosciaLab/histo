#!/usr/bin/env python3
"""Grow Coreograph's watershed core labels into disjoint regions, one per core.

Growth uses scipy, not skimage.segmentation.expand_labels, because this runs in the
Coreograph image too, whose scikit-image version is unknown.
"""

import numpy as np
from scipy import ndimage


def grow_labels(labels: np.ndarray, distance: float) -> np.ndarray:
    """Each background pixel within `distance` of a label takes the nearest label.

    Same as skimage's expand_labels: one label image in, one out, so regions never overlap.
    """
    dist, (iy, ix) = ndimage.distance_transform_edt(labels == 0, return_indices=True)
    grown = labels[iy, ix]
    grown[dist > distance] = 0
    return grown


def half_extents(labels: np.ndarray, grown: np.ndarray) -> np.ndarray:
    """Per label 1..N: largest distance from the label's centroid to its grown bounding box."""
    n = int(labels.max())
    if n == 0:
        return np.zeros(0)
    centroids = ndimage.center_of_mass(labels > 0, labels, range(1, n + 1))
    out = np.empty(n)
    for i, ((cy, cx), box) in enumerate(
        zip(centroids, ndimage.find_objects(grown, max_label=n), strict=True)
    ):
        ys, xs = box
        out[i] = max(cy - ys.start, ys.stop - cy, cx - xs.start, xs.stop - cx)
    return out


def crop_needed_px(labels: np.ndarray, distance: float) -> float:
    """Crop side that holds 95% of grown regions whole, centred on their core."""
    extents = half_extents(labels, grow_labels(labels, distance))
    return float(2 * np.percentile(extents, 95)) if extents.size else 0.0
