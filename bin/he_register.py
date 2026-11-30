#!/usr/bin/env python3
# Adapted from Levente's valis_pipeline (scripts/register.py), commit 6df4c18.
"""Register one H&E crop to its mIF core with VALIS: rigid (the placement), non-rigid, optional micro.

The rigid stage is not refined: VALIS is given the placement (valis_fixes.given_rigid) and the
rigid map is that placement as VALIS applies it, checked to within rigid_tol_um().

Writes registration/: maps/<stage>/{mif_to_he,he_to_mif}.json (3 × 3, rigid and placement) or .npz
(he_frames.PointMap, non-rigid and micro) and registration.json. The placement map is written first,
from crop.json. Any error after that is recorded (status failed, exit 0) and only complete stages
are kept, so the warp falls back to the finest one there.

Frames (he_frames.py): "mif" µm = mIF core pixel index × mif_um; "he" µm = H&E crop pixel index ×
he_um. VALIS points are full-resolution pixel indices of the two files it reads.
"""

import argparse
import json
import os
import resource
import shutil
import sys
import time
import traceback
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np
import tifffile
from he_frames import PointMap

NODE_UM = 5.0  # point-map grid
PROCESSED_PX = 2000  # VALIS max_processed_image_dim_px
NONRIGID_PX = 2048  # VALIS max_non_rigid_registration_dim_px (its default)
MIN_SIDE_PX = 32
PYRAMID_MAX_PX = 1024
ROWS_PER_CHUNK = 200
RIGID_FLOOR_UM = 1.0  # the rigid stage must reproduce the placement within this, or a processed pixel
MIF, HE = "mif", "he"


def node_grid(wh_px, um: float):
    """Origin (x, y) µm and (ny, nx) of a NODE_UM grid over a wh_px image's pixel edges, plus one node each side."""
    first = -0.5 * um - NODE_UM
    span = np.asarray(wh_px, float) * um + 2 * NODE_UM
    n = np.ceil(span / NODE_UM - 1e-9).astype(int) + 1
    return np.array([first, first]), (int(n[1]), int(n[0]))


