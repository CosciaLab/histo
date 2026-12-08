# H&E Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** With `use_he`, every final store holds the mIF image and an `he` image: the same section's
H&E, warped non-rigidly by VALIS onto an N× finer mIF grid (`Scale(1/N)` to `global`).

**Architecture:**

- After preprocessing, two parallel tracks. The mIF track is unchanged. A new `HE_REGISTRATION`
  subworkflow converts the `.czi` (nf-core `BIOFORMATS2RAW` → `RAW2OMETIFF`), runs GrandQC, places
  the slide mIF on the H&E, crops per core and registers per core with VALIS. It then warps the
  native H&E through the saved map into a one-element store.
- The tracks meet before QC. `ADD_HE` copies `he` into each store, and QC renders an H&E section.
- A failed registration never stops the run. The warp falls back to the coarse placement.

**Tech Stack:** Nextflow DSL2, nf-test, Python 3.11/3.12, VALIS 1.2.0 (`valis-wsi`), pyvips,
OpenCV, numpy/scipy, tifffile, spatialdata 0.8.0, GrandQC (torch, segmentation_models_pytorch),
pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-he-integration-design.md`. Its "Decided" table holds
the user's decisions; do not reopen them.

**Source to adapt:** Levente's `valis_pipeline` at commit `6df4c188418ac37144a1814d241e71449848a34a`
(`/Volumes/RD_Coscia/Levente/valis_pipeline`, read-only; on the cluster at
`/fast/AG_Coscia/Levente/valis_pipeline`).

## Global Constraints

- **No runtime network.**
  - The VALIS image bundles `bioformats_package.jar` in the `valis` package directory, so
    `init_jvm` never reaches Maven.
  - The GrandQC image bakes its weights.
  - Every image is in `tools/container_manifest.py` / `containers.tsv`.
- **Images.**
  - `docker.io/josenimo/valis:1.2.0-1`: place, crop, register, registration QC.
  - `docker.io/josenimo/grandqc:<commit>-1`: H&E QC.
  - `docker.io/josenimo/sopa:2.3.0-1`: warp, `ADD_HE`.
  - nf-core modules keep their own containers.
  - Agents never `docker push`, `git push`, `sbatch` or `srun`; they write the command for the user.
  - Building a `.sif` takes the user about 2 h: never block a task on it.
- **VALIS.** Exactly `valis-wsi==1.2.0`, with Levente's `valis_fixes.py` patches. They refuse any
  other version. Environment pins as in Levente's `envs/valis.yml`, including numpy 1.26.4.
- **Attribution.**
  - Every adapted script starts with: `# Adapted from Levente's valis_pipeline (scripts/<file>), commit 6df4c18.`
  - `CITATIONS.md` gets VALIS, GrandQC (CC BY-NC-SA 4.0), bioformats2raw, raw2ometiff and
    Levente's pipeline.
- **Pinned values.**
  - N = smallest integer with `mIF_um / N <= HE_um`.
  - Warp samples fine pixel j at mIF index `(j + 0.5) / N - 0.5`, bilinearly, from the H&E
    pyramid level closest to but not coarser than the output pixel.
  - `he` image: shape exactly `(3, N·H, N·W)`, uint8, channels `r,g,b`, `Scale([1/N, 1/N], axes=("y","x"))`
    to `global`, pyramid `scale_factors=[N, 2, 2, …]` (with N = 1: `[2, 2, …]`).
  - Outside the H&E: 255 (white).
  - Map grid 5 µm (`NODE_UM`). VALIS processed images 2000 px. Crop margin 500 µm.
  - Map stages, finest first: `micro`, `nonrigid`, `rigid`, `placement`.
- **Registration failure.** It never fails the run (spec "Registration failure").
- **mIF channel.** The registration and placement channel is the last cycle's `dna` channel.
- **Schema.**
  - Edit `nextflow_schema.json` by hand.
  - Optional steps are booleans with `default: false`.
  - Never edit `assets/params_template*.yml`.
- **Stubs and manifest.**
  - Every module that creates a file has a `stub:` block, updated in the same commit as its outputs.
  - Regenerate `containers.tsv` after adding a module.
- **Errors in operators.** Use `error()`, never `assert`.
- **Commits.**
  - `git add` explicit paths.
  - Title under ~60 characters; body a few lines or none.
  - End with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - If prek reformats, re-add and commit again.
