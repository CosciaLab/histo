#!/usr/bin/env python3
# GrandQC inference after cpath-ukk/grandqc, commit 002688d74a4ac86dfbb816a96df8461d6080f88a
# (02_WSI_inference_OME_TIFF_QC). GrandQC: Weng Z. et al., Nat Commun 15, 10685 (2024),
# https://doi.org/10.1038/s41467-024-54769-y. CC BY-NC-SA 4.0, non-commercial use only.
"""H&E QC with GrandQC: tissue, then artefacts, on CPU. Descriptive only: it never filters or stops.

Reads the H&E series at he_frame.json["series_index"] at the pyramid level nearest the artefact
model's pixel size, resized to exactly that size. Writes he_qc.json, mask.png (class index at
model_mpp) and overlay.jpg.

Deliberate differences from upstream's OME-TIFF script: CPU, not a hard-coded cuda; the pixel size
from he_frame.json, not mpp = 0.2425; one pyramid level read, not level 0; the last patch of a row
or column is end-aligned (and an image under one patch is padded with white) instead of dropped;
the tissue map is resized to model_mpp with nearest neighbour, not Lanczos.
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

MODEL_MPP = 1.5  # GrandQC_MPP15.pth, upstream's default ("7x")
TISSUE_MPP = 10.0  # Tissue_Detection_MPP10.pth
PATCH = 512
ENCODER = "timm-efficientnet-b0"
TISSUE_INDEX = 0  # tissue model: 0 tissue, 1 background
BACKGROUND = 7
MIN_TISSUE_PX = 50  # upstream skips an artefact patch with no more tissue pixels than this
# Artefact model classes (upstream README and mask_to_geojson).
CLASSES = {
    1: "tissue",
    2: "fold",
    3: "dark spot / foreign object",
    4: "pen",
    5: "air bubble / slide edge",
    6: "out of focus",
}
# Upstream's colors_QC7, for classes 1..7.
COLORS = {
    1: (128, 128, 128),
    2: (255, 99, 71),
    3: (0, 255, 0),
    4: (255, 0, 0),
    5: (255, 0, 255),
    6: (75, 0, 130),
}
COLORS[BACKGROUND] = (255, 255, 255)


def pick_level(levels_um: list[float], target_um: float) -> int:
    """Index of the level whose pixel size is nearest the target; the finer one on a tie."""
    return min(range(len(levels_um)), key=lambda i: abs(levels_um[i] - target_um))


def class_areas(mask: np.ndarray, tissue: np.ndarray, classes: dict[int, str]) -> list[dict]:
    """Per class, its share of the tissue area in percent; None when there is no tissue."""
    total = int(tissue.sum())
    inside = mask[tissue]
    return [
        {
            "index": index,
            "name": name,
            "area_percent_of_tissue": 100.0 * int((inside == index).sum()) / total if total else None,
        }
        for index, name in sorted(classes.items())
    ]


def read_level(path, series_index: int, level: int, expected_wh: tuple[int, int]) -> np.ndarray:
    """One pyramid level of one series as YXS uint8, checked against he_frame.json's size."""
    path = Path(path)
    with tifffile.TiffFile(path) as tif:
        if not 0 <= series_index < len(tif.series):
            raise SystemExit(f"{path.name}: no series {series_index}; it has {len(tif.series)}")
        series = tif.series[series_index]
        if not 0 <= level < len(series.levels):
            raise SystemExit(f"{path.name}: series {series_index} has no level {level}")
        lv = series.levels[level]
        axes = lv.axes
        wh = (lv.shape[axes.index("X")], lv.shape[axes.index("Y")])
        if wh != tuple(expected_wh):
            raise SystemExit(
                f"{path.name}: level {level} is {wh} px, he_frame.json says {tuple(expected_wh)}"
            )
        # A downsampled level near 1.5 µm/px: small enough to hold whole.
        data = lv.asarray()
    if axes == "SYX":
        data = data.transpose(1, 2, 0)
    elif axes != "YXS":
        raise SystemExit(f"{path.name}: expected axes YXS or SYX, got {axes}")
    return np.ascontiguousarray(data)


def resize_to(rgb: np.ndarray, from_um: float, to_um: float) -> np.ndarray:
    """Resample RGB to exactly to_um per pixel (Lanczos, as upstream's patches)."""
    h, w = rgb.shape[:2]
    size = (max(1, round(w * from_um / to_um)), max(1, round(h * from_um / to_um)))
    if size == (w, h):
        return rgb
    return np.asarray(Image.fromarray(rgb).resize(size, Image.Resampling.LANCZOS))


def _starts(n: int) -> list[int]:
    """Patch starts covering n >= PATCH pixels; the last one is end-aligned."""
    return [*range(0, n - PATCH, PATCH), n - PATCH]