def affine_fit(src, dst, tol_um: float = 0.01) -> np.ndarray:
    """3 × 3 least-squares affine taking (n, 2) src to dst; refuses points that are not affine."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    design = np.c_[src, np.ones(len(src))]
    solution = np.linalg.lstsq(design, dst, rcond=None)[0]
    residual = np.abs(design @ solution - dst).max()
    if residual > tol_um:
        raise RuntimeError(f"VALIS rigid points are not affine: residual {residual:.3g} µm")
    return np.vstack([solution.T, [0, 0, 1]])


def rigid_tol_um(mif_wh, mif_um: float, he_wh, he_um: float) -> float:
    """max(RIGID_FLOOR_UM, the coarser VALIS processed pixel in µm).

    given_rigid scales both axes by the width ratio while VALIS rounds each axis of the processed
    image, so the rigid map may drift from the placement by about half a processed pixel.
    """
    processed_um = [um * max(1.0, max(wh) / PROCESSED_PX) for wh, um in ((mif_wh, mif_um), (he_wh, he_um))]
    return max(RIGID_FLOOR_UM, *processed_um)


def check_rigid(rigid, placement, mif_wh, mif_um: float, tol_um: float) -> None:
    """The rigid stage is the given placement: refuse it if it moved more than tol_um at a core corner."""
    w, h = (np.asarray(mif_wh, float) - 0.5) * mif_um
    lo = -0.5 * mif_um
    corners = np.array([[lo, lo], [w, lo], [lo, h], [w, h]])
    shift = np.linalg.norm(corners @ (rigid - placement)[:2, :2].T + (rigid - placement)[:2, 2], axis=1)
    if shift.max() > tol_um:
        raise RuntimeError(
            f"VALIS's rigid map differs from the placement it was given by {shift.max():.3g} µm "
            f"(> {tol_um} µm): a frame convention broke, or VALIS replaced it"
        )


def write_stage(maps_dir, stage: str, write) -> None:
    """Run write(directory) into a scratch directory, then rename it to maps_dir/stage: a stage is whole or absent."""
    maps_dir = Path(maps_dir)
    partial = maps_dir / f".{stage}.partial"
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        write(partial)
        partial.rename(maps_dir / stage)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def write_matrices(directory: Path, mif_to_he: np.ndarray) -> None:
    for name, matrix in (("mif_to_he", mif_to_he), ("he_to_mif", np.linalg.inv(mif_to_he))):
        (directory / f"{name}.json").write_text(json.dumps({"matrix_um": matrix.tolist()}) + "\n")


def peak_mem_gb() -> float:
    # ru_maxrss is in bytes on macOS and KiB on Linux; VALIS works in threads and the JVM in-process.
    scale = 1 if sys.platform == "darwin" else 1024
    rss = max(resource.getrusage(r).ru_maxrss for r in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))
    return round(rss * scale / 1e9, 2)


def read_dna(path, index: int) -> np.ndarray:
    """Channel `index` of series 0, level 0, of a CYX (or YX) OME-TIFF; only that plane is read."""
    path = Path(path)
    with tifffile.TiffFile(path) as tif:
        level = tif.series[0].levels[0]
        if level.axes not in ("CYX", "YX"):
            raise ValueError(f"{path.name}: expected axes CYX or YX, got {level.axes}")
        channels = level.shape[0] if level.axes == "CYX" else 1
        if not 0 <= index < channels:
            raise ValueError(f"{path.name}: no channel {index}; it has {channels}")
        return level.pages[index].asarray()


def halve(a: np.ndarray, chunk_rows: int = 512) -> np.ndarray:
    """2 × 2 block mean of a 2-D image in row chunks; an odd last row or column repeats."""
    out = np.empty(((a.shape[0] + 1) // 2, (a.shape[1] + 1) // 2), a.dtype)
    for y in range(0, a.shape[0], chunk_rows):
        block = a[y : y + chunk_rows].astype(np.float32)
        block = np.pad(block, ((0, block.shape[0] % 2), (0, block.shape[1] % 2)), mode="edge")
        h, w = block.shape[0] // 2, block.shape[1] // 2
        out[y // 2 : y // 2 + h] = block.reshape(h, 2, w, 2).mean((1, 3)).round().astype(a.dtype)
    return out


def write_grey(path, plane: np.ndarray, um: float) -> None:
    """Single-channel pyramidal OME-TIFF, levels in SubIFDs, as he_crop.py writes the H&E."""
    levels = [plane]
    while max(levels[-1].shape) > PYRAMID_MAX_PX:
        levels.append(halve(levels[-1]))
    meta = {"axes": "YX", "PhysicalSizeX": um, "PhysicalSizeY": um}
    kw = {"tile": (512, 512), "compression": "zlib", "photometric": "minisblack"}
    with tifffile.TiffWriter(path, ome=True, bigtiff=True) as tif:
        tif.write(plane, subifds=len(levels) - 1, metadata=meta, **kw)
        for level in levels[1:]:
            tif.write(level, subfiletype=1, **kw)


def he_shape(path) -> tuple[tuple[int, int], np.ndarray]:
    """(width, height) of the H&E crop's level 0, and its smallest level (for the content check)."""
    with tifffile.TiffFile(path) as tif:
        levels = tif.series[0].levels
        if levels[0].axes != "YXS":
            raise ValueError(f"{Path(path).name}: expected an RGB crop, YXS, got {levels[0].axes}")
        height, width = levels[0].shape[:2]
        return (width, height), levels[-1].asarray()


def check_content(name: str, wh, pixels: np.ndarray) -> None:
    if min(wh) < MIN_SIDE_PX:
        raise ValueError(
            f"{name} is {wh[0]} x {wh[1]} px, smaller than {MIN_SIDE_PX} px: nothing to register"
        )
    if np.ptp(pixels) == 0:
        raise ValueError(f"{name} has no content: every pixel is {pixels.flat[0]}")


