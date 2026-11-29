import json
import sys
from pathlib import Path

import numpy as np
import tifffile

sys.path.insert(0, str(Path(__file__).parent))
from spike2_core_boxes import core_box, main, map_box


def test_core_box_clips_at_edges():
    assert core_box((100, 200), (40, 60), (500, 500)) == [170, 80, 60, 40]
    assert core_box((10, 10), (40, 60), (500, 500)) == [0, 0, 40, 30]
    assert core_box((490, 495), (40, 60), (500, 500)) == [465, 470, 35, 30]


def test_map_box_with_rotation_and_margin():
    # mIF 1 um/px, H&E 0.5 um/px; H&E um = mIF um rotated 90 deg (x, y) -> (-y, x), shifted +1000.
    m = [[0, -1, 1000], [1, 0, 0], [0, 0, 1]]
    # box x 100..200, y 50..90 -> um corners map to x 1000-90..1000-50, y 100..200
    x, y, w, h = map_box([100, 50, 100, 40], m, 1.0, 0.5, 10, (4000, 4000))
    assert (x, y, w, h) == (
        int((910 - 10) / 0.5),
        int((100 - 10) / 0.5),
        int((40 + 20) / 0.5),
        int((100 + 20) / 0.5),
    )
    # clipped to the H&E bounds
    # a window wholly outside the H&E comes back empty
    _, _, w, h = map_box([100, 50, 100, 40], m, 1.0, 0.5, 10, (150, 150))
    assert w == 0 or h == 0


def test_end_to_end(tmp_path):
    rng = np.random.default_rng(1)
    slide = rng.integers(1, 4000, (3, 600, 800), dtype=np.uint16)
    cores = tmp_path / "cores"
    cores.mkdir()
    centroids = [(150, 200), (400, 600)]  # (y, x)
    for i, (cy, cx) in enumerate(centroids, 1):
        box = core_box((cy, cx), (100, 120), (600, 800))
        x, y, w, h = box
        tifffile.imwrite(cores / f"S_core{i:03d}.ome.tif", slide[:, y : y + h, x : x + w], ome=True)
    np.savetxt(tmp_path / "S_centroids.txt", centroids, fmt="%10.5f")
    meta = {"PhysicalSizeX": 1.0, "PhysicalSizeY": 1.0}
    tifffile.imwrite(tmp_path / "slide.ome.tif", slide, metadata=meta | {"axes": "CYX"}, ome=True)
    # H&E at 0.5 um/px, same orientation, shifted 20 um in x.
    he = rng.integers(0, 255, (1200, 1700, 3), dtype=np.uint8)
    tifffile.imwrite(
        tmp_path / "he.ome.tif",
        he,
        photometric="rgb",
        metadata={"PhysicalSizeX": 0.5, "PhysicalSizeY": 0.5},
        ome=True,
    )
    (tmp_path / "placement.json").write_text(
        json.dumps({"reference_um_to_moving_um": [[1, 0, 20], [0, 1, 0], [0, 0, 1]]})
    )
    main(
        [
            "--placement", str(tmp_path / "placement.json"),
            "--centroids", str(tmp_path / "S_centroids.txt"),
            "--cores-dir", str(cores),
            "--slide", str(tmp_path / "slide.ome.tif"),
            "--he", str(tmp_path / "he.ome.tif"),
            "--dna-index", "1",
            "--margin-um", "50",
            "--out", str(tmp_path / "out"),
        ]
    )  # fmt: skip
    rep = json.loads((tmp_path / "out/core_boxes.json").read_text())
    assert [r["box_matches_core_pixels"] for r in rep] == [True, True]
    # core 1 box x 140..260, y 100..200 um -> +20 um in x -> H&E px (x 160..280)*2, margin 100 px
    assert rep[0]["he_window_px"] == [2 * 160 - 100, 2 * 100 - 100, 2 * 120 + 200, 2 * 100 + 200]
    assert (tmp_path / "out/contact_sheet.png").exists()
