# GrandQC image (docker.io/josenimo/grandqc:002688d-2)

[GrandQC](https://github.com/cpath-ukk/grandqc) at `002688d` (source in `/opt/grandqc-src`), CPU-only
torch, with the tissue model (`Tissue_Detection_MPP10.pth`, Zenodo
[14507273](https://zenodo.org/records/14507273)) and the 1.5 µm/px artefact model
(`GrandQC_MPP15.pth`, Zenodo [14041538](https://zenodo.org/records/14041538)) baked in, so no run
needs the network. Runs `bin/he_qc.py` (H&E QC). `check_image.py` is at `/opt/check_image.py`.

## Licence and citation

GrandQC is distributed under a **non-commercial** licence and its use is subject to the terms of the
original licence: code and artefact weights [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)
([LICENSE](https://github.com/cpath-ukk/grandqc/blob/main/LICENSE), also in `/opt/grandqc-src/LICENSE`),
tissue weights [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). This is a private
academic image, unchanged weights, with attribution. If you use it, cite:

> Weng Z. et al. "GrandQC: a comprehensive solution to quality control problem in digital pathology".
> Nature Communications 15, 10685 (2024). https://doi.org/10.1038/s41467-024-54769-y

## Commands

- Build (~10 min under emulation):
  `docker buildx build --platform linux/amd64 --load -t docker.io/josenimo/grandqc:002688d-2 tools/containers/grandqc`
- Mac check (offline, read-only and non-root like a `.sif` under Apptainer):
  `docker run --rm --platform linux/amd64 --network none --read-only --tmpfs /tmp --user 65534:65534 docker.io/josenimo/grandqc:002688d-2 python /opt/check_image.py`
- Mac run of `he_qc.py` on a crop in `$CROP` (`he.ome.tif`, `he_frame.json`):
  `docker run --rm --platform linux/amd64 --network none --read-only --tmpfs /tmp --user "$(id -u):$(id -g)" -v "$PWD/bin:/repo/bin:ro" -v "$CROP:/data" -w /data docker.io/josenimo/grandqc:002688d-2 python /repo/bin/he_qc.py --image he.ome.tif --frame he_frame.json --out he_qc`
- Push (public; image staging pulls it): `docker push docker.io/josenimo/grandqc:002688d-2`
- Save: `docker save docker.io/josenimo/grandqc:002688d-2 -o grandqc_002688d-2.tar`
- SIF on the cluster: `sbatch tools/build_sif.sbatch docker.io/josenimo/grandqc:002688d-2`, or from the tar with `--name docker.io-josenimo-grandqc-002688d-2.img grandqc_002688d-2.tar`
- Cluster check (CPU node, as an `sbatch` or interactive job):
  `apptainer exec --containall "$NXF_SINGULARITY_CACHEDIR/docker.io-josenimo-grandqc-002688d-2.img" python /opt/check_image.py`
  It prints versions, loads both models and runs one patch through each, then `ok`. Send the output back.

Environment (read by `he_qc.py`): `GRANDQC_COMMIT`, `GRANDQC_TISSUE_MODEL`, `GRANDQC_ARTEFACT_MODEL`.

## Findings (2026-11-29)

- **Checkpoints.** `Tissue_Detection_MPP10.pth` is a state dict for a two-class `smp.UnetPlusPlus`
  on `timm-efficientnet-b0`, built here with `encoder_weights=None` (upstream's `"imagenet"` downloads them).
  `GrandQC_MPP15.pth` is a whole pickled `smp.Unet` whose pickle names `timm.models.layers.activations`,
  so it needs `segmentation_models_pytorch==0.3.1` with the `timm==0.4.12` it pins, and
  `torch.load(..., weights_only=False)`. Weights were checked against Zenodo's md5, then pinned by sha256 in `ADD`.
  The artefact model has 8 output channels; upstream uses 1-7 (1 tissue, 2 fold, 3 dark spot /
  foreign object, 4 pen, 5 air bubble / slide edge, 6 out of focus, 7 background).
- **Versions.** Python 3.11.18 (`python:3.11.18-slim-bookworm`), torch 2.0.1+cpu, torchvision 0.15.2+cpu,
  segmentation_models_pytorch 0.3.1, timm 0.4.12, pretrainedmodels 0.7.4, efficientnet-pytorch 0.7.1,
  six 1.16.0 (`pretrainedmodels` imports it), numpy 1.26.4, opencv-python-headless 4.7.0.72,
  Pillow 10.4.0, tifffile 2026.3.3, imagecodecs 2026.1.14. 470 MB on disk.
- **Offline check passed** on the Mac (emulated amd64, `--network none --read-only`): tissue
  `<All keys matched successfully>`, artefact `Unet` with 8 outputs, one patch through each, `ok`.
  NNPACK prints "Unsupported hardware" under emulation; harmless.
- **`he_qc.py` on a crop.** A 2000 px centre crop of OpenSlide's public `CMU-1-Small-Region.svs`
  (0.499 µm/px), written as a 3-level OME-TIFF after a label series (`series_index` 1), both YXS and
  SYX: level 2 (1.996 µm/px) read, 665 px at 1.5 µm/px, tissue 45.7 %, all of it class 1;
  identical masks for both layouts. With a painted green pen stroke and a blurred block: pen 4.5 %,
  out of focus 14.0 % of tissue, in the right places on the overlay.

## Fix (2026-12-08, `002688d-2`)

`002688d-1` failed every HE_QC on the cluster with `PermissionError` on the weights: `ADD --chmod=644`
also made the parent dirs it created 644, so Apptainer's non-root user could not enter them. The
Docker check ran as root and missed it. Now `chmod -R a+rX /opt/grandqc`, and the Mac checks run non-root.