def _segment(model, rgb: np.ndarray, prep, skip=None, fill: int = BACKGROUND) -> np.ndarray:
    """Argmax class per pixel from PATCH-sized patches; skip(y, x) patches get fill."""
    import torch

    h, w = rgb.shape[:2]
    padded = np.full((max(h, PATCH), max(w, PATCH), 3), 255, np.uint8)  # white is glass
    padded[:h, :w] = rgb
    out = np.full(padded.shape[:2], fill, np.uint8)
    # Reverse order, so the earlier patch wins where the end-aligned one overlaps it, as upstream.
    for y in reversed(_starts(padded.shape[0])):
        for x in reversed(_starts(padded.shape[1])):
            if skip is not None and skip(y, x):
                continue  # out is pre-filled
            patch = padded[y : y + PATCH, x : x + PATCH]
            tensor = torch.from_numpy(prep(patch).transpose(2, 0, 1).astype("float32")).unsqueeze(0)
            with torch.no_grad():
                out[y : y + PATCH, x : x + PATCH] = model(tensor).argmax(1)[0].numpy()
    return out[:h, :w]


def run_grandqc(rgb: np.ndarray, tissue_model: str, artefact_model: str, threads: int):
    """GrandQC on RGB at MODEL_MPP: the class mask, the artefact model's output inside the tissue map."""
    import cv2
    import segmentation_models_pytorch as smp
    import torch

    torch.set_num_threads(threads)
    prep = smp.encoders.get_preprocessing_fn(ENCODER, "imagenet")  # normalisation only; no download

    # Tissue at 10 µm/px, through JPEG quality 80 as upstream ("trained on jpeg compressed images").
    td = smp.UnetPlusPlus(encoder_name=ENCODER, encoder_weights=None, classes=2, activation=None)
    td.load_state_dict(torch.load(tissue_model, map_location="cpu"))
    td.eval()
    h, w = rgb.shape[:2]
    small = cv2.resize(
        rgb,
        (max(1, round(w * MODEL_MPP / TISSUE_MPP)), max(1, round(h * MODEL_MPP / TISSUE_MPP))),
        interpolation=cv2.INTER_CUBIC,
    )
    small = cv2.imdecode(cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], cv2.IMREAD_COLOR)
    tissue = _segment(td, small, prep, fill=1 - TISSUE_INDEX) == TISSUE_INDEX
    tissue = cv2.resize(tissue.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
    print(f"tissue map: {tissue.mean():.3f} of {w} x {h} px at {MODEL_MPP} um/px", flush=True)

    # Artefacts at MODEL_MPP, on patches with tissue; a full pickled smp Unet, hence weights_only=False.
    art = torch.load(artefact_model, map_location="cpu", weights_only=False)
    art.eval()

    def no_tissue(y, x):
        return tissue[y : y + PATCH, x : x + PATCH].sum() <= MIN_TISSUE_PX

    mask = _segment(art, rgb, prep, skip=no_tissue)
    return np.where(tissue, mask, BACKGROUND).astype(np.uint8)


def overlay(rgb: np.ndarray, mask: np.ndarray, max_px: int) -> np.ndarray:
    """Upstream's overlay (70 % image, 30 % class colour), at most max_px on the long side."""
    h, w = mask.shape
    scale = min(1.0, max_px / max(h, w))
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    if size != (w, h):
        rgb = np.asarray(Image.fromarray(rgb).resize(size, Image.Resampling.LANCZOS))
        mask = np.asarray(Image.fromarray(mask).resize(size, Image.Resampling.NEAREST))
    lut = np.zeros((256, 3), np.uint8)
    for index, color in COLORS.items():
        lut[index] = color
    return (0.7 * rgb + 0.3 * lut[mask]).round().astype(np.uint8)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", required=True, help="H&E OME-TIFF")
    ap.add_argument("--frame", required=True, help="he_frame.json from he_describe.py")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--overlay-max-px", type=int, default=2000)
    args = ap.parse_args(argv)

    models = {k: os.environ.get(k) for k in ("GRANDQC_TISSUE_MODEL", "GRANDQC_ARTEFACT_MODEL")}
    missing = [k for k, v in models.items() if not v or not Path(v).is_file()]
    if missing:
        raise SystemExit(f"GrandQC weights not found ({', '.join(missing)}); run in the grandqc image")

    frame = json.loads(Path(args.frame).read_text())
    levels = frame["levels"]
    levels_um = [frame["um_per_px"] * levels[0][0] / lv[0] for lv in levels]
    level = pick_level(levels_um, MODEL_MPP)
    print(f"level {level} of {len(levels)}: {levels[level]} px at {levels_um[level]:.4g} um/px", flush=True)
    rgb = read_level(args.image, frame["series_index"], level, levels[level])
    rgb = resize_to(rgb, levels_um[level], MODEL_MPP)

    mask = run_grandqc(rgb, models["GRANDQC_TISSUE_MODEL"], models["GRANDQC_ARTEFACT_MODEL"], args.threads)
    # Tissue is classes 1-6 of the final mask: the artefact model also calls glass inside the coarse tissue map.
    tissue = np.isin(mask, list(CLASSES))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    Image.fromarray(mask).save(out / "mask.png")
    Image.fromarray(overlay(rgb, mask, args.overlay_max_px)).save(out / "overlay.jpg", quality=90)
    report = {
        "level_used": level,
        "level_um": levels_um[level],
        "model_mpp": MODEL_MPP,
        "tissue_fraction": float(tissue.mean()),
        "classes": class_areas(mask, tissue, CLASSES),
    }
    (out / "he_qc.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
