"""The image size budget: every image becomes a JPEG data URI, and the page stays under its limit."""

import base64
import io
import re

import numpy as np
from PIL import Image
from qc_html.images import ImageBudget


def decode(html):
    """Every embedded image, opened."""
    return [
        Image.open(io.BytesIO(base64.b64decode(b64)))
        for b64 in re.findall(r"data:image/jpeg;base64,([A-Za-z0-9+/=]+)", html)
    ]


def test_tokens_resolve_to_jpeg_data_uris(tmp_path):
    png = tmp_path / "a.png"
    Image.fromarray(np.full((20, 30, 4), 200, dtype=np.uint8)).save(png)
    b = ImageBudget()
    html = b.resolve(f'<img src="{b.add(png)}"><img src="{b.add(np.zeros((10, 10), dtype=np.uint8))}">')
    assert "@@img" not in html
    assert [im.format for im in decode(html)] == ["JPEG", "JPEG"]
    assert decode(html)[0].size == (30, 20)


def test_max_side_caps_the_longest_side():
    b = ImageBudget()
    html = b.resolve(b.add(np.zeros((200, 400, 3), dtype=np.uint8), max_side=100))
    assert decode(html)[0].size == (100, 50)


def test_budget_shrinks_under_limit():
    b = ImageBudget(limit_bytes=300_000)
    tokens = [
        b.add(np.random.default_rng(i).integers(0, 255, (1500, 1500, 3), dtype=np.uint8)) for i in range(4)
    ]
    html = b.resolve("@@budget-note@@" + "".join(tokens))
    assert len(html.encode()) <= 300_000 and b.shrunk is not None and "shrunk" in html


def test_no_note_when_under_limit():
    b = ImageBudget()
    html = b.resolve("@@budget-note@@" + b.add(np.zeros((50, 50), dtype=np.uint8)))
    assert b.shrunk is None
    assert "shrunk" not in html and "@@budget-note@@" not in html
