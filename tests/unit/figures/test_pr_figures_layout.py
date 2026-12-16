import numpy as np
from PIL import Image
from pr_figures.layout import figure, save, show
from pr_figures.views import View


def _view(scale=4.0, side=1600):
    g = np.linspace(0, 255, side, dtype=np.uint8)
    rgb = np.stack(
        [np.tile(g, (side, 1)), np.tile(g[:, None], (1, side)), np.full((side, side), 90, np.uint8)], -1
    )
    return View(rgb=rgb, scale=scale, origin=(0, 0), label="x")


def _texts(fig):
    out = [t.get_text() for t in fig.texts]
    for ax in fig.axes:
        out += [t.get_text() for t in ax.texts]
    return " ".join(out)


def test_figure_has_where_goal_caption():
    fig, axes = figure("PROJECT_CHANNELS", "keep only tissue", "A caption string.")
    text = _texts(fig)
    assert "Channel projection" in text
    assert "Goal: keep only tissue" in text
    assert "A caption string." in text
    assert axes.shape == (1, 2)


def test_save_png_without_metadata(tmp_path):
    fig, axes = figure("PROJECT_CHANNELS", "keep only tissue", "cap")
    for ax in axes.ravel():
        show(ax, _view(), "dev")
    p = save(fig, tmp_path / "f.png")
    img = Image.open(p)
    assert "Software" not in img.info
    assert abs(img.width - 1600) <= 2
    assert img.mode in ("RGB", "RGBA")  # under 2 MB, no palette fallback
    assert p.stat().st_size < 2_000_000


def test_show_notes_scale():
    fig, axes = figure("PROJECT_CHANNELS", "g", "c", ncols=1)
    show(axes[0, 0], _view(4.0, 20), "dev")
    assert "1:4" in [t.get_text() for t in axes[0, 0].texts]
    show(axes[0, 0], _view(3.84, 20), "dev")
    assert "1:3.8" in [t.get_text() for t in axes[0, 0].texts]


def test_save_falls_back_to_a_palette_over_max_bytes(tmp_path):
    # Over max_bytes (default 2 MB), save() falls back to a 256-colour palette.
    fig, axes = figure("PROJECT_CHANNELS", "g", "c")
    for ax in axes.ravel():
        show(ax, _view(), "dev")
    rgb = save(fig, tmp_path / "rgb.png").stat().st_size
    fig, axes = figure("PROJECT_CHANNELS", "g", "c")
    for ax in axes.ravel():
        show(ax, _view(), "dev")
    p = save(fig, tmp_path / "f.png", max_bytes=rgb - 1)
    img = Image.open(p)
    assert img.mode == "P"
    assert "Software" not in img.info
    assert p.stat().st_size < rgb
