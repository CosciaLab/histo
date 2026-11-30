# Adapted from Levente's valis_pipeline (scripts/pointmap.py), commit 6df4c18.
# choose_map is adapted from scripts/to_spatialdata.py of the same commit.
"""Shared frame conventions for the H&E scripts: the N rule, fine pixels and point maps.

Positions are µm = full-resolution pixel index × pixel size, 0 at the centre of the top-left
pixel, in (x, y) order with x right and y down. A point map is a regular grid of nodes on a
source image (`node_um` apart, first node at `origin_um`) holding each node's position on a
target image, in µm; between nodes it is linear, outside the grid NaN.

numpy and scipy only, and no numpy-2-only API: it runs in the VALIS and the sopa images.
"""

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path

import numpy as np
from scipy.ndimage import map_coordinates

# Finest first: choose_map uses the first stage that has a map.
STAGES = ("micro", "nonrigid", "rigid", "placement")
AFFINE_STAGES = ("rigid", "placement")  # stored as JSON 3×3 matrices, others as PointMap .npz


def oversample(mif_um: float, he_um: float) -> int:
    """N: the smallest integer with mif_um / N <= he_um (fine pixels per mIF pixel, per axis)."""
    if mif_um <= 0 or he_um <= 0:
        raise ValueError(f"pixel sizes must be positive, got mIF {mif_um}, H&E {he_um}")
    n = 1
    # Relative tolerance: 0.54 / 3 is a hair above 0.18 in binary, yet N = 3.
    while mif_um / n > he_um * (1 + 1e-9):
        n += 1
    return n


def fine_to_mif_index(j: np.ndarray, n: int) -> np.ndarray:
    """mIF pixel index of the centre of fine pixel j, with N fine pixels per mIF pixel."""
    return (np.asarray(j, float) + 0.5) / n - 0.5


class PointMap:
    def __init__(self, xy, node_um, origin_um=(0.0, 0.0), source="", target=""):
        self.xy = np.asarray(xy, np.float32)  # (ny, nx, 2): x, y on the target, µm
        self.node_um = float(node_um)
        self.origin_um = np.asarray(origin_um, float)  # x, y of node [0, 0] on the source, µm
        self.source, self.target = str(source), str(target)

    @classmethod
    def load(cls, file):
        with np.load(file) as f:
            return cls(f["xy"], f["node_um"], f["origin_um"], f["source"], f["target"])

    def save(self, file):
        Path(file).parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            file,
            xy=self.xy,
            node_um=self.node_um,
            origin_um=self.origin_um,
            source=self.source,
            target=self.target,
        )

    def nodes(self, rows=None):
        """Source positions (µm) of the nodes in `rows` (a slice; None: all), (n, 2)."""
        ny, nx = self.xy.shape[:2]
        rows = slice(None) if rows is None else rows
        ys, xs = np.meshgrid(np.arange(ny)[rows], np.arange(nx), indexing="ij")
        return np.c_[
            self.origin_um[0] + xs.ravel() * self.node_um,
            self.origin_um[1] + ys.ravel() * self.node_um,
        ]

    def __call__(self, points_um):
        """Map (n, 2) source positions (µm) to the target (µm), float64. Outside the grid, or next to a node without a value: NaN.

        Points beyond the first or last node are NaN, so callers pad grids by one node.
        """
        points_um = np.asarray(points_um, float)
        where = [
            (points_um[:, 1] - self.origin_um[1]) / self.node_um,
            (points_um[:, 0] - self.origin_um[0]) / self.node_um,
        ]
        return np.stack(
            [
                map_coordinates(
                    self.xy[..., i], where, output=np.float64, order=1, mode="constant", cval=np.nan
                )
                for i in range(2)
            ],
            axis=1,
        )

    def fit_affine(self):
        """Least-squares affine through all nodes with a value: 3 x 3 matrix, target = M @ (x, y, 1)."""
        target = self.xy.reshape(-1, 2).astype(float)
        keep = np.isfinite(target).all(axis=1)
        solution = np.linalg.lstsq(np.c_[self.nodes()[keep], np.ones(keep.sum())], target[keep], rcond=None)[
            0
        ]
        return np.vstack([solution.T, [0, 0, 1]])

    def inverse(self, extent_um, node_um=None, iterations=40, rows_per_chunk=200):
        """The map target -> source on a grid over extent_um = (x0, y0, x1, y1) of the target.

        Each node is solved by fixed-point iteration from the inverse of the fitted affine; nodes
        where the iteration leaves the map stay NaN. Chunks of rows keep a whole slide in memory.
        """
        node_um = node_um or self.node_um
        affine = self.fit_affine()
        linear_inverse = np.linalg.inv(affine[:2, :2])
        x0, y0, x1, y1 = extent_um
        nx, ny = int(np.ceil((x1 - x0) / node_um)) + 1, int(np.ceil((y1 - y0) / node_um)) + 1
        out = PointMap(np.full((ny, nx, 2), np.nan, np.float32), node_um, (x0, y0), self.target, self.source)
        for top in range(0, ny, rows_per_chunk):
            rows = slice(top, min(top + rows_per_chunk, ny))
            target = out.nodes(rows)
            guess = (target - affine[:2, 2]) @ linear_inverse.T
            for _ in range(iterations):
                guess -= np.nan_to_num(self(guess) - target) @ linear_inverse.T
            guess[~np.isfinite(self(guess)).all(axis=1)] = np.nan
            out.xy[rows] = guess.reshape(-1, nx, 2)
        return out


def black_to_white(rgb: np.ndarray, rows: int = 1024) -> np.ndarray:
    """In place, in row chunks: pure-black (0, 0, 0) pixels of a YXS image become white.

    Bio-Formats fills unscanned slide areas with 0, which colour deconvolution reads as maximal
    stain; stained tissue is never pure black at 8 bits.
    """
    for y in range(0, rgb.shape[0], rows):
        part = rgb[y : y + rows]
        part[(part == 0).all(-1)] = 255
    return rgb


def affine_apply(matrix: np.ndarray, xy: np.ndarray) -> np.ndarray:
    """Apply a 3 x 3 affine (µm -> µm) to (n, 2) points."""
    matrix = np.asarray(matrix, float)
    return np.asarray(xy, float) @ matrix[:2, :2].T + matrix[:2, 2]


def choose_map(maps_dir: Path, a: str, b: str) -> tuple[str, Callable]:
    """The finest available map from a to b, as (stage, function of (n, 2) µm points)."""
    maps_dir = Path(maps_dir)
    for stage in STAGES:
        if stage in AFFINE_STAGES:
            file = maps_dir / stage / f"{a}_to_{b}.json"
            if file.exists():
                matrix = np.array(json.loads(file.read_text())["matrix_um"], float)
                return stage, partial(affine_apply, matrix)
        else:
            file = maps_dir / stage / f"{a}_to_{b}.npz"
            if file.exists():
                return stage, PointMap.load(file)
    raise FileNotFoundError(f"No {a}_to_{b} map for any stage {STAGES} in {maps_dir}")
