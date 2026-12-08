# TMA core regions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each TMA cell belongs to at most one core, and Coreograph's crop size adapts per slide.

**Architecture:** The sweep's watershed labels are grown into disjoint regions. The sweep
picks `--buffer` so crops hold them. A per-slide step maps each region into its core's crop, and a
per-core step writes it as sopa's `region_of_interest` before projection and patching.

**Tech Stack:** Nextflow DSL2, Python (numpy, scipy, scikit-image, tifffile, shapely,
spatialdata), sopa 2.2.9 / 2.3.0, nf-test, pytest via `uv run`.

**Spec:** `docs/superpowers/specs/2026-12-07-tma-core-regions-design.md`

## Global Constraints

- Growth cap: 0.5 D. Sweep: D = expected diameter at k (`core_px_at_k`). `CORE_REGIONS`: D =
  median detected core diameter.
- Crop cap: 2 D. Crop target: 95th percentile of grown-region extent.
- Score: `3 * count_error + diam_error + size_cv`.
- Buffer rounded **up** to 2 decimals.
- "Clipped" = the crop cuts the detected label, not just its grown margin.
- Region written in image pixels with the image's own transformations, key `region_of_interest`.
- `coreograph_args` containing `--tissue` stops the run at validation.
- No new params, no new container URIs, no launch-time network.
- Regions come from one label image, so they are disjoint by construction. This is tested in
  unit tests, not re-checked at runtime (the spec's overlap count is dropped as redundant).
- CLAUDE.md applies: short comments, small commits, stubs for every file-creating module,
  run `prek run --all-files`, `uv run pytest tests/unit`, and the relevant `nf-test` before
  calling a task done. Never run Coreograph or BaSiCPy containers on the Mac.

## Review Focus

1. A core at the slide edge: Coreograph clips its crop at 0 / image size. Origin and region
   must still line up. Test in Task 4.
2. A fragmented label (one core split into two labels by watershed): two regions, two
   "cores", never overlapping. Test in Task 1.
3. Tissue segmentation finds tissue only outside the core region: empty intersection, which
   must fail naming the core. Test in Task 6.
4. Tissue segmentation found nothing (no `region_of_interest`): write the core region
   alone, as without tissue segmentation. Test in Task 6.
5. A Coreograph version whose crop rule differs: origin reproduction must fail loudly, not
   misplace regions. Test in Task 4 (core TIFF size mismatch > 2 px exits).

---

### Task 1: Region growth library

**Files:**

- Create: `bin/core_regions.py` (library part only in this task)
- Test: `tests/unit/test_core_regions.py`

**Interfaces:**

- Produces:
  - `grow_labels(labels: np.ndarray, distance: float) -> np.ndarray`: each background
    pixel within `distance` of a label takes the nearest label. Implement with
    `scipy.ndimage.distance_transform_edt(labels == 0, return_indices=True)` (what
    `skimage.segmentation.expand_labels` does). The Coreograph image's skimage version is
    unknown.
  - `half_extents(labels: np.ndarray, grown: np.ndarray) -> np.ndarray`: per label 1..N, the
    largest distance from the **original** label's centroid to the edge of the **grown**
    region's bounding box, in pixels (max of the four sides, `max+1` for the far edges).
  - `crop_needed_px(labels, distance) -> float`: `2 * np.percentile(half_extents(...), 95)`;
    `0.0` when there are no labels.

- [ ] **Step 1: Write failing tests**
  - `test_grow_keeps_disjoint_on_tight_grid`: 3x3 discs, radius 10, spacing 1.0, 1.18 and
    1.5 D. `grow_labels(.., 10)` gives the same label set; every original pixel keeps its
    label; each region contains its own centroid.
  - `test_grow_stops_at_cap`: one disc radius 10 on a 100x100 image, distance 5. The grown
    area is about π·15² (within 5%).
  - `test_split_core_stays_two_regions`: two touching half-discs with labels 1 and 2. Grown
    regions are 1 and 2 and do not intersect.
  - `test_crop_needed_px_grid`: 1.18 D grid, distance 0.5 D. The value is between 1.18 D and
    2 D.
  - `test_crop_needed_px_empty`: all-zero labels gives `0.0`.

- [ ] **Step 2: Run, expect ImportError**: `uv run pytest tests/unit/test_core_regions.py -q`
- [ ] **Step 3: Implement the three functions**
- [ ] **Step 4: Run, expect pass**
- [ ] **Step 5: Commit** `core_regions: grow labels into disjoint regions`

### Task 2: Detect reports blob radius and needed crop

**Files:**

- Modify: `bin/coreograph_detect.py` (`detect_labels`, `core_metrics`, `main`)
- Test: `tests/unit/test_coreograph_detect.py`

**Interfaces:**

- Consumes: `core_regions.grow_labels`, `core_regions.crop_needed_px`
- Produces: `metrics.json` gains `blob_radius_px` (`sqrt(maxArea/pi)` at k, `None` when
  there are no cores) and `crop_needed_px` (k px, growth `0.5 * core_px_at_k`).
  `detect_labels(...) -> tuple[np.ndarray, float, float]` returns
  `(labels, est_core_diam, blob_radius_px)`.

- [ ] **Step 1: Write failing tests**: existing `test_four_discs` style. `core_metrics`
      output has `crop_needed_px > 0` and the `blob_radius_px` passed in. The zero-core case has
      both `None`. `main`'s metrics JSON contains both keys. Update the existing `detect_labels`
      monkeypatches to return three values.
- [ ] **Step 2: Run, expect fail**
- [ ] **Step 3: Implement**: `detect_labels` returns `np.sqrt(maxArea / np.pi)` (0.0 on the
      empty path). `core_metrics` gains a `blob_radius_px: float` parameter. Keep the copied
      Coreograph block unchanged apart from the return.
- [ ] **Step 4: Run, expect pass**: `uv run pytest tests/unit/test_coreograph_detect.py -q`
- [ ] **Step 5: Commit** `coreograph_detect: report blob radius and needed crop`

### Task 3: Select weights count and computes buffer

**Files:**

- Modify: `bin/coreograph_select.py`, `modules/local/coreograph_select/main.nf` (stub)
- Create: `tests/unit/fixtures/tma1_v9/TMA1_k{3..7}_metrics.json` (copied from
  `/Volumes/RD_Coscia/Histo_dropbox/MKL/output/P06E05_TMA1_v9/preprocessing/dearray/sweep/`)
- Test: `tests/unit/test_coreograph_select.py`

**Interfaces:**

- Produces: `buffer_for(m: dict) -> float`.
  `crop = min(m["crop_needed_px"], 2 * m["core_px_at_k"])`, then
  `math.ceil(100 * crop / (1.2 * m["blob_radius_px"])) / 100`. `selection.json` becomes
  `{"downsample_factor": k, "buffer": b, "warning": ...}`. `COLUMNS` gains `buffer` and
  `crop_needed_px` after `crop_ratio`. Stub `selection.json` gains `"buffer": 2.0`.

- [ ] **Step 1: Write failing tests**
  - `test_count_error_weighted_three_times`: `score(m(6, 79, 0.0128, 0.0767, 0.4479)) ≈ 0.5631`.
  - `test_v9_picks_k6`: load the fixture JSONs and `choose(...)["k"] == 6`.
  - `test_buffer_reproduces_crop`: for crop 50 and blob radius 30,
    `round(30 * 1.2 * buffer_for(..)) >= 50`, and `buffer_for` has at most 2 decimals.
  - `test_buffer_capped_at_two_diameters`: `crop_needed_px=500`, `core_px_at_k=100`, blob
    radius 50 gives `buffer_for == ceil(100*200/60)/100`.
  - `test_selection_json_has_buffer`: `main(write_sweep(..))` writes a `buffer` key; the TSV
    header has `buffer`.
  - Update `m()` helper with `blob_radius_px` and `crop_needed_px`.
- [ ] **Step 2: Run, expect fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, expect pass**: `uv run pytest tests/unit/test_coreograph_select.py -q`
- [ ] **Step 5: Commit** `coreograph_select: weight core count, pick buffer`

### Task 4: CORE_REGIONS script and module

**Files:**

- Modify: `bin/core_regions.py` (add CLI)
- Create: `modules/local/core_regions/main.nf`, `modules/local/core_regions/meta.yml`
- Modify: `conf/modules.config` (publish to `preprocessing/dearray/regions`)
- Test: `tests/unit/test_core_regions.py`

**Interfaces:**

- Consumes: `grow_labels`. Reuse `coreograph_detect.read_downsampled` only if no pyramid
  level fits (see below).
- Produces (CLI): `core_regions.py --labels L.tif --centroids C.txt --slide S.ome.tif --cores *_core*.tif --prefix P [--channel N]`
  writes:
  - `{core_id}_region.json` per core:
    `{"core": id, "origin_yx": [y, x], "crop_hw": [h, w], "clipped": bool, "polygons": [[[x, y], ...], ...]}`.
    Polygons are in crop pixels, unclipped (Task 6 clips to the image).
  - `{P}_core_regions.json`:
    `{"scale": s, "crop_px": d, "median_diameter_px": D, "n_cores": n, "clipped": [ids]}`.
  - `{P}_core_regions.png`: overlay, longest side ≤ 1024. Background is the dearray channel
    from the smallest pyramid level at least the label image's size (header plus one small
    level read, never the full-res plane). Detected label outline in red, grown region
    outline in cyan, crop box in yellow, core number.