- **Comments.** One line of "why".

## Review Focus

1. **A core missing or torn in the H&E**, so VALIS raises or finds no matches.
   - Expected: `registration.json` has `status: failed` with the reason.
   - The store still gets `he`, from `placement` (glass shows).
   - The report says "placement only".
   - The run exits 0.
   - Pinned in Tasks 8, 10 and 12.
2. **VALIS killed for memory.**
   - Expected: one retry with more memory, then the task is ignored.
   - The warp still runs from `placement`, and the report says the task was killed.
   - Pinned in Tasks 8 and 11 (stub test with a failing register).
3. **An H&E coarser than the mIF** (e.g. 0.5 µm H&E, 0.325 µm mIF).
   - Expected: N = 1, `he` on the mIF grid, an `Identity`-equivalent scale.
   - The mIF is never resampled.
   - Pinned in Task 2.
4. **Backsub on.**
   - Backsub drops and renumbers channels, so the per-core image's last-cycle DNA index comes from
     the effective marker sheet.
   - The slide-level placement uses the original sheet.
   - Pinned in Task 7.
5. **Samplesheet mistakes.**
   - Each of these stops at startup with a message naming the sample:
     - two `HE` rows for a sample;
     - an `HE` row whose sample has no `IF` rows;
     - an `HE` row while `use_he` is false;
     - `use_he` with no `HE` row.
   - A multi-scene file stops in `HE_DESCRIBE` with the scene count.
   - Pinned in Tasks 1 and 4.

---

## Phase 0: spikes (cluster, user-submitted)

The plan **stops after Task 0** until the user has the results and decides. Spikes use Levente's
conda environments on the cluster, so they wait for no image. Scripts go in `tools/he_spikes/`
and are deleted in Task 13.

### Task 0: Three spikes

**Files:**

- Create: `tools/he_spikes/README.md`: what each spike answers, the commands, what to report.
- Create: `tools/he_spikes/spike1_czi.sbatch` and `tools/he_spikes/compare_czi.py`.
- Create: `tools/he_spikes/spike2_core_boxes.py` and `tools/he_spikes/spike2.sbatch`.
- Create: `tools/he_spikes/spike3_micro/micro_off.yml` and `micro_on.yml` (Levente configs).

- [ ] **Step 1: Spike 1 (CZI conversion).**
  - `spike1_czi.sbatch` takes one `.czi`. It runs:
    - `showinf -nopix -omexml`;
    - `bioformats2raw` then `raw2ometiff --rgb`, using the nf-core modules' containers through
      `apptainer exec` from `$NXF_SINGULARITY_CACHEDIR`;
    - Levente's `prepare.py` conversion of the same file.
  - `compare_czi.py A.ome.tif B.ome.tif --out DIR` writes:
    - `compare.json`: shape, pixel size, series count, and the fraction of pixels that differ;
    - 4 seam crops at 100%, side by side, as PNG.
  - Report: compression, pixel type, scenes, whether ZEN wrote stitched positions, and the
    differing-pixel fraction.
