#!/usr/bin/env python3
# Adapted from Levente's valis_pipeline (scripts/to_spatialdata.py), commit 6df4c18.
"""Warp the H&E crop onto the N× mIF grid and write it as a SpatialData store with one image, "he".

Every output (fine) pixel j sits at mIF index (j + 0.5)/N - 0.5 (he_frames.fine_to_mif_index), is
sent through the finest mIF -> H&E map (he_frames.choose_map; without a registration directory, the
placement in crop.json) and samples the H&E bilinearly from the pyramid level closest to but not
coarser than the output pixel. The H&E covers its pixels' area (index -0.5 .. size - 0.5); outside
it, or where a point map has no value: white.

Tiles of TILE_PX are pulled in forked worker processes into a Zarr array on disk; the pyramid is then
built lazily by dask, chunk by chunk, so level 0 (≈100 GB for a whole slide) is never in memory.

Frames (he_frames.py): "mif" µm = mIF core pixel index × mif_um; "he" µm = H&E crop pixel index ×
he_um.
"""

import argparse
import json
import multiprocessing
import os
import shutil
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from functools import partial
from pathlib import Path

import numpy as np
import tifffile
from he_frames import affine_apply, choose_map, fine_to_mif_index, oversample
from scipy.ndimage import map_coordinates

TILE_PX = 2048  # output tile and Zarr chunk side, rounded down to a multiple of N (tile_px)
PYRAMID_MAX_PX = 512  # halve the mIF-grid level until its long side fits this
WHITE = 255
CHANNELS = ["r", "g", "b"]

_state = {}  # set before the pool forks: workers inherit it instead of pickling the map


def pick_level(he_um: float, out_um: float, n_levels: int) -> int:
    """The coarsest pyramid level (pixel he_um × 2^k) not coarser than out_um."""
    k = 0
    while k + 1 < n_levels and he_um * 2 ** (k + 1) <= out_um * (1 + 1e-9):
        k += 1
    return k


def scale_factors(n: int, mif_hw) -> list[int]:
    """N (when > 1) down to the mIF grid, then halvings until the long side fits PYRAMID_MAX_PX."""
    factors = [n] if n > 1 else []
    side = max(mif_hw)
    while side > PYRAMID_MAX_PX:
        factors.append(2)
        side //= 2  # spatialdata's coarsen trims an odd edge
    return factors


def tile_px(n: int) -> int:
    # A multiple of N keeps the first pyramid step chunk-local; else it rechunks N× wider (≈1 GB float chunks).
    return TILE_PX - TILE_PX % n


def pull(idx0: np.ndarray, level, k: int, wh0) -> np.ndarray:
    """RGB (n, 3) uint8 at (n, 2) level-0 H&E indices (x, y), bilinear from pyramid level k.

    Level k pixel i is the 2^k block mean from level-0 pixel 2^k i (he_crop.halve), so its centre
    is at level-0 index 2^k i + (2^k - 1)/2. Only the window the points touch is read.
    """
    out = np.full((len(idx0), 3), WHITE, np.uint8)
    eps = 1e-6
    inside = ((idx0 >= -0.5 - eps) & (idx0 <= np.asarray(wh0) - 0.5 + eps)).all(axis=1)  # NaN: False
    if not inside.any():
        return out
    hk, wk = level.shape[:2]
    # The crop's edge pixels extend to its edge: clamp rather than blend with white.
    idx = np.clip((idx0[inside] + 0.5) / 2**k - 0.5, 0, [wk - 1, hk - 1])
    lo = np.floor(idx.min(axis=0)).astype(int)
    hi = np.minimum(np.floor(idx.max(axis=0)).astype(int) + 2, [wk, hk])  # + the bilinear neighbour
    window = np.asarray(level[lo[1] : hi[1], lo[0] : hi[0]])
    where = [idx[:, 1] - lo[1], idx[:, 0] - lo[0]]
    for c in range(3):
        v = map_coordinates(window[..., c], where, output=np.float32, order=1, mode="nearest")
        out[inside, c] = np.clip(np.rint(v), 0, 255)
    return out


