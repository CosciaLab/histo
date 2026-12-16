"""Downsampled RGB views of an image element or an OME-TIFF, reading only a coarse pyramid level."""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

BIN = str(Path(__file__).resolve().parents[2] / "bin")
DEFAULT_COLORS = [(1.0, 1.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 1.0)]


def _sibling(name: str) -> Any:
    """Import a script from bin/, adding bin/ to sys.path once."""
    if BIN not in sys.path:
        sys.path.insert(0, BIN)
    return importlib.import_module(name)


@dataclass
class View:
    rgb: np.ndarray  # (h, w, 3) uint8
    scale: float  # full-resolution pixels per view pixel
    origin: tuple[int, int]  # (x0, y0) of the view in full-resolution pixels
    label: str


def _resolve(channels: list[str | int], names: list[str]) -> list[int]:
    out = []
    for ch in channels:
        if isinstance(ch, str):
            if ch not in names:
                raise ValueError(f"channel {ch!r} not in image; channels are {', '.join(names)}")
            out.append(names.index(ch))
        elif 0 <= ch < len(names):
            out.append(int(ch))
        else:
            raise ValueError(f"channel index {ch} out of range; channels are {', '.join(names)}")
    return out


def _pick_level(shapes: list[tuple[int, int]], box: tuple[int, int, int, int], max_side: int) -> int:
    """Coarsest level whose crop of `box` still has a long side >= max_side, else the finest."""
    full_h, full_w = shapes[0]
    crops = [
        (max(1, round((box[3] - box[1]) * h / full_h)), max(1, round((box[2] - box[0]) * w / full_w)))
        for h, w in shapes
    ]
    return _sibling("project_channels").coarse_level(crops, max_side)


def _clip(box: tuple[int, int, int, int] | None, h: int, w: int) -> tuple[int, int, int, int]:
    if box is None:
        return 0, 0, w, h
    x0, y0, x1, y1 = (int(v) for v in box)
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"box {tuple(box)} is outside the {w}x{h} image")
    return x0, y0, x1, y1


def _render(
    read: Any,
    shapes: list[tuple[int, int]],
    idx: list[int],
    colors: Any,
    box: Any,
    max_side: int,
    label: str,
    bounds: Any = None,
) -> View:
    """Crop `box` from the chosen level via read(level, ch, y0, y1, x0, x1), shrink to max_side, composite."""
    from PIL import Image

    if bounds is not None and len(bounds) != len(idx):
        raise ValueError(f"bounds needs one (lo, hi) per channel: {len(idx)} channels, {len(bounds)} given")
    qc = _sibling("qc_images")
    full_h, full_w = shapes[0]
    x0, y0, x1, y1 = _clip(box, full_h, full_w)
    k = _pick_level(shapes, (x0, y0, x1, y1), max_side)
    lh, lw = shapes[k]
    fx, fy = full_w / lw, full_h / lh
    # Floor/ceil keeps the whole box; origin is reported where the level crop really starts.
    lx0, ly0 = int(x0 // fx), int(y0 // fy)
    lx1, ly1 = min(lw, int(np.ceil(x1 / fx))), min(lh, int(np.ceil(y1 / fy)))
    colors = colors or [DEFAULT_COLORS[i % len(DEFAULT_COLORS)] for i in range(len(idx))]
    planes = []
    for i, (ch, color) in enumerate(zip(idx, colors, strict=True)):
        crop = np.asarray(read(k, ch, ly0, ly1, lx0, lx1))
        lo, hi = bounds[i] if bounds is not None else qc.display_bounds(crop)
        plane = qc.stretch(crop, lo, hi)
        side = max(plane.shape)
        if side > max_side:
            new = (
                max(1, round(plane.shape[1] * max_side / side)),
                max(1, round(plane.shape[0] * max_side / side)),
            )
            plane = np.asarray(Image.fromarray(plane).resize(new, Image.Resampling.LANCZOS))
        planes.append((plane, tuple(color)))
    rgb = qc.composite(planes)
    scale = fx * (lx1 - lx0) / rgb.shape[1]
    origin = (round(lx0 * fx), round(ly0 * fy))
    return View(rgb=rgb, scale=float(scale), origin=origin, label=label)


def from_store(
    store: Path,
    element: str,
    channels: list[str | int],
    *,
    colors: list[tuple[float, float, float]] | None = None,
    box: tuple[int, int, int, int] | None = None,
    max_side: int = 1600,
    bounds: list[tuple[float, float]] | None = None,
) -> View:
    """A view of `element` in a SpatialData store; `box` is (x0, y0, x1, y1) in full-resolution pixels.

    `bounds` gives one display (lo, hi) per channel instead of each view's own p1-p99.5, so panels share contrast.
    """
    store = Path(store)
    names = _sibling("qc_metrics").image_channel_labels(store, element)
    idx = _resolve(channels, names)
    levels = _sibling("qc_images").store_levels(store, element)
    shapes = [tuple(lv.shape[-2:]) for lv in levels]

    def read(k, ch, y0, y1, x0, x1):
        return levels[k][ch, y0:y1, x0:x1]

    label = f"{element} · {'+'.join(names[i] for i in idx)}"
    return _render(read, shapes, idx, colors, box, max_side, label, bounds)


def from_tiff(
    path: Path,
    channels: list[int],
    *,
    colors: list[tuple[float, float, float]] | None = None,
    box: tuple[int, int, int, int] | None = None,
    max_side: int = 1600,
    bounds: list[tuple[float, float]] | None = None,
) -> View:
    """A view of a (pyramidal) OME-TIFF by channel index; `box` and `bounds` as in from_store."""
    import tifffile
    import zarr

    path = Path(path)
    with tifffile.TiffFile(path) as tf:
        levels = tf.series[0].levels
        axes = levels[0].axes
        if axes not in ("CYX", "YX"):
            raise ValueError(f"{path.name}: expected CYX or YX axes, found {axes}")
        n_ch = levels[0].shape[0] if axes == "CYX" else 1
        idx = _resolve(list(channels), [str(i) for i in range(n_ch)])
        shapes = [tuple(lv.shape[-2:]) for lv in levels]
        stores: dict[int, Any] = {}

        def read(k, ch, y0, y1, x0, x1):
            if k not in stores:  # lazy zarr view of the level: only the sliced chunks are decoded
                stores[k] = zarr.open(tf.series[0].aszarr(level=k), mode="r")
            arr = stores[k]
            return arr[ch, y0:y1, x0:x1] if axes == "CYX" else arr[y0:y1, x0:x1]

        label = f"{path.name} · {'+'.join(f'ch{i}' for i in idx)}"
        return _render(read, shapes, idx, colors, box, max_side, label, bounds)
