"""sopa honours the core region: patches stay inside it, and segmentation never sees the neighbour.

sopa is not in the test environment; run explicitly with both pipeline versions:
  uv run --with sopa==2.2.9 pytest tests/unit/test_set_core_region_sopa.py -q
  uv run --with "sopa[cellpose]==2.3.0" pytest tests/unit/test_set_core_region_sopa.py -q
"""

import json

import numpy as np
import pytest
from shapely.geometry import Point, box

sopa = pytest.importorskip("sopa")

R = 50
CORE, NEIGHBOUR = 1000, 5000  # intensities, so the neighbour is recognisable in any input


def test_sopa_segments_only_inside_the_core_region(tmp_path):
    import spatialdata as sd
    from set_core_region import main
    from sopa.segmentation import StainingSegmentation
    from spatialdata.models import Image2DModel

    # Two touching discs: core 1 centred at x=50, its neighbour at x=150.
    yy, xx = np.mgrid[:100, :200]
    data = np.zeros((1, 100, 200), dtype=np.uint16)
    data[0][(yy - 50) ** 2 + (xx - 50) ** 2 <= R**2] = CORE
    data[0][(yy - 50) ** 2 + (xx - 150) ** 2 < R**2] = NEIGHBOUR
    store = tmp_path / "core1.zarr"
    sd.SpatialData(
        images={"core1": Image2DModel.parse(data, dims=("c", "y", "x"), c_coords=["DNA_1"])}
    ).write(store)

    # Core 1's grown region stops where the neighbour's begins, and overshoots the crop.
    region = Point(50, 50).buffer(R + 10).intersection(box(-64, -64, 100, 164))
    path = tmp_path / "slide_core1_region.json"
    path.write_text(
        json.dumps({"core": 1, "crop_hw": [100, 200], "polygons": [list(map(list, region.exterior.coords))]})
    )
    main(["--sdata", str(store), "--region", str(path)])

    sdata = sd.read_zarr(store)
    sopa.make_image_patches(sdata, patch_width=40, patch_overlap=10)
    patches = sdata["image_patches"].geometry
    allowed = region.intersection(box(0, 0, 200, 100))
    assert all(p.difference(allowed).area < 1e-6 for p in patches)

    inputs = []

    def record(image):
        inputs.append(image)
        return np.zeros(image.shape[1:], dtype=np.int32)

    seg = StainingSegmentation(sdata, record, ["DNA_1"], gaussian_sigma=0, clip_limit=0)
    masked = 0
    for patch in patches:
        seg._run_patch(patch)
        x0, y0, x1, y1 = (int(v) for v in patch.bounds)
        image = inputs[-1][0]
        inside = sopa.shapes.rasterize(patch, image.shape, (x0, y0)).astype(bool)
        assert np.array_equal(image[inside], data[0, y0:y1, x0:x1][inside])
        if not inside.all():
            masked += 1
            assert np.allclose(image[~inside], image[inside].mean())
        assert NEIGHBOUR not in image
    assert masked > 0  # the disc edge cuts some patches, so the mean fill was exercised
