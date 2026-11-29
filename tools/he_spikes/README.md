# H&E spikes

Throwaway scripts that answer three design questions before the H&E build (design spec,
"Spikes before the build"). You submit them on the cluster; nothing here runs elsewhere.
Levente's pipeline (`/fast/AG_Coscia/Levente/valis_pipeline`, conda envs `valis_pipeline` and
`valis_pipeline_spatialdata`) does the registration; read his README and `slurm/` for the exact
command of each step. Two of the scripts below need that command from you (`LEVENTE_CONVERT_CMD`,
`PLACE_CMD`) because it was not available when these were written.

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
export LEVENTE_CONVERT_CMD='<his prepare.py command that converts "$CZI" to "$OUT/levente.ome.tif">'
sbatch tools/he_spikes/spike1_czi.sbatch /path/to/he.czi $SCRATCH/spike1
```

Without `LEVENTE_CONVERT_CMD` it stops after step 2; convert with his tools, then:

```bash
python tools/he_spikes/compare_czi.py $OUT/bftools.ome.tif $OUT/levente.ome.tif --out $OUT/compare
```

(`compare_czi.py` needs numpy, tifffile, zarr, Pillow; the `valis_pipeline` env should have them.
`grep -rn "def convert_czi" /fast/AG_Coscia/Levente/valis_pipeline` finds his function.)

Outputs: `showinf.txt`, `bftools.ome.tif`, `compare/compare.json` (shape, pixel size, series, dtype,
differing-pixel fraction), `compare/seam*.png` (the four 512 px blocks where the two differ most,
bftools on the left, Levente on the right, at 100%).

Report: compression and pixel type (showinf), scene count, stitched positions or not, the
differing fraction, and which side shows seams. Favours `aicspylibczi` -> Task 4 uses a local
`HE_CONVERT`.

## Spike 2: cheaper path on one TMA slide (when you have one)

Question: does coarse whole-slide placement put each Coreograph core box onto the right H&E core
with a 500 um margin? Needs the slide from the pipeline's output (Ashlar `{sample}.ome.tif`, the
Coreograph `{slide}_centroids.txt` and `{slide}_coreNNN.ome.tif`) and the H&E OME-TIFF.

Make a copy of Levente's config with `placement: search`, the Ashlar slide as reference (last-cycle
DNA) and the H&E as moving. Leave `placement_check` at its default `stop`. If the step stops on
ambiguity, look at `qc/placement.jpg`: if the overlay is wrong, that is a spike result, not a
config to override.

```bash
export PLACE_CMD='<his place.py command; uses $CONFIG, runs in $OUT, writes $OUT/placement.json>'
sbatch tools/he_spikes/spike2.sbatch $SCRATCH/spike2 my_place.yml slide.ome.tif he.ome.tif \
    slide_centroids.txt cores_dir/ <dna_index>
```

Pass: in `boxes/contact_sheet.png` (row per core: mIF DNA | H&E crop), every core's tissue lies
inside its crop. Also read `boxes/core_boxes.json`: `box_matches_core_pixels` must be true for
every core. If not, the crop geometry assumption below is wrong, so the contact sheet is not
trustworthy; report that.

Assumptions to check (not verified against upstream source, which was not available here):

- `{slide}_centroids.txt` rows are `(y, x)` in full-resolution slide pixels (`np.savetxt` of
  regionprops centroids divided by the downsample factor; same as `bin/coreograph_detect.py`).
- Core `N` is row `N-1`. The pipeline's patch keeps UNetCoreograph's own core number.
- A core image is a window of the slide centred on the centroid, with the same size for every core
  (UNetCoreograph's `estCoreDiam` padding), clipped at the slide edge. The script centres the
  core-image shape on the centroid and clips; for a clipped (edge) core the true centre differs,
  which `box_matches_core_pixels` will flag.
- The placement matrix is read from `placement.json` key `reference_um_to_moving_um` (3x3, mIF
  slide um to H&E um, `um = px * pixel size`). That is the new pipeline's key; Levente's own
  `placement.json` key may differ. The script lists the keys if it is not found; pass
  `--matrix-key` through a manual run of `spike2_core_boxes.py` if needed.

## Spike 3: micro registration on and off (VALIS #253)

Question: does `micro_um: 0.5` improve the manual-landmark error on one core? Pick one core, draw
validation landmarks in QuPath as Levente's README describes, and make two configs from the same
base config: `spike3_micro/micro_off.yml` (key absent) and `micro_on.yml` (`micro_um: 0.5`) show
the only difference. Run his full register + QC steps twice with separate output directories,
leaving `placement_check` at its default.

Report: the manual landmark error per stage (`qc/summary.csv`) for both runs, and whether `micro`
beats `nonrigid`. Sets the default of `he_micro_um` (Task 1).

## Then

Record the outcomes under the spec's "Spikes" section and tell the agent to resume with Task 1.
