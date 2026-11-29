import json
import sys
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from compare_czi import compare


def write(path, arr, um=0.5):
    tifffile.imwrite(
        path, arr, photometric="rgb", metadata={"PhysicalSizeX": um, "PhysicalSizeY": um}, ome=True
    )


def test_fraction_and_crops(tmp_path):
    rng = np.random.default_rng(0)
    a = rng.integers(0, 200, (1500, 1300, 3), dtype=np.uint8)
    b = a.copy()
    b[1100:1150, 900:1000] += 7  # 5000 differing pixels, all in block (y 1024, x 512)
    write(tmp_path / "a.ome.tif", a)
    write(tmp_path / "b.ome.tif", b)
    info = compare(tmp_path / "a.ome.tif", tmp_path / "b.ome.tif", tmp_path / "out", crop=512)
    assert info["differing_pixel_fraction"] == 5000 / (1500 * 1300)
    assert info["A"]["shape"] == [1500, 1300, 3] and info["A"]["pixel_um"] == 0.5
    assert json.loads((tmp_path / "out/compare.json").read_text())["A"]["series"] == 1
    first = info["crops"][0]
    assert (first["y"], first["x"], first["differing_px"]) == (1024, 512, 5000)
    img = np.asarray(Image.open(tmp_path / "out" / first["file"]))
    assert img.shape == (1500 - 1024, 2 * 512, 3)
    assert len(info["crops"]) == 4


def test_identical_and_different_shapes(tmp_path):
    a = np.zeros((600, 700, 3), np.uint8)
    write(tmp_path / "a.ome.tif", a)
    write(tmp_path / "b.ome.tif", a[:500, :650])
    info = compare(tmp_path / "a.ome.tif", tmp_path / "b.ome.tif", tmp_path / "o")
    assert info["differing_pixel_fraction"] == 0
    assert info["compared_window_yx"] == [500, 650]