- [ ] **Step 2: Spike 2 (cheaper path).** On one TMA slide with H&E:
  - Run Levente's `place.py` (`placement: search`) with the Ashlar slide image (last-cycle DNA) as
    reference and the H&E as moving.
  - `spike2_core_boxes.py` maps each Coreograph core box (Task 7's function, written here first)
    through `placement.json`.
  - It writes a contact sheet: each mIF core next to its mapped H&E crop with a 500 µm margin.
  - Pass: every core's tissue lies inside its crop.
- [ ] **Step 3: Spike 3 (micro).** Two Levente runs on one core with validation landmarks drawn
      by the user: `micro_um` unset, and `micro_um: 0.5`. Report `qc/summary.csv` manual landmark
      errors per stage (VALIS #253).
- [ ] **Step 4: Commit** `tools/he_spikes/`: `H&E spikes for the cluster`.
- [ ] **Step 5: GATE.** Write the sbatch commands for the user and stop. Resume with Task 1 only
      after the user records the outcomes in the spec's "Spikes" section. Possible outcomes:
  - Spike 1 favours `aicspylibczi`: Task 4 swaps the nf-core modules for a local `HE_CONVERT`
    using Levente's `convert_czi`.
  - Spike 2 fails: insert a task "dearray H&E" before Task 7, using Coreograph on inverted
    hematoxylin and matching cores by nearest mapped centroid.
  - Spike 3 sets the default of `he_micro_um` (Task 1).

## Phase 1: build

### Task 1: Samplesheet column, params and validation

**Files:**

- Modify: `assets/schema_input_cycle.json`: add `IF_or_HE` (enum `IF`, `HE`, optional, `meta: "modality"`).
  `HE` rows need no `cycle_number`, `marker_sheet`, `dfp` or `ffp`: use an `if`/`then`/`else` on
  `IF_or_HE`. If nf-schema's `samplesheetToList` does not honour it, drop the conditional,
  relax `required` to `["sample", "image_tiles"]` and enforce the rest in Groovy.
- Modify: `subworkflows/local/utils_nfcore_histo_pipeline/main.nf`.
- Modify: `nextflow_schema.json`, `nextflow.config`.
- Test: `tests/validate_he_rows.nf.test` (function tests, like `validate_cycle_numbers.nf.test`).

**Interfaces:**

- Produces:
  - `PIPELINE_INITIALISATION.out.he`: channel `[ [id: sample], path(he_image) ]`, empty unless
    `use_he`.
  - `ch_samplesheet` rows of `IF` samples with `modality` removed from meta, so their meta and
    task hashes are unchanged.
  - Params:
    - `use_he` (boolean, false);
    - `he_micro_um` (number or null, null = no micro; default set by spike 3);
    - `he_margin_um` (number, 500).
- Produces: `validateHeRows(rows)`, which runs before `validateCycleNumbers`. That function and
  `validateIlluminationColumns` / `validateMarkerSheetColumn` now receive `IF` rows only.

- [ ] **Step 1: Write failing tests** in `tests/validate_he_rows.nf.test`:
  - two `HE` rows for `s1` → error containing `"Sample 's1': at most one HE row"`;
  - an `HE` row for `s2` with no `IF` row → `"Sample 's2': an HE row needs the sample's IF cycles"`;
  - an `HE` row with `use_he` false → `"HE rows need use_he"`;
  - `use_he` with no `HE` row → `"use_he is set but no samplesheet row has IF_or_HE = HE"`;
  - `use_he` without `use_preprocessing` → `"use_he requires use_preprocessing"`;
  - an empty `IF_or_HE` counts as `IF`.
- [ ] **Step 2: Run** `nf-test test tests/validate_he_rows.nf.test`. Expected: FAIL.
- [ ] **Step 3: Implement** the split in `PIPELINE_INITIALISATION`:
  - `cycle_rows` → `if_rows` + `he_rows`;
  - `validateHeRows(rows, params)`;
  - the `use_preprocessing` check in `validateParams`;
  - schema and config entries for the three params.
- [ ] **Step 4: Run** the new test, then `nf-test test tests/validate_*.nf.test tests/default.nf.test`.
      Expected: PASS; existing tests unchanged.
- [ ] **Step 5: Commit**: `Samplesheet IF_or_HE column and use_he params`.

### Task 2: Frame library: N rule, pixel convention, point maps

**Files:**

- Create: `bin/he_frames.py`, adapted from Levente's `pointmap.py` and `images.py`.
- Test: `tests/unit/test_he_frames.py`.

**Interfaces (produces; used by Tasks 6–10):**

- `oversample(mif_um: float, he_um: float) -> int`.
- `fine_to_mif_index(j: np.ndarray, n: int) -> np.ndarray`, returning `(j + 0.5) / n - 0.5`.
- `class PointMap` with the same API as Levente's (`load`, `save`, `__call__`, `nodes`),
  `xy` in µm, `node_um`, `origin_um`, `source`, `target`.
- `affine_apply(matrix: np.ndarray, xy: np.ndarray) -> np.ndarray`.
- `choose_map(maps_dir: Path, a: str, b: str) -> tuple[str, Callable]`. It tries
  `micro`, `nonrigid`, `rigid`, `placement` in that order, and raises `FileNotFoundError`
  only if none exists.

- [ ] **Step 1: Write failing tests:**
  - `test_oversample`:
    - `(0.325, 0.22) == 2`;
    - `(0.325, 0.5) == 1`;
    - `(0.325, 0.325) == 1`;
    - `(0.325, 0.11) == 3`;
    - `(0.65, 0.2166) == 4`: floating error, 0.65/3 = 0.21667 > 0.2166.
  - `test_fine_to_mif_index`:
    - N = 2: fine pixels 0, 1 → mIF −0.25, 0.25;
    - N = 1: identity.
  - `test_pointmap_roundtrip`:
    - save then load: equal;
    - an affine-built map reproduces `affine_apply` at random points within 1e-4 µm;
    - outside the grid: NaN.
  - `test_choose_map_falls_back`: with only `placement/A_to_B.json` present, returns
    `("placement", f)`; with `nonrigid` and `rigid` present, returns `"nonrigid"`.
- [ ] **Step 2: Run** `pytest tests/unit/test_he_frames.py -v`. Expected: FAIL (no module).
- [ ] **Step 3: Implement** `bin/he_frames.py`. numpy and scipy only, so it imports in both the
      VALIS and the sopa images.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit**: `H&E frame library: N rule and point maps`.

### Task 3: VALIS image

**Files:**

- Create: `tools/containers/valis/Dockerfile`, `README.md`, `check_image.py`.

**Interfaces:**

- Produces: the local image `docker.io/josenimo/valis:1.2.0-1`, with:
  - Python 3.11;
  - the pins of Levente's `envs/valis.yml` (CPU torch);
  - `bioformats_package.jar` in `site-packages/valis/`;
  - `ENV VALIS_VERSION=1.2.0`.

- [ ] **Step 1: Write the Dockerfile.**
  - Base `mambaorg/micromamba` with the conda part of `envs/valis.yml`, then its pip part.
  - Download the Bio-Formats jar at build time into the `valis` package directory.
- [ ] **Step 2: Write `check_image.py`.** It:
  - imports valis;
  - installs Levente's fixes;
  - calls `valis.slide_io.init_jvm()`;
  - registers two 512 px synthetic RGB/grey images (rigid only).
- [ ] **Step 3: Build and check offline.**
  - Build: `docker buildx build --platform linux/amd64 -t docker.io/josenimo/valis:1.2.0-1 tools/containers/valis`.
  - Check: `docker run --rm --network none --platform linux/amd64 … python /opt/check_image.py`.
  - Expected: `ok`, and no download in the log.
  - If Rosetta lacks AVX for a dependency, record it and leave the check to the cluster.
- [ ] **Step 4:** Write the push and `.sif` commands in the README for the user. Do not wait.
- [ ] **Step 5: Commit**: `VALIS image with bundled Bio-Formats`.

### Task 4: Convert and describe the H&E

**Files:**

- Install: `nf-core modules install bftools/showinf bioformats2raw raw2ometiff`. Commit
  `modules.json`.
- Create: `modules/local/he_describe/{main.nf,environment.yml,meta.yml}` and `bin/he_describe.py`
  (valis image).
- Modify: `conf/modules.config`:
  - `RAW2OMETIFF` `ext.args = '--rgb'`;
  - publish the OME-TIFF to `${outdir}/he/${meta.id}.ome.tif`;
  - publish showinf's XML beside it.
- Test: `tests/unit/test_he_describe.py`.

**Interfaces:**

- Produces: `HE_DESCRIBE` input `[meta, ome_tif, showinf_xml]`; output
  `[meta, ome_tif, path("he_frame.json")]`. The JSON holds:
  - `um_per_px`, `width_px`, `height_px`;
  - `series` (must be 1);
  - `pixel_type`, `compression` (from the showinf XML);
  - `levels`: a list of `[width, height]`.

- [ ] **Step 1: Write failing tests.**
  - `test_describe_rgb_pyramid`: a tifffile-written 2-level RGB OME-TIFF with
    `PhysicalSizeX=0.22` → `um_per_px == 0.22` and 2 levels.
  - `test_refuses_two_series`: two series → `SystemExit` whose message contains
    `"has 2 scenes; only single-scene .czi files are supported"`.
  - `test_refuses_missing_pixel_size`.
  - `test_refuses_non_rgb`: CYX uint16.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `bin/he_describe.py`, adapted from Levente's `describe_tiff`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Convert and describe the H&E`.

### Task 5: GrandQC

**Files:**

- Create: `tools/containers/grandqc/{Dockerfile,README.md}`.
  - GrandQC at a pinned commit.
  - Pinned `torch` and `segmentation_models_pytorch` that load its pickled checkpoints.
  - The tissue model and the MPP 1.5 artefact model from Zenodo 14041538 / 14507273.
  - `ENV GRANDQC_COMMIT`.
- Create: `bin/he_qc.py`, `modules/local/he_qc/{main.nf,environment.yml,meta.yml}`.
- Test: `tests/unit/test_he_qc.py`.

**Interfaces:**

- Produces: `HE_QC` input `[meta, ome_tif, he_frame_json]`; output `[meta, path("he_qc")]`, a
  directory with:
  - `he_qc.json`: `level_used`, `level_um`, `model_mpp`, `tissue_fraction`, and per class
    `{name, area_percent_of_tissue}`;
  - `mask.png` (class index);
  - `overlay.jpg`.
- `bin/he_qc.py` functions:
  - `pick_level(levels_um: list[float], target_um: float) -> int`;
  - `class_areas(mask: np.ndarray, tissue: np.ndarray, classes: dict[int, str]) -> list[dict]`.

- [ ] **Step 1: Write failing tests.**
  - `test_pick_level`: for `[0.22, 0.44, 0.88, 1.76]` and target 1.5, return 3, the nearest
    level; with no level at or coarser than the target, return the coarsest.
  - `test_class_areas`: a 10×10 tissue, 20 px fold, 5 px pen → 20.0 and 5.0 percent.
  - The model call is not unit-tested; it is checked in the image.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Read the level nearest `model_mpp` and resize to exactly `model_mpp`.
  - Run tissue, then artefacts, on CPU, in GrandQC's 512 px patches.
  - Never use `cuda` or the hard-coded `mpp = 0.2425` of its OME-TIFF script.
- [ ] **Step 4: Run** the tests. Build the image and run `he_qc.py` on a 2000 px crop with
      `--network none`. Expected: PASS, and an overlay is written.
- [ ] **Step 5: Commit**: `GrandQC H&E QC`.

### Task 6: Coarse placement, slide level

**Files:**

- Create: `bin/he_place.py`, adapted from Levente's `place.py` `search` path (density, search,
  peak, describe), unattended.
- Create: `modules/local/he_place/{main.nf,environment.yml,meta.yml}` (valis image).
- Test: `tests/unit/test_he_place.py`.

**Interfaces:**

- Consumes: `he_frames.affine_apply`.
- Produces: `HE_PLACE` input `[meta, mif_slide_tif, dna_index, mif_um, he_ome_tif, he_frame_json]`.
  Output `[meta, path("placement.json"), path("placement.jpg")]`. `placement.json` holds:
  - `reference_um_to_moving_um` (3×3);
  - `gap`;
  - `ambiguous` (`gap < 0.1`);
  - `method: "search"`.
- Ambiguity never stops: it is recorded for the report.

- [ ] **Step 1: Write failing tests.**
  - `test_search_recovers_transform`: blobs on a 1500 µm canvas; the moving image is that canvas
    rotated 90°, mirrored and shifted 300 µm, at a different pixel size. Expect the recovered
    matrix to map 10 random points within 16 µm.
  - `test_ambiguous_flag`: a uniform image → `ambiguous: true` and no exception.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The mIF side reads channel `dna_index` only. Keep Levente's constants
      (16 then 8 µm, `FINE_SEARCH_UM = 250`).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Coarse mIF-to-H&E placement`.

### Task 7: Core boxes and H&E crops

**Files:**

- Modify: `subworkflows/local/preprocess_images/main.nf`. New emits:
  - `stitched`: Ashlar's slide image `[meta(id: slide), tif]`;
  - `centroids`: Coreograph `[meta(id: slide), txt]`, empty without dearray.
- Modify: `subworkflows/local/utils_nfcore_histo_pipeline/main.nf`. Add `lastDnaChannel(rows)`:
  the image index (by sorted `channel_number`) of the `dna` row with the highest `cycle_number`.
- Create: `bin/he_crop.py`, `modules/local/he_crop/{main.nf,environment.yml,meta.yml}` (valis image).
- Test: `tests/unit/test_he_crop.py`, `tests/last_dna_channel.nf.test`.

**Interfaces:**

- Produces: `HE_CROP` input
  `[meta(core), mif_core_tif, mif_slide_shape, centroids_txt_or_[], placement_json, he_ome_tif, he_frame_json, margin_um]`.
  Output `[meta, path("he_crop.ome.tif"), path("crop.json")]`. `crop.json` holds:
  - `core_box_slide_px` (`[x, y, w, h]`);
  - `he_origin_px`, `he_size_px`;
  - `mif_core_to_he_crop_um` (3×3: placement composed with the core offset and the crop origin).
- Core box: Coreograph's centroid for this core (row from the core number), plus the core
  image's shape. Whole slide (no centroids): the whole slide.
- Produces: `lastDnaChannel(rows) -> Integer`.

- [ ] **Step 1: Write failing tests.**
  - `test_core_box_matches_pixels`: a synthetic slide; cut a core at a known box as Coreograph
    does. `core_box()` returns that box, and the slide pixels in it equal the core image.
  - `test_crop_margin`: an identity placement and a 500 µm margin → a crop of the core box plus
    500 µm per side, clipped to the H&E bounds, with `he_origin_px` recorded.
  - `last_dna_channel.nf.test`: for dna rows in cycles 1 and 7 → the cycle-7 index. After
    backsub's sheet (a channel removed before it) → that index minus one. Pins Review Focus 4.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The crop is an integer-pixel window, not resampled.
  - The H&E is read with tifffile at level 0.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Core boxes, last-cycle DNA and H&E crops`.

### Task 8: VALIS registration per core

**Files:**

- Create:
  - `bin/he_register.py`, adapted from Levente's `register.py`;
  - `bin/he_valis_fixes.py`, Levente's `valis_fixes.py` verbatim plus the header;
  - `modules/local/he_register/{main.nf,environment.yml,meta.yml}`.
- Test: `tests/unit/test_he_register.py`.

**Interfaces:**

- Produces: `HE_REGISTER` input `[meta, mif_core_tif, dna_index, mif_um, he_crop_tif, crop_json, micro_um]`.
  Output `[meta, path("registration")]`, a directory with:
  - `maps/rigid/mif_to_he.json` and `he_to_mif.json`;
  - `maps/{nonrigid,micro}/{mif_to_he,he_to_mif}.npz`;
  - `maps/placement/mif_to_he.json`, always written first from `crop.json`;
  - `registration.json`:
    - `status`: `ok` | `failed`;
    - `error` (the message when failed);
    - `stages` written;
    - `minutes`, `peak_mem_gb`;
    - `valis_version`, `micro_um`.
- Behaviour: any exception after the placement map is written ends the task with exit 0 and
  `status: failed`. Maps are in µm of each image; `he` µm includes the crop origin.
- `main.nf`:
  - `label 'process_high'`;
  - `errorStrategy { task.exitStatus in [137, 140] && task.attempt == 1 ? 'retry' : 'ignore' }`;
  - memory doubles on retry.

- [ ] **Step 1: Write failing tests** (run inside the valis image; skipped when `valis` is not
      importable):
  - `test_register_synthetic`: an RGB H&E-like image and its DNA-like grey version, shifted
    20 µm. Expect `status == "ok"`, the `rigid` and `nonrigid` maps present, and the `mif_to_he`
    map moving 10 random points to within 2 µm of the truth.
  - `test_failure_is_recorded`: a blank H&E crop → `status == "failed"`, exit code 0, only
    `placement` maps.
- [ ] **Step 2: Run** in the image:
      `docker run --rm -v $PWD:/w -w /w docker.io/josenimo/valis:1.2.0-1 pytest tests/unit/test_he_register.py -v`.
      Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Seed the rigid stage with `given_rigid` from the placement.
  - Micro only when `micro_um` is set.
  - Export maps with `bilinear_points()`.
  - The inverse by `invert` (Levente's default).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `VALIS registration per core with fallback`.

### Task 9: Registration QC

**Files:**

- Create: `bin/he_registration_qc.py`, adapted from Levente's `qc.py` and `landmarks.py`, without
  the manual landmarks.
- Create: `modules/local/he_registration_qc/{main.nf,environment.yml,meta.yml}` (valis image).
- Create: `tools/he_landmark_error.py`: user-drawn QuPath landmarks against published maps, run
  by hand. _Plan call: validation landmarks stay outside the pipeline._
- Test: `tests/unit/test_he_registration_qc.py`.

**Interfaces:**

- Produces: `HE_REGISTRATION_QC` input `[meta, registration_dir, mif_core_tif, dna_index, he_crop_tif]`.
  Output `[meta, path("registration_qc")]`. `summary.json` holds:
  - `stage_used`;
  - `status`;
  - `auto_landmark_median_um` per stage;
  - `folded_tissue_percent`;
  - `round_trip_p95_um`.
    Also `overview.jpg` and `crops.jpg`.

- [ ] **Step 1: Write failing tests.**
  - `test_folds_zero_for_affine`: an affine map → `folded_tissue_percent == 0`.
  - `test_round_trip_exact_for_affine`: p95 < 0.01 µm.
  - `test_placement_only_summary`: a directory with only `placement` → `stage_used == "placement"`,
    and per-stage metrics only for `placement`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Registration QC`.

### Task 10: Warp onto the N× mIF grid

**Files:**

- Create: `bin/he_warp.py`, adapted from Levente's `to_spatialdata.py` (`pull_tile`, `pull`).
- Create: `modules/local/he_warp/{main.nf,environment.yml,meta.yml}` (sopa image).
- Test: `tests/unit/test_he_warp.py`.

**Interfaces:**

- Consumes: `he_frames.oversample`, `fine_to_mif_index`, `choose_map`.
- Produces: `HE_WARP` input `[meta, mif_core_tif, mif_um, he_crop_tif, he_frame_json, crop_json, registration_dir_or_[]]`.
  Output:
  - `[meta, path("${meta.id}_he.zarr")]`: a store with one image element `he`, as pinned in
    Global Constraints;
  - `[meta, path("he_warp.json")]`: `stage_used`, `n`, `output_um`, `shape`.
- Without a registration directory (task ignored), it uses `crop.json`'s placement and records
  `stage_used: "placement"`, `registration: "killed"`.

- [ ] **Step 1: Write failing tests.**
  - `test_checkerboard_block_mean`: identity map, H&E pixel size = mIF/2, an H&E checkerboard
    at H&E pixels. Expect:
    - N == 2;
    - `he` shape `(3, 2H, 2W)`;
    - the N×N block mean equals the H&E downsampled to mIF pixels within 1 grey level;
    - pyramid level 1 equals that block mean.
  - `test_transform_is_scale`: `get_transformation(sdata["he"])` is `Scale([0.5, 0.5])` on `y, x`.
  - `test_outside_is_white`: a map pointing off the H&E → all 255.
  - `test_no_registration_uses_placement`.
  - `test_n1_when_he_coarser`: pins Review Focus 3.
- [ ] **Step 2: Run** in the sopa image. Expected: FAIL.
- [ ] **Step 3: Implement.** Tiles of 2048 px, in worker processes.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit**: `Warp H&E onto the N× mIF grid`.

### Task 11: Subworkflow, join before QC, wiring

**Files:**

- Create: `subworkflows/local/he_registration/main.nf`, `meta.yml`.
- Create: `bin/add_he.py`, `modules/local/add_he/{main.nf,environment.yml,meta.yml}` (sopa image).
  It copies element `he` with its transformation into the store, in place, as `WRITE_FEATURES`
  does.
- Modify: `workflows/histo.nf`. With `use_he`:
  - `ch_featured.join(HE_REGISTRATION.out.warped)` → `ADD_HE` → the channel QC and the merge read;
  - without `use_he`, the existing channels are untouched.
- Modify: `conf/modules.config` (publishing), `conf/slurm.config` (`HE_REGISTER` resources:
  Levente measured 8 CPUs, 256 GB, up to 24 h per whole slide).
- Test: `tests/he.nf.test` (stub), `tests/unit/test_add_he.py`, `tests/unit/test_merge_spatialdata.py`
  (extend).

**Interfaces:**

- Consumes: Tasks 1, 4–10 module interfaces; `PREPROCESS_IMAGES.out.{stitched,centroids,images,markers}`.
- Produces: `HE_REGISTRATION` emits:
  - `warped` `[meta(sample keys), zarr]`;
  - `qc` `[meta, he_qc_dir, registration_qc_dir_or_[], he_warp_json]`;
  - `versions`.
- `meta` is joined on `addSampleKeys(meta)`, as in `histo.nf`.
- Publishing:
  - `${outdir}/he/` (native OME-TIFF, GrandQC);
  - `${outdir}/registration/${meta.id}/` (maps, `registration.json`, QC).

- [ ] **Step 1: Write failing tests.**
  - `tests/he.nf.test`, stub runs:
    - (a) whole slide with `use_he` → succeeds, and `ADD_HE` ran once;
    - (b) TMA with 2 cores → `HE_REGISTER` ×2, `ADD_HE` ×2, `MERGE_SPATIALDATA` ×1;
    - (c) `use_he` false → no H&E process ran; the process list equals today's;
    - (d) a stub `HE_REGISTER` exiting 137 twice → the run succeeds, and `HE_WARP` ran for that
      core.
  - `test_add_he`: after adding, the store has `he` with `Scale([1/N, 1/N])`, and the mIF image
    is untouched.
  - `test_merge_keeps_he_scale`: merging two cores keeps `core001__he` with its `Scale`.
- [ ] **Step 2: Run** `nf-test test tests/he.nf.test` and the pytest files. Expected: FAIL.
- [ ] **Step 3: Implement** the wiring. Comment the channel shapes at each operator. Briefly
      explain `join(remainder: true)` where the ignored register leaves a gap.
- [ ] **Step 4: Run** `nf-test test tests/he.nf.test tests/tma.nf.test tests/default.nf.test`,
      then `nf-core pipelines lint`. Expected: PASS.
- [ ] **Step 5:** Render the metro map (`docs/CONTRIBUTING.md#metro-map`) and ask the user to
      look at it.
- [ ] **Step 6: Commit**: `Wire H&E track and join before QC`.

### Task 12: H&E section in the reports

**Files:**

- Modify:
  - `modules/local/qc_report/main.nf`: an optional `path(he_dir)` input, `--he` when present;
  - `subworkflows/local/qc/main.nf`: take `ch_he` and join it by `meta.id` with
    `remainder: true`, as the registration directory is joined;
  - `bin/qc_report.py`: `he_section(he: dict | None) -> str`;
  - `bin/merge_report.py`: a per-core H&E table at slide level.
- Test: `tests/unit/qc/test_he_section.py`.

**Interfaces:**

- Consumes: Task 11's `HE_REGISTRATION.out.qc`, staged as one directory per sample
  (`he_qc/`, `registration_qc/`, `he_warp.json`).
- Produces: `he_section` renders:
  - the stage used, with "placement only" shown as a warning row via `status_row`;
  - the registration status and error;
  - placement gap, with `ambiguous` flagged;
  - folded %, round-trip p95, auto-landmark median per stage;
  - the GrandQC overlay and class table;
  - overview and crop images inlined with `inline_png`.

- [ ] **Step 1: Write failing tests:**
  - `test_he_section_ok`;
  - `test_he_section_placement_only`: contains `"placement only"`;
  - `test_he_section_killed`: contains `"killed"`;
  - `test_he_section_absent`: `None` → `""`.
  - `test_merge_report_he_table`: one row per core with `stage_used`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests and `nf-test test tests/qc.nf.test tests/he.nf.test`. Expected:
      PASS.
- [ ] **Step 5: Commit**: `H&E and registration sections in QC reports`.

### Task 13: Docs, manifest, cleanup

**Files:**

- Modify:
  - `docs/usage.md`: the `IF_or_HE` column and the H&E params;
  - `docs/output.md`: `he`, `N`, the outputs, and the spec's four downstream pitfalls verbatim;
  - `docs/decisions.md`: an "H&E" section, a few lines each on why warped pixels, integer N,
    the fallback to placement, and GrandQC only;
  - `README.md`: remove "H&E is planned";
  - `ROADMAP.md`: replace "Longer term" item 5 with HistoQC, and add VALIS #253 follow-up;
  - `CHANGELOG.md`: under Unreleased;
  - `CITATIONS.md`;
  - `containers.tsv` (`tools/container_manifest.py`).
- Modify: `site/` pages for users, in plain language with a table of what `he` is.
- Delete: `tools/he_spikes/`.

- [ ] **Step 1: Write** the docs.
- [ ] **Step 2: Run** `tools/container_manifest.py --check`, `prek run --all-files`,
      `pytest tests/unit -q` and `nf-test test --tag stub`, or the CI's stub set. Expected: all pass.
- [ ] **Step 3: Commit**: `Document H&E integration`.
- [ ] **Step 4:** Write the cluster run command for the user, on the dataset they bring, with
      `use_he`. Then `tools/he_landmark_error.py` on their landmarks. Record the results in
      `docs/decisions.md`, including whether the non-rigid effect on H&E models is negligible.
