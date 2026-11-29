# H&E spikes

Throwaway scripts that answer three design questions before the H&E build (design spec,
"Spikes before the build"). You submit them on the cluster; nothing here runs elsewhere.
Levente's pipeline (`/fast/AG_Coscia/Levente/valis_pipeline`, conda envs `valis_pipeline` and
`valis_pipeline_spatialdata`) does the registration. One YAML config per registration; steps are
`python scripts/<step>.py CONFIG.yml` (prepare, place, register, qc); `bash slurm/submit.sh CONFIG.yml`
chains them with sbatch, skips finished steps (resubmitting resumes) and writes to `outdir/name/`.

## Staging the three images (spike 1)

The sbatch reads `$NXF_SINGULARITY_CACHEDIR` and never writes to it. Check first:

```bash
ls "$NXF_SINGULARITY_CACHEDIR" | grep -E 'b3f18a72|e8fbb37f|719a355f'
```

Missing ones: build with `tools/build_sif.sbatch` (see docs/usage.md), using these URIs and the
cache name the sbatch expects (scheme dropped, `/` and `:` to `-`, plus `.img`). They are the
nf-core `bftools/showinf`, `bioformats2raw` and `raw2ometiff` Apptainer URIs:

```text
https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/b3/b3f18a7262bb2d6c2f64b1e09c65bb1b0b315baabb9bded73678a33c5fcb55ac/data
https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/e8/e8fbb37ff998b40a62b21207ac52f00ca379cea1ad9e96040e7a461f5b5ac1e9/data
https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/71/719a355f81f57ee91f5e3a66bb46687b81247eb55d84c2e57dce5d452f54b70a/data
```

These are Seqera Wave-built blobs that Apptainer cannot pull as a docker ref. If building from the
URL fails, use the docker fallbacks the same modules list (`community.wave.seqera.io/library/bftools:8.0.0--3d36406c00785003`,
`.../bioformats2raw:0.12.1--503439f3c2940fe1`, `.../blosc_raw2ometiff:6ae5a6e69f313aa5`), copy the
resulting `.img` to the name the sbatch prints in its error, and edit the three URI lines in the
sbatch to the docker form. Uncertain: Nextflow's exact cache name for the https form was written
from memory; the sbatch fails with the expected name if it does not match.

## Spike 1: one real `.czi`

Question: compression, pixel type, scenes, whether ZEN wrote stitched positions, and whether
bioformats stitching shows seams that Levente's `aicspylibczi` conversion does not.

```bash
sbatch tools/he_spikes/spike1_czi.sbatch /path/to/he.czi $SCRATCH/spike1 [SCENE]
```

`SCENE` is 1-based, as in his config. The bftools side converts only that scene
(`bioformats2raw --series SCENE-1`; the flag name and 0-based index are from memory of
bioformats2raw 0.12, not checked against its `--help`, so run `bioformats2raw --help` in the
container if the job complains), and each OME-TIFF holds one scene, which `compare_czi.py` reads.

Step 3 writes a minimal config (`levente.yml`) and runs his `prepare.py` on it; the conversion is
`levente/spike1/inputs/he.ome.tif`, a lossless full-res copy that he checks against the czi at 5
random windows. His reference and moving entries both name the czi, so it is converted twice
(only `he.ome.tif` is compared); if his config validation rejects that, give `moving` a copy of
the file.

Outputs: `showinf.txt`, `bftools.ome.tif`, `levente/spike1/inputs/he.ome.tif`, `compare/compare.json` (shape, pixel size, series, dtype,
differing-pixel fraction), `compare/seam*.png` (the four 512 px blocks where the two differ most,
bftools on the left, Levente on the right, at 100%).

Report: compression and pixel type (showinf), scene count, stitched positions or not, the
differing fraction, and which side shows seams. Favours `aicspylibczi` -> Task 4 uses a local
`HE_CONVERT`.