- Rules (copy exactly):
  - `s = 2 ** round(log2(slide_w / labels_w))`. Exit unless `abs(slide_w / s - labels_w) <= 1`.
  - Core N ↔ label N ↔ centroid row N−1 ↔ file `*_core{N:03d}.*`. Exit if the counts of
    labels, centroid rows and core files differ.
  - Exit if the label dtype is uint8 and there are more than 255 centroid rows.
  - Growth distance: `0.5 * median equivalent diameter` of the labels (k px).
  - `d = max` over core files of `max(h, w)` (header only).
    `origin = max(0, round(c - d/2))` per axis, `c` from the centroids file (full-res y, x).
  - Expected core shape is `min(origin + d, slide_dim) - origin`. Exit if any core file
    differs by more than 2 px, with a message saying Coreograph's crop rule may have changed.
  - Polygon: `skimage.measure.find_contours` on the padded grown mask at level 0.5, mapped
    to full res as `(coord + 0.5) * s - origin`, as `[x, y]`.
  - `clipped`: the original label's full-res bounding box (`bbox * s`) is not inside
    `[origin, origin + crop_hw]`. Print `WARNING {P}: cores {ids} are clipped by their crop; cells at their edges are lost` to stderr.
- Module: Coreograph image, `label 'process_single'`, topic versions tuple like
  `COREOGRAPH_SELECT`. Input `tuple val(meta), path(labels), path(centroids), path(slide), path(cores)`.
  Outputs `regions` (`*_region.json`) and `report` (png + slide json). Stub: one
  `${f%%.*}_region.json` per staged core, plus empty png and json.

