# VALIS image (docker.io/josenimo/valis:1.2.0-1)

[VALIS](https://github.com/MathOnco/valis) 1.2.0 (`valis-wsi`) with the pins of Levente's `valis_pipeline`
`envs/valis.yml` (commit `6df4c18`, CPU torch), plus `pytest` for the unit tests that run in this image.
Bio-Formats and the DISK, DeDoDe and LightGlue weights are baked in, so no run needs the network.
Runs H&E placement, cropping, registration and registration QC. `check_image.py` and a verbatim copy of
Levente's `valis_fixes.py` (for the check only) are in `/opt/`.

- Build (~15 min under emulation, most of it the DeDoDe weights):
  `docker buildx build --platform linux/amd64 --load -t docker.io/josenimo/valis:1.2.0-1 tools/containers/valis`
- Mac check (offline, read-only like a `.sif`; Python directly, as Apptainer skips the micromamba entrypoint):
  `docker run --rm --platform linux/amd64 --network none --read-only --tmpfs /tmp -e HOME=/tmp --entrypoint python docker.io/josenimo/valis:1.2.0-1 /opt/check_image.py`
- Push (public; image staging pulls it): `docker push docker.io/josenimo/valis:1.2.0-1`
- Save: `docker save docker.io/josenimo/valis:1.2.0-1 -o valis_1.2.0-1.tar`
- SIF on the cluster: `sbatch tools/build_sif.sbatch docker.io/josenimo/valis:1.2.0-1`, or from the tar with `--name docker.io-josenimo-valis-1.2.0-1.img valis_1.2.0-1.tar`
- Cluster check (CPU node, as an `sbatch` or interactive job):
  `apptainer exec --containall "$NXF_SINGULARITY_CACHEDIR/docker.io-josenimo-valis-1.2.0-1.img" python /opt/check_image.py`
  It prints versions, the JVM class path and the rigid error, then `ok`. Send the output back.

Environment: `VALIS_VERSION=1.2.0`, `JAVA_HOME=/opt/conda/lib/jvm`, `TORCH_HOME=/opt/torch` (baked weights).

## Findings (2026-11-29)

- **Versions.** Python 3.11.18, valis-wsi 1.2.0, torch 2.14.1+cpu, torchvision 0.29.1+cpu, kornia 0.8.3,
  numpy 1.26.4, scipy 1.17.1, scikit-image 0.26.0, opencv-contrib-python-headless 4.9.0.80,
  tifffile 2026.3.3, imagecodecs 2026.1.14, aicspylibczi 3.3.1, pandas 3.0.6, PyYAML 6.0.3, zarr 3.0.10,
  pytest 9.2.0; conda-forge libvips 8.18.7, pyvips 3.2.0, openslide 4.0.1, openjdk 17.0.18, maven 3.10.0.
  Unpinned VALIS deps resolved to scyjava 1.12.5, JPype1 1.8.0, ome-types 0.7.0.
- **Bio-Formats.** `init_jvm` (`slide_io.py`) uses `bioformats_package.jar` next to `slide_io.py` if it exists,
  else scyjava fetches `ome:formats-gpl` from Maven. The image has Bio-Formats 8.5.0 (latest stable, sha256
  checked) at `/opt/conda/lib/python3.11/site-packages/valis/bioformats_package.jar`.
- **Weights.** Importing `valis.registration` builds a DISK + LightGlue matcher, which downloads weights.
  The DISK, DeDoDe (with DINOv2 ViT-L, 1.2 GB) and LightGlue weights are in `$TORCH_HOME/hub/checkpoints`,
  as in upstream's Dockerfile.
- **Read-only `.sif`.** `init_jvm` rewrites `valis/data/bf_formats.txt` inside the package and fails
  with `OSError: Read-only file system`. Set `slide_io.BF_FORMAT_F` to a writable path first, as the check does.
- **Rigid only.** With `non_rigid_registrar_cls=None`, `Valis.cleanup()` raises an
  `AttributeError` (`non_rigid_reg_kwargs`) and `register()` returns `(None, None, None)`; it catches its own errors, so check the result.
- **Offline check passed** on the Mac (emulated amd64, `--network none --read-only`): JVM class path is the
  bundled jar, no `~/.m2` or `~/.jgo`, no download in the log, rigid error 0.75 px, `ok`. No AVX problem.
- **Size.** 8.2 GB on disk, 2.8 GB compressed (torch 0.8 GB, weights 1.4 GB).
