"""Draw shape outlines and label boundaries on a View, in place."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .views import View, _sibling


def _box(view: View) -> tuple[float, float, float, float]:
    """The view's extent in full-resolution pixels, from its real origin and scale (not the requested box)."""
    h, w = view.rgb.shape[:2]
    x0, y0 = view.origin
    return x0, y0, x0 + w * view.scale, y0 + h * view.scale


def add_shapes(
    view: View,
    store: Path,
    shapes: str,
    image: str,
    *,
    color: tuple[int, int, int] = (255, 214, 0),
    width: int = 2,
    as_stored: bool = False,
) -> int:
    """Outline the `shapes` element on the view; returns the number of polygons drawn.

    `as_stored=True` draws the raw coordinates as if they were image pixels, ignoring the element's
    transformation: it shows what code that skips the conversion sees (#167's dev panel).
    """
    import shapely
    import spatialdata as sd
    from PIL import Image
    from shapely.affinity import affine_transform

    sdata = sd.read_zarr(Path(store), selection=("images", "shapes"))
    # Shapes may be stored at a coarse scale (sopa's ROI); convert to the image's full-resolution pixels.
    element = sdata.shapes[shapes]
    if as_stored:
        geoms = np.asarray(element.geometry, dtype=object)
    else:
        geoms = _sibling("virtues_stats").to_image_pixels(element, sdata.images[image])
    x0, y0, x1, y1 = _box(view)
    hits = shapely.STRtree(np.asarray(geoms, dtype=object)).query(shapely.box(x0, y0, x1, y1))
    s = 1 / view.scale
    local = [affine_transform(geoms[i], [s, 0, 0, s, -x0 * s, -y0 * s]) for i in sorted(hits)]
    img = Image.fromarray(view.rgb)
    # Alpha 255 so the drawn pixels are exactly `color`.
    drawn = _sibling("qc_images").draw_outlines(img, local, 0, 0, (*color, 255), width)
    view.rgb[...] = np.asarray(img)
    return drawn


def add_labels(view: View, store: Path, labels: str, *, color: tuple[int, int, int] = (208, 59, 59)) -> int:
    """Draw the boundaries of the `labels` element; returns the number of labels with a visible boundary."""
    import zarr
    from PIL import Image
    from skimage.segmentation import find_boundaries

    base = Path(store) / "labels" / labels
    levels = []
    while (base / f"s{len(levels)}").is_dir():
        levels.append(zarr.open_array(str(base / f"s{len(levels)}"), mode="r"))
    if not levels:
        raise FileNotFoundError(f"{base} has no s0 level, so '{labels}' is not a labels element")
    full_w = levels[0].shape[-1]
    # Level whose downscale is closest to the view's.
    k = min(range(len(levels)), key=lambda i: abs(full_w / levels[i].shape[-1] - view.scale))
    lh, lw = levels[k].shape[-2:]
    d = full_w / lw
    x0, y0, x1, y1 = _box(view)
    crop = np.asarray(
        levels[k][round(y0 / d) : min(lh, round(y1 / d)), round(x0 / d) : min(lw, round(x1 / d))]
    )
    if crop.size == 0:
        return 0
    h, w = view.rgb.shape[:2]
    resized = np.asarray(Image.fromarray(crop).resize((w, h), Image.Resampling.NEAREST))
    edge = find_boundaries(resized, mode="inner")
    view.rgb[edge] = color
    return len(np.unique(resized[edge & (resized > 0)]))