- [ ] **Step 1: Write failing tests**: build a synthetic slide (`tifffile`, 2 levels, OME pixel
      size), a label image at k=2 with 4 discs (one touching the bottom-right edge), centroids
      computed like Coreograph, and core TIFFs cut with Coreograph's rule (loops from
      `UNetCoreograph.py` L1120-1136).
  - `test_origins_reproduce_coreograph` (edge core included).
  - `test_polygon_contains_label_and_excludes_neighbours`: rasterise the polygons per core.
    Each contains all its label's pixels (mapped) and no pixel of another label.
  - `test_clipped_only_when_label_cut`: buffer small enough to cut one core's margin only →
    not clipped. Smaller still → that core is clipped and the warning is on stderr.
  - `test_count_mismatch_exits`, `test_uint8_over_255_exits` (fake 256 centroid rows),
    `test_shape_mismatch_exits` (core file 5 px too wide).
  - `test_outputs_written`: per-core JSONs, slide JSON keys, PNG exists.
- [ ] **Step 2: Run, expect fail**
- [ ] **Step 3: Implement CLI and module**
- [ ] **Step 4: Run** `uv run pytest tests/unit/test_core_regions.py -q`, then `prek run --all-files` (container manifest: if `containers.tsv` check fails, regenerate with `python3 tools/container_manifest.py`).
- [ ] **Step 5: Commit** `CORE_REGIONS: map core regions into crops`

