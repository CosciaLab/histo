"""Image embedding under a size budget: every image becomes a JPEG data URI."""

from __future__ import annotations

import base64
import io
import re
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

TOKEN = re.compile(r"@@img(\d+)@@")
NOTE = "@@budget-note@@"


class ImageBudget:
    """Collect images as tokens while sections render; `resolve` swaps in data URIs that fit."""

    def __init__(self, limit_bytes: int = 20_000_000, quality: int = 85):
        self.limit_bytes = limit_bytes
        self.quality = quality
        self.shrunk: float | None = None
        self._images: list[Image.Image] = []

    def add(self, src: Path | np.ndarray | Image.Image, max_side: int | None = None) -> str:
        """Register an image; returns the token that stands for its data URI."""
        if isinstance(src, Image.Image):
            im = src
        elif isinstance(src, np.ndarray):
            im = Image.fromarray(src)
        else:
            with Image.open(src) as f:
                im = f.copy()
        # JPEG holds no alpha; transparent pixels keep their colour.
        im = im if im.mode in ("RGB", "L") else im.convert("RGB")
        if max_side and max(im.size) > max_side:
            im = _scaled(im, max_side / max(im.size), floor=1)
        self._images.append(im)
        return f"@@img{len(self._images) - 1}@@"

    def resolve(self, html: str) -> str:
        """Replace tokens with JPEG data URIs, shrinking every image until the page fits."""
        used = Counter(int(i) for i in TOKEN.findall(html))
        base = len(TOKEN.sub("", html).replace(NOTE, "").encode())
        scale, quality = 1.0, self.quality
        uris = {i: _uri(self._images[i], quality) for i in used}
        for _ in range(8):
            if (
                base + len(self._note(scale)) + sum(len(uris[i]) * n for i, n in used.items())
                <= self.limit_bytes
            ):
                break
            scale, quality = scale * 0.75, 75
            uris = {i: _uri(_scaled(self._images[i], scale), quality) for i in used}
        self.shrunk = scale if scale < 1 else None
        html = html.replace(NOTE, self._note(scale))
        return TOKEN.sub(lambda m: uris[int(m.group(1))], html)

    def _note(self, scale: float) -> str:
        if scale >= 1:
            return ""
        return (
            f'<p class="note">Images were shrunk to {scale * 100:.0f}% to keep this report '
            f"under {self.limit_bytes / 1e6:g} MB.</p>"
        )


def _scaled(im: Image.Image, scale: float, floor: int = 128) -> Image.Image:
    """Scale by `scale`, never taking the longest side below `floor` px nor above its own."""
    long = max(im.size)
    target = min(long, max(floor, round(long * scale)))
    if target == long:
        return im
    w, h = im.size
    return im.resize((max(1, round(w * target / long)), max(1, round(h * target / long))), Image.LANCZOS)


def _uri(im: Image.Image, quality: int) -> str:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
