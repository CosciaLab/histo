"""Figure frame (strip, title, goal, caption) and metadata-free PNG output."""

import textwrap
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from .strip import draw_strip, station_of
from .views import View

STRIP_IN, HEAD_IN, LINE_IN = 0.9, 0.7, 0.2


def figure(
    process: str, goal: str, caption: str, *, nrows: int = 1, ncols: int = 2, panel_inches: float = 4.0
) -> tuple[Figure, np.ndarray]:
    section, station = station_of(process)
    lines = textwrap.wrap(caption, 110) or [""]
    foot_in = 0.2 + LINE_IN * len(lines)
    w, h = panel_inches * ncols, HEAD_IN + STRIP_IN + panel_inches * nrows + foot_in
    # Figure (not pyplot) needs no global backend state; savefig renders PNG with Agg.
    fig = Figure(figsize=(w, h))
    fig.text(0.01, 1 - 0.12 / h, f"{station} · {section}", fontsize=14, fontweight="bold", va="top")
    fig.text(0.01, 1 - 0.42 / h, f"Goal: {goal}", fontsize=10, va="top")
    fig.text(0.01, 0.1 / h, "\n".join(lines), fontsize=9, va="bottom", color="#333333")
    gs = fig.add_gridspec(
        nrows + 1,
        ncols,
        height_ratios=[STRIP_IN] + [panel_inches] * nrows,
        top=1 - HEAD_IN / h,
        bottom=foot_in / h,
        left=0.01,
        right=0.99,
        hspace=0.1,
        wspace=0.04,
    )
    draw_strip(fig.add_subplot(gs[0, :]), process)
    axes = np.array([[fig.add_subplot(gs[r + 1, c]) for c in range(ncols)] for r in range(nrows)])
    return fig, axes


def show(ax, view: View, title: str) -> None:
    ax.imshow(view.rgb, interpolation="nearest")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=10)
    note = f"{view.scale:.1f}".rstrip("0").rstrip(".")
    ax.text(
        0.98, 0.02, f"1:{note}", transform=ax.transAxes, ha="right", va="bottom", fontsize=7, color="white"
    )


def save(fig: Figure, path: Path, *, width_px: int = 1600) -> Path:
    path = Path(path)
    fig.savefig(path, dpi=width_px / fig.get_figwidth(), metadata={"Software": None})
    size = path.stat().st_size
    if size > 500_000:
        print(f"warning: {path.name} is {size / 1000:.0f} KB, over the 500 KB target")
    fig.clear()  # releases the artists; Figure objects are not held by pyplot
    return path
