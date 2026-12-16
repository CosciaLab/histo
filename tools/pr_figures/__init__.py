"""Helpers that draw captioned, downsampled figures for image-related PRs."""

from .overlays import add_labels, add_shapes
from .strip import draw_strip, sections, station_of
from .views import View, from_store, from_tiff

__all__ = [
    "View",
    "add_labels",
    "add_shapes",
    "draw_strip",
    "from_store",
    "from_tiff",
    "sections",
    "station_of",
]
