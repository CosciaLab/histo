"""Figure frame (strip, title, goal, caption) and metadata-free PNG output."""

import textwrap
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from .strip import draw_strip, station_of
from .views import View

STRIP_IN, HEAD_IN, LINE_IN, TITLE_IN = 0.75, 0.55, 0.2, 0.3


def _relayout(fig: Figure, panel_h: float) -> None:
    """Size the figure so each panel row is panel_h tall (plus title room) and nothing else is empty."""
    st = fig._pr
    foot = 0.15 + LINE_IN * st["n_lines"]
    h = HEAD_IN + STRIP_IN + (panel_h + TITLE_IN) * st["nrows"] + foot
    fig.set_size_inches(st["w"], h)
    st["title"].set_y(1 - 0.12 / h)
    st["goal"].set_y(1 - 0.38 / h)
    st["cap"].set_y(0.08 / h)
    # A fresh gridspec: changing ratios on the old one does not move existing axes.
    gs = fig.add_gridspec(
        st["nrows"] + 1,
        st["ncols"],
        height_ratios=[STRIP_IN] + [panel_h + TITLE_IN] * st["nrows"],
        top=1 - HEAD_IN / h,
        bottom=foot / h,
        left=0.01,
        right=0.99,
        hspace=0.05,
        wspace=0.04,
    )
    st["strip"].set_subplotspec(gs[0, :])
    for (r, c), ax in np.ndenumerate(st["axes"]):
        ax.set_subplotspec(gs[r + 1, c])


def figure(
    process: str, goal: str, caption: str, *, nrows: int = 1, ncols: int = 2, panel_inches: float = 4.0
) -> tuple[Figure, np.ndarray]:
    section, station = station_of(process)
    lines = textwrap.wrap(caption, 110) or [""]
    # Figure (not pyplot) needs no global backend state; savefig renders PNG with Agg.
    fig = Figure(figsize=(panel_inches * ncols, 6))
    title = fig.text(0.01, 0.9, f"{station} · {section}", fontsize=14, fontweight="bold", va="top")
    goal_t = fig.text(0.01, 0.8, f"Goal: {goal}", fontsize=10, va="top")
    cap = fig.text(0.01, 0.05, "\n".join(lines), fontsize=9, va="bottom", color="#333333")
    strip = fig.add_subplot(111)
    draw_strip(strip, process)
    axes = np.array([[fig.add_subplot(111) for _ in range(ncols)] for _ in range(nrows)])
    fig._pr = {  # layout state, resized again by show() once the image aspect is known
        "w": panel_inches * ncols, "nrows": nrows, "ncols": ncols, "n_lines": len(lines), "strip": strip,
        "axes": axes, "title": title, "goal": goal_t, "cap": cap, "panel_in": panel_inches, "aspect": 0.0,
    }  # fmt: skip
    for ax in axes.ravel():
        ax.set_anchor("S")  # keep the image against the bottom so the title stays attached
    _relayout(fig, panel_inches)
    return fig, axes


def show(ax, view: View, title: str) -> None:
    ax.imshow(view.rgb, interpolation="nearest")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=10)
    st = ax.figure._pr
    h, w = view.rgb.shape[:2]
    if h / w > st["aspect"]:  # the tallest view sets the row height
        st["aspect"] = h / w
        _relayout(ax.figure, st["panel_in"] * min(1.5, h / w))
    note = f"{view.scale:.1f}".rstrip("0").rstrip(".")
    ax.text(
        0.98,
        0.02,
        f"1:{note}",
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=7,
        color="white",
        bbox={"facecolor": "black", "alpha": 0.6, "pad": 2, "edgecolor": "none"},  # legible on bright images
    )


def save(fig: Figure, path: Path, *, width_px: int = 1600, max_bytes: int = 2_000_000) -> Path:
    from PIL import Image

    path = Path(path)
    fig.savefig(path, dpi=width_px / fig.get_figwidth(), metadata={"Software": None})
    if path.stat().st_size > max_bytes:
        # PR artifacts are not stored in the repo, so 2 MB is fine; past it, 256 colours roughly halve the file.
        rgb = Image.open(path).convert("RGB")
        rgb.quantize(256, dither=Image.Dither.NONE).save(path, optimize=True)
    size = path.stat().st_size
    if size > max_bytes:
        print(f"warning: {path.name} is {size / 1000:.0f} KB, over the {max_bytes / 1000:.0f} KB target")
    fig.clear()  # releases the artists; Figure objects are not held by pyplot
    return path