## Spike 2: cheaper path on one TMA slide (when you have one)

Question: does coarse whole-slide placement put each Coreograph core box onto the right H&E core
with a 500 um margin? Needs the slide from the pipeline's output (Ashlar `{sample}.ome.tif`, the
Coreograph `{slide}_centroids.txt` and `{slide}_coreNNN.ome.tif`) and the H&E OME-TIFF.

Copy `spike2_place.yml`, fill the placeholders: reference = the Ashlar slide OME-TIFF with
`channel` = the last-cycle DNA channel name (Ashlar writes names like `Channel:0:N`; exact form
unchecked, read them with `tiffcomment slide.ome.tif | grep -o 'Name="[^"]*"'`), moving = the H&E
`.czi`, `placement: search`. Leave `placement_check: stop`. The job runs `prepare.py` then
`place.py` only (no register). On ambiguity `place.py` writes `"ambiguous": true` into
`placement.json` and exits normally (`register.py` is what refuses), so the job carries on to the
core boxes and prints `ambiguous` and `gap`. If it is true, look at `qc/placement.jpg`: a wrong
overlay is a spike result, not something to override. If `place.py` itself exits non-zero the job
stops with an error (no stale `placement.json` from an earlier run is read).

```bash
sbatch tools/he_spikes/spike2.sbatch my_place.yml slide.ome.tif he.ome.tif \
    slide_centroids.txt cores_dir/ <dna_index>
```

(`he.ome.tif` for the crops: the spike 1 output, or his `inputs/he.ome.tif`.)

Pass: in `boxes/contact_sheet.png` (row per core: mIF DNA | H&E crop), every core's tissue lies
inside its crop. Also read `boxes/core_boxes.json`: `box_matches_core_pixels` must be true for
every core. If not, the crop geometry assumption below is wrong, so the contact sheet is not
trustworthy; report that.

Unverified Coreograph assumptions (upstream source was not available here):

- `{slide}_centroids.txt` rows are `(y, x)` in full-resolution slide pixels (as in
  `bin/coreograph_detect.py`).
- Core `N` is row `N-1`; the pipeline's patch keeps UNetCoreograph's own core number.
- A core image is a window centred on the centroid, the same size for every core
  (`estCoreDiam` padding), clipped at the slide edge. The script centres the core-image shape
  on the centroid and clips; an edge core's true centre differs.

`box_matches_core_pixels` in `core_boxes.json` tests all three per core.

Coordinates are (x, y), x right and y down, in every map and in `affine_apply(matrix, xy)` (his
`pointmap.py`; the spike's own helpers are `map_box` and `map_point`). The job prints the matrix and the first core's centre in mIF um, H&E um and H&E px for a sanity check.

His `placement.json` key `reference_um_to_moving_um` (3x3, um of reference to um of moving;
um = pixel index \* pixel size, 0 at the centre of the top-left pixel) is the script's default.

## Spike 3: micro registration on and off (VALIS #253)

Question: does `micro_um: 0.5` improve the manual-landmark error on one core? Draw validation
landmarks in QuPath ("export points", paired by row, reference and moving). Fill the
placeholders in `spike3_micro/micro_off.yml` and `micro_on.yml`; they differ only in `name` and
`micro_um`. Submit each:

```bash
cd /fast/AG_Coscia/Levente/valis_pipeline
bash slurm/submit.sh /path/to/micro_off.yml
bash slurm/submit.sh /path/to/micro_on.yml
```

If a run stops at placement on ambiguity, read `qc/placement.jpg`, set `placement_check:
confirmed` in both configs and resubmit (finished steps are skipped).

Report: the manual landmark errors per stage in `qc/summary.csv` (and `qc/landmark_errors.csv`)
for both runs, and whether `micro` beats `nonrigid`. Sets the default of `he_micro_um` (Task 1).

## Then

Record the outcomes under the spec's "Spikes" section and tell the agent to resume with Task 1.