def _opened():
    """The H&E level and the output array, opened once per process: file handles do not survive a fork."""
    s = _state
    if s.get("pid") != os.getpid():
        import zarr

        s["tif"] = tifffile.TiffFile(s["he_path"])  # kept open: the store reads through it
        s["level"] = zarr.open(s["tif"].aszarr(series=0, level=s["k"]), mode="r")
        s["out"], s["pid"] = zarr.open_array(s["tmp"], mode="r+"), os.getpid()
    return s["level"], s["out"]


def pull_tile(origin) -> None:
    """Warp the output tile at (y0, x0) and write it into the Zarr array."""
    s = _state
    y0, x0 = origin
    rows = np.arange(y0, min(y0 + s["tile"], s["shape"][1]))
    cols = np.arange(x0, min(x0 + s["tile"], s["shape"][2]))
    yy, xx = np.meshgrid(
        fine_to_mif_index(rows, s["n"]) * s["mif_um"],
        fine_to_mif_index(cols, s["n"]) * s["mif_um"],
        indexing="ij",
    )
    idx0 = s["mapping"](np.c_[xx.ravel(), yy.ravel()]) / s["he_um"]
    level, out = _opened()
    rgb = pull(idx0, level, s["k"], s["he_wh"])
    out[:, rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1] = rgb.T.reshape(3, len(rows), len(cols))


def physical_size_um(path) -> float | None:
    with tifffile.TiffFile(path) as tif:
        if not tif.ome_metadata:
            return None
        image = tifffile.xml2dict(tif.ome_metadata)["OME"]["Image"]
        image = image[0] if isinstance(image, list) else image
        size = image["Pixels"].get("PhysicalSizeX")
        return None if size is None else float(size)


def he_levels(path) -> list[tuple[int, int]]:
    """(width, height) of each pyramid level of the crop; refuses anything but YXS uint8."""
    with tifffile.TiffFile(path) as tif:
        levels = tif.series[0].levels
        if any(lv.axes != "YXS" or lv.dtype != np.uint8 for lv in levels):
            raise SystemExit(f"{Path(path).name}: expected YXS uint8 RGB (he_crop.py), got {levels[0].axes}")
        return [(lv.shape[1], lv.shape[0]) for lv in levels]


def mif_hw(path) -> tuple[int, int]:
    with tifffile.TiffFile(path) as tif:
        series = tif.series[0]
        return series.shape[series.axes.index("Y")], series.shape[series.axes.index("X")]


def check_same(name: str, values: dict) -> None:
    known = {k: v for k, v in values.items() if v is not None}
    first = next(iter(known.values()))
    if any(abs(v - first) > 1e-6 * first for v in known.values()):
        raise SystemExit(f"{name} pixel size disagrees between inputs: {known}")


