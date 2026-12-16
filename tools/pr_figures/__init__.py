"""Helpers that draw captioned, downsampled figures for image-related PRs."""

from .layout import figure, save, show
from .overlays import add_labels, add_shapes
from .strip import draw_strip, sections, station_of
from .views import View, from_store, from_tiff

__all__ = [
    "View",
    "add_labels",
    "add_shapes",
    "draw_strip",
    "figure",
    "from_store",
    "from_tiff",
    "save",
    "sections",
    "show",
    "station_of",
]