def mif_to_he_pointmap(mif_slide, he_slide, mif_wh, mif_um: float, he_um: float, bilinear) -> PointMap:
    """VALIS's current non-rigid map from the mIF to the H&E, in µm, over the whole mIF image."""
    origin, (ny, nx) = node_grid(mif_wh, mif_um)
    pm = PointMap(np.full((ny, nx, 2), np.nan, np.float32), NODE_UM, origin, MIF, HE)
    for top in range(0, ny, ROWS_PER_CHUNK):
        rows = slice(top, min(top + ROWS_PER_CHUNK, ny))
        with bilinear():
            xy_px = mif_slide.warp_xy_from_to(pm.nodes(rows) / mif_um, he_slide, non_rigid=True)
        pm.xy[rows] = (np.asarray(xy_px) * he_um).reshape(-1, nx, 2)
    return pm


def write_pointmaps(directory: Path, mif_to_he: PointMap, he_wh, he_um: float) -> None:
    pad = 0.5 * he_um + NODE_UM
    extent = (-pad, -pad, (he_wh[0] - 0.5) * he_um + NODE_UM, (he_wh[1] - 0.5) * he_um + NODE_UM)
    mif_to_he.save(directory / "mif_to_he.npz")
    # The inverse by inverting the forward map (Levente's default `invert`); NaN where no mIF is.
    mif_to_he.inverse(extent).save(directory / "he_to_mif.npz")