def warp(hw, mif_um: float, he_path, he_um: float, mapping, tmp: Path, workers: int) -> tuple[int, ...]:
    """Pull every tile into a Zarr array at tmp, (3, N·H, N·W) uint8; returns its shape."""
    import zarr

    n = oversample(mif_um, he_um)
    shape = (3, n * hw[0], n * hw[1])
    sizes = he_levels(he_path)
    k = pick_level(he_um, mif_um / n, len(sizes))
    # he_crop.halve rounds sizes up: any other pyramid would break pull()'s index shift.
    if sizes[k] != tuple(-(-s // 2**k) for s in sizes[0]):
        raise SystemExit(f"{Path(he_path).name}: level {k} is {sizes[k]} px, not level 0 halved {k} times")
    tile = tile_px(n)
    _state.clear()
    _state.update(
        n=n, mif_um=mif_um, he_um=he_um, he_path=str(he_path), k=k, he_wh=sizes[0], mapping=mapping,
        shape=shape, tmp=str(tmp), tile=tile,
    )  # fmt: skip
    tiles = [(y, x) for y in range(0, shape[1], tile) for x in range(0, shape[2], tile)]

    def create():
        zarr.open_array(tmp, mode="w", shape=shape, chunks=(3, tile, tile), dtype="uint8", fill_value=WHITE)

    if workers > 1 and len(tiles) > 1:
        # Workers inherit _state (the map is never pickled); tiles are chunk-aligned, so no two
        # workers write one chunk. A dead worker breaks the executor at once (Pool would hang).
        ctx = multiprocessing.get_context("fork")
        with ProcessPoolExecutor(workers, mp_context=ctx) as pool:
            # With fork, the first submit forks every worker: do it before Zarr starts its I/O thread.
            pool.submit(os.getpid).result()
            create()
            try:
                for future in as_completed([pool.submit(pull_tile, t) for t in tiles]):
                    future.result()
            except BrokenProcessPool as e:
                raise SystemExit(f"a warp worker died (killed, likely out of memory): {e}") from e
    else:
        create()
        for origin in tiles:
            pull_tile(origin)
    print(f"[he_warp] {len(tiles)} tiles, N = {n}, H&E level {k}, {workers} workers", flush=True)
    return shape


def write_store(tmp: Path, n: int, hw, path: Path, workers: int) -> None:
    """The "he" element from the Zarr array at tmp, pyramid built and written chunk-wise by dask."""
    import dask
    import dask.array as da
    import spatialdata as sd
    from spatialdata.models import Image2DModel
    from spatialdata.transformations import Scale

    element = Image2DModel.parse(
        da.from_zarr(str(tmp)),
        dims=("c", "y", "x"),
        c_coords=CHANNELS,
        scale_factors=scale_factors(n, hw) or None,
        chunks=(3, tile_px(n), tile_px(n)),
        transformations={"global": Scale([1 / n, 1 / n], axes=("y", "x"))},
    )
    with dask.config.set(scheduler="threads", num_workers=workers):
        sd.SpatialData(images={"he": element}).write(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mif", required=True, help="mIF core OME-TIFF (only its shape is read)")
    ap.add_argument("--mif-um", type=float, required=True, help="mIF pixel size, µm")
    ap.add_argument("--he", required=True, help="he_crop.ome.tif from he_crop.py")
    ap.add_argument("--frame", required=True, help="he_frame.json from he_describe.py")
    ap.add_argument("--crop-json", required=True, help="crop.json from he_crop.py")
    ap.add_argument("--registration", help="registration/ from he_register.py; omit when it did not finish")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--zarr", required=True, help="output SpatialData store")
    ap.add_argument("--json", default="he_warp.json", help="output summary")
    args = ap.parse_args(argv)

    crop = json.loads(Path(args.crop_json).read_text())
    frame = json.loads(Path(args.frame).read_text())
    he_um = float(crop["he_um"])
    check_same(
        "H&E", {"crop.json": he_um, "he_frame.json": frame["um_per_px"], "he": physical_size_um(args.he)}
    )
    check_same("mIF", {"--mif-um": args.mif_um, "crop.json": crop.get("mif_um")})

    if args.registration:
        registration = Path(args.registration)
        status = json.loads((registration / "registration.json").read_text())["status"]
        stage, mapping = choose_map(registration / "maps", "mif", "he")
    else:
        status, stage = "did_not_finish", "placement"
        mapping = partial(affine_apply, np.array(crop["mif_core_to_he_crop_um"], float))
    print(f"[he_warp] registration {status}: warping with stage {stage}", flush=True)

    hw = mif_hw(args.mif)
    path = Path(args.zarr)
    tmp = path.parent / f".{path.name}.tiles.zarr"  # beside the output, never inside it
    n = oversample(args.mif_um, he_um)
    try:
        shape = warp(hw, args.mif_um, args.he, he_um, mapping, tmp, max(1, args.workers))
        write_store(tmp, n, hw, path, max(1, args.workers))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    report = {
        "stage_used": stage,
        "registration": status,
        "n": n,
        "output_um": args.mif_um / n,
        "shape": list(shape),
    }
    Path(args.json).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