### Task 5: Replay on v9 (checkpoint, no commit)

Uses v9's KB-MB sidecars over the VPN; never reads full-res planes.

- [ ] **Step 1**: In the scratchpad, rebuild k=6 and k=7 metrics. Take `crop_needed_px` from
      the sweep coremasks via `core_regions.crop_needed_px` and `blob_radius_px = crop_ratio * core_px_at_k / 2.4`
      (inverts Coreograph's formula at buffer 2). Run `coreograph_select.choose` and `buffer_for`.
      Expect k=6, and a buffer that gives a crop of at most 2 D.
- [ ] **Step 2**: Run `core_regions.py` on k=7 (labels `TMA1_k7_coremask.tif`, `TMA1_centroids.txt`,
      the registration OME-TIFF from `preprocessing/registration/`, the 68 `TMA1_core*.ome.tif`).
      It reproduces the existing v9 crops, so origins must pass the 2 px check.
- [ ] **Step 3**: Show the user `TMA1_core_regions.png` and the clipped list. **Stop for the user's
      go-ahead** before Task 6.

### Task 6: SET_CORE_REGION script and module

**Files:**

- Create: `bin/set_core_region.py`, `modules/local/set_core_region/main.nf`, `meta.yml`
- Test: `tests/unit/test_set_core_region.py`, `tests/unit/test_set_core_region_sopa.py`

**Interfaces:**

- Consumes: `{core}_region.json` (Task 4); `virtues_stats.to_image_pixels` for an existing ROI.
- Produces: `set_core_region.py --sdata S.zarr --region R.json` writes `region_of_interest`,
  a GeoDataFrame of one (Multi)Polygon in image pixels. It carries the sole image element's
  transformations, clipped to `box(0, 0, w, h)`. If the key exists, it keeps the
  intersection with it. Add and delete the element following `bin/project_channels.py`'s
  pattern. Module: sopa image (same URIs as `SET_CHANNEL_NAMES`). Input
  `tuple val(meta), path(sdata_path), path(region)`. Output `sdata`, `versions.yml`; stub
  writes `versions.yml`.

- [ ] **Step 1: Write failing tests** (`test_set_core_region.py`, spatialdata only)
  - `test_writes_region_in_image_pixels`
  - `test_intersects_existing_roi`: an existing ROI with a scale transform (as sopa writes it)
    must be converted before intersecting.
  - `test_no_existing_roi_writes_core_region`
  - `test_empty_intersection_exits`: message names the core and says tissue segmentation
    found no tissue inside it.
  - `test_project_channels_mask_matches`: `project_channels`' ROI mask covers only the region.
- [ ] **Step 2: Write** `test_set_core_region_sopa.py` with `pytest.importorskip("sopa")`.
      Two touching discs. Write core 1's region, run `sopa.make_image_patches` and
      `StainingSegmentation` with a dummy method that records its input. Pixels outside the
      region equal the channel mean; no patch lies outside the region.
- [ ] **Step 3: Run, expect fail**
- [ ] **Step 4: Implement**
- [ ] **Step 5: Run**: `uv run pytest tests/unit/test_set_core_region.py -q`, then
      `uv run --with sopa==2.2.9 pytest tests/unit/test_set_core_region_sopa.py -q` and the same
      with `sopa[cellpose]==2.3.0`. All pass. Then `prek run --all-files`.
- [ ] **Step 6: Commit** `SET_CORE_REGION: limit a core's segmentation to its region`

### Task 7: Wiring, validation and nf-tests

**Files:**

- Modify: `subworkflows/local/preprocess_images/main.nf`, `workflows/histo.nf`,
  `conf/modules.config`, `subworkflows/local/utils_nfcore_histo_pipeline/main.nf`
- Test: `tests/tma.nf.test`, `tests/preprocess_images.nf.test`, `tests/validate_params.nf.test`

**Interfaces:**

- `PREPROCESS_IMAGES` emits `regions`: `[ val(core meta), path(region_json) ]`, keyed exactly
  like `images`.
- Labels: default path uses `COREOGRAPH_DETECT.out.labels` for the chosen k. Key both
  channels on `[meta.subMap('id'), k]`, with k parsed from `_k(\d+)_coremask` and from the
  selection. Under `coreograph_args`, use `COREOGRAPH.out.coremask`. Centroids always come
  from `COREOGRAPH.out.centroids`.
- Selection map adds `dearray_buffer: choice.buffer`. `COREOGRAPH` args use
  `--buffer ${meta.dearray_buffer}`.
- In `histo.nf`, `SET_CORE_REGION` runs on `ch_tissue_seg.join(regions)` when
  `params.use_tma_dearray`, before `PROJECT_CHANNELS`. Both sides pass through
  `addSampleKeys`. Explain in a one-line comment why it sits after tissue segmentation.
- Validation: with `use_tma_dearray`, if `coreograph_args` tokenizes to contain `--tissue`,
  error: "Coreograph --tissue mode sizes each crop separately, which core regions do not
  support. Remove --tissue from coreograph_args."

- [ ] **Step 1: Write failing nf-tests**
  - `tma.nf.test` (first test): `names("CORE_REGIONS").size() == 1`,
    `names("SET_CORE_REGION").size() == 2`.
  - New test with `use_tissue_segmentation = true`: succeeds, `SET_CORE_REGION` runs 2× after
    `TISSUE_SEGMENTATION` (2×).
  - `preprocess_images.nf.test`: the `COREOGRAPH` task's `.command.sh` contains `--buffer 2.0`
    (stub selection). The `coreograph_args` test still passes and emits 2 regions.
  - `validate_params.nf.test`: `coreograph_args = '--tissue'` fails with the message above.
- [ ] **Step 2: Run, expect fail**: `nf-test test tests/tma.nf.test tests/preprocess_images.nf.test tests/validate_params.nf.test`
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run**: the same nf-tests pass, then `nf-test test --tag stub` for everything,
      then `nf-core pipelines lint` and `prek run --all-files`.
- [ ] **Step 5: Commit** `Wire core regions into the TMA path` (split the validation into
      its own commit if it lands separately)

### Task 8: Docs, changelog, metro map

**Files:** `docs/output.md`, `docs/usage.md`, `docs/decisions.md`, `CHANGELOG.md`,
`ROADMAP.md`, `docs/pipeline_paths.mmd`, `docs/images/pipeline_paths.svg`

- [ ] **Step 1**: `output.md`: new `dearray/regions/` files, the sweep TSV's new columns,
      `tma_map` is Coreograph's refinement and not the region used. `usage.md`: buffer is
      automatic, `--tissue` unsupported. `decisions.md`: a short "TMA core regions" entry (why
      regions, not crop size alone; v9 numbers). `CHANGELOG.md` Unreleased: Fixed (double
      counting), Changed (score weights, buffer, projection/VirTues stats per core).
      `ROADMAP.md`: possible `project_channels.py` misread of sopa's tissue ROI scale.
- [ ] **Step 2**: Add `CORE_REGIONS` and `SET_CORE_REGION` stations to `pipeline_paths.mmd`;
      render with the CONTRIBUTING command. **Ask the user to look at the SVG.**
- [ ] **Step 3**: `prek run --all-files`, then commit `Docs: TMA core regions` and the metro
      map separately.

### Task 9: Cluster handoff (user submits)

- [ ] **Step 1**: Propose the `-resume` command for v9 into a new outdir (`P06E05_TMA1_v10`).
      Note: the sweep, COREOGRAPH and everything downstream re-run. Mention the quota: v10 is
      about the size of v9.
- [ ] **Step 2**: In the scratchpad, write the one-off duplicate-cell check. Read each core's
      cell centroids from the merged store, add `origin_yx` from `dearray/regions/*_region.json`,
      and count cross-core pairs within 2 µm (`scipy.spatial.cKDTree`). Run it on v10; expect 0.
      Report cells per slide v9 vs v10, matched by position.
- [ ] **Step 3**: Before release: exemplar-002 rerun. Core count unchanged; re-baseline cell
      counts in their own commit with a CHANGELOG note.