def register(args, crop: dict, maps: Path, record: dict, work: Path) -> None:
    """Run VALIS and write the rigid, non-rigid and (with --micro-um) micro stages."""
    placement = np.array(crop["mif_core_to_he_crop_um"], float)
    if crop["outside_he"]:
        raise ValueError("the core maps outside the H&E (crop.json outside_he): nothing to register")
    he_wh, he_small = he_shape(args.he)
    check_content("the H&E crop", he_wh, he_small)
    dna = read_dna(args.mif, args.dna_index)
    mif_wh = (dna.shape[1], dna.shape[0])
    check_content("the mIF DNA channel", mif_wh, dna)

    # VALIS names images after their files; given_rigid reads '<number>_<name>'.
    src = work / "valis_in"
    src.mkdir(parents=True, exist_ok=True)
    mif_f, he_f = src / f"0_{MIF}.ome.tif", src / f"1_{HE}.ome.tif"
    write_grey(mif_f, dna, args.mif_um)
    del dna
    he_f.symlink_to(Path(args.he).resolve())

    os.environ.setdefault("MPLCONFIGDIR", str(work / "matplotlib"))  # HOME may be unwritable in a container
    import he_valis_fixes
    from skimage import transform
    from valis import feature_detectors, registration, slide_io

    he_valis_fixes.install()
    slide_io.BF_FORMAT_F = str(
        work / "bf_formats.txt"
    )  # init_jvm writes it; the .sif package dir is read-only
    he_valis_fixes.given_rigid(
        px_to_um={MIF: np.diag([args.mif_um, args.mif_um, 1.0]), HE: np.diag([args.he_um, args.he_um, 1.0])},
        width_px={MIF: mif_wh[0], HE: he_wh[0]},
        fixed_um_to_other_um=placement,
        fixed=MIF,
        other=HE,
    )
    try:
        registrar = registration.Valis(
            str(src),
            str(work),
            name="valis",
            reference_img_f=str(mif_f),
            align_to_reference=True,
            do_rigid=False,  # rigid_register_partial, which given_rigid seeds with the placement
            # given_rigid replaces the feature matches, but VALIS crashes when nothing matches (an H&E
            # and a DNA image may share no features): in sorting, which two ordered images skip, and in
            # a rematch, which one matcher for both skips.
            imgs_ordered=True,
            feature_detector_cls=feature_detectors.DiskFD,
            matcher_for_sorting=registration.DEFAULT_MATCHER,
            crop_for_rigid_reg=False,  # given_rigid takes processed pixels as the whole image, scaled
            transformer_cls=transform.AffineTransform,  # a placement may be mirrored
            max_processed_image_dim_px=PROCESSED_PX,
            max_non_rigid_registration_dim_px=NONRIGID_PX,
        )
        rigid, non_rigid, _ = registrar.register()
        if rigid is None or non_rigid is None:
            raise RuntimeError("VALIS register() failed; its traceback is in the log above")
        mif_slide, he_slide = registrar.get_slide(f"0_{MIF}"), registrar.get_slide(f"1_{HE}")
        for slide, wh in ((mif_slide, mif_wh), (he_slide, he_wh)):
            if tuple(slide.slide_dimensions_wh[0]) != tuple(wh):
                raise RuntimeError(f"VALIS read {slide.name} as {slide.slide_dimensions_wh[0]} px, not {wh}")

        # The rigid map is affine: fit it to the corners of the mIF grid and one inner point.
        origin, (ny, nx) = node_grid(mif_wh, args.mif_um)
        nodes = np.array([[0, 0], [nx - 1, 0], [0, ny - 1], [nx - 1, ny - 1], [nx // 2, ny // 3]])
        points = origin + nodes * NODE_UM
        moved = mif_slide.warp_xy_from_to(points / args.mif_um, he_slide, non_rigid=False) * args.he_um
        rigid_um = affine_fit(points, moved)
        check_rigid(
            rigid_um, placement, mif_wh, args.mif_um, rigid_tol_um(mif_wh, args.mif_um, he_wh, args.he_um)
        )
        write_stage(maps, "rigid", lambda d: write_matrices(d, rigid_um))
        record["stages"].append("rigid")
        print(f"rigid: {rigid_um.round(4).tolist()}", flush=True)

        def stage(name):
            pm = mif_to_he_pointmap(
                mif_slide, he_slide, mif_wh, args.mif_um, args.he_um, he_valis_fixes.bilinear_points
            )
            write_stage(maps, name, lambda d: write_pointmaps(d, pm, he_wh, args.he_um))
            record["stages"].append(name)
            print(f"{name}: written", flush=True)

        stage("nonrigid")
        if args.micro_um:
            px = int(np.ceil(max(mif_wh) * args.mif_um / args.micro_um))
            if px <= NONRIGID_PX:
                raise ValueError(
                    f"micro_um {args.micro_um} asks for {px} px, not finer than the non-rigid stage ({NONRIGID_PX} px)"
                )
            done, _ = registrar.register_micro(
                max_non_rigid_registration_dim_px=px, reference_img_f=str(mif_f), align_to_reference=True
            )
            if done is None:
                raise RuntimeError("VALIS register_micro() did not run; see the log above")
            stage("micro")
    finally:
        registration.kill_jvm()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mif", required=True, help="mIF core OME-TIFF (CYX), or the stitched slide")
    ap.add_argument("--dna-index", type=int, required=True, help="channel to register on (last-cycle DNA)")
    ap.add_argument("--mif-um", type=float, required=True, help="mIF pixel size, µm")
    ap.add_argument("--he", required=True, help="he_crop.ome.tif from he_crop.py")
    ap.add_argument("--crop-json", required=True, help="crop.json from he_crop.py")
    ap.add_argument("--micro-um", type=float, help="micro registration at this pixel size, µm; omit for none")
    ap.add_argument("--out", default=".", help="directory for registration/")
    args = ap.parse_args(argv)

    start = time.time()
    out = Path(args.out) / "registration"
    maps, work = out / "maps", Path(args.out) / "valis_work"
    crop = json.loads(Path(args.crop_json).read_text())
    placement = np.array(crop["mif_core_to_he_crop_um"], float)
    args.he_um = float(crop["he_um"])
    write_stage(maps, "placement", lambda d: write_matrices(d, placement))

    try:
        valis_version = version("valis-wsi")
    except PackageNotFoundError:
        valis_version = None
    record = {"status": "failed", "error": None, "stages": ["placement"], "valis_version": valis_version}
    record["rigid"] = "given"  # the rigid stage is the placement, passed through VALIS, not refined
    record["micro_um"] = args.micro_um or None
    try:
        register(args, crop, maps, record, work)
        record["status"] = "ok"
    except Exception as e:  # a registration failure must not fail the run
        traceback.print_exc()
        record["error"] = f"{type(e).__name__}: {e}"
        print(
            f"WARNING: registration failed, the warp will use stage {record['stages'][-1]}: {e}", flush=True
        )
    record["minutes"] = round((time.time() - start) / 60, 2)
    record["peak_mem_gb"] = peak_mem_gb()
    (out / "registration.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
