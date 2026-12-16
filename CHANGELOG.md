# CosciaLab/histo: Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Added

- PR figures skill and helpers (`tools/pr_figures/`): captioned, downsampled figures for image-related PRs.
- Automatic size tiers (#161): each sample's resources come from its input size (its IF cycle
  files, or the pre-stitched `data_path`): `tiny` < 1 GB, `small` < 50 GB, `medium` < 200 GB,
  else `huge`; every dearrayed TMA core is `core`. The log names each sample's tier, e.g.
  `K10a: inputs 107.1 GB -> size tier medium`. An unreadable size gives `huge` and a warning.
- `tools/resource_report.py`: proposed requests per process and tier from a run's traces, for
  recalibrating `conf/sizes.config` (docs/CONTRIBUTING.md).

### Changed

- Requests are per process and tier in `conf/sizes.config`, from test19-23 traces: most core and
  `small` steps ask for far less (per-core `BACKSUB` 5 GB, was 48 under `size_small` and 96 under
  `size_medium`); unmeasured steps keep their former values. Steps of an H&E file and the reports
  have fixed values.
- `-resume` from a 4.0.0 run reruns every task once: each sample's metadata now carries its tier.
- GPU Cellpose tasks ask for 2 CPUs and 6 GB on every image size (were 1-2 CPUs and 8-16 GB).
- `maxRetries` is 2 on every tier; the third try under `size_huge` is gone.
- A TMA sweep or background subtraction whose marker sheet does not match its image stops the
  run, instead of dropping the sample.
- Docs: shapes do not open in napari-spatialdata ≤ 0.7.4 (string cell ids); workaround given (#122).
- No nf-core institutional config is fetched at launch. `custom_config_base` and
  `custom_config_version` are kept but do nothing; pass site settings with `-c` (#154).
- `HE_REGISTER` warns when it falls back to the placement, saying whether it was killed after its
  retries or exited unexpectedly (likely a bug) (#158).
- `-profile test` uses the shipped Cellpose defaults (#162).
- Nextflow >= 26.04.6 (the cluster's version) is required, up from 25.10.4. CI runs stub and
  validation tests on it, without containers; the edge-release job is dropped (#162).

### Deprecated

- `-profile size_tiny|size_small|size_medium|size_huge` are ignored, with a warning; they will be
  removed in the next minor release. Drop them from launch scripts.

### Removed

- `tests/stub_bin` and the `laptop` profile's `beforeScript` (#162).

### Fixed

- QC cycle ratio: `first_cycle`/`last_cycle` name the compared nuclear channels' cycles, not the
  sheet's first and last (#155).
- QC channel histograms are named by the image's channels, not the table's; a table with a
  different channel count no longer crashes QC (#155).
- QC histograms of a range below 512 values (e.g. uint8 or very dim images) no longer over-count;
  they get one bin per value (#155).
- On a whole slide with tissue segmentation, the projection took its percentiles from a
  top-left corner of the image: `region_of_interest` is now read at its own scale. TMA cores
  were unaffected (#156).
- `he_register.py` no longer records running out of memory as a failed registration (exit 0): it
  exits 137, so `HE_REGISTER` is retried with more memory (#158).
- `PROJECT_CHANNELS` removes the old projection by path before reading the store, so a retry after a
  kill mid-write no longer fails on the half-written element (#158).
- TMA dearray with an all-digit slide id (e.g. `12`): Coreograph wrote core 12 through the staged
  symlink over Ashlar's stitched image, or, with fewer cores, the slide went downstream as a
  phantom core. Its input is now staged under `input/` (#159).
- TMA merge holds one core in memory, not every written core (#157).

## v4.0.0 - [2026-12-15]

### Added

- `preprocessing/dearray/regions/`: each TMA core's region (`{core}_region.json`, with
  `other_cores_in_crop`), a per-slide summary (`{slide}_core_regions.json`, with
  `with_other_cores`) and an overlay (`{slide}_core_regions.png`).
- `use_he`: registers a same-section H&E to the mIF and adds it to each store as image `he`, on
  the mIF pixel grid at N× resolution. The H&E is one more samplesheet row, `IF_or_HE` = `HE`;
  every sample needs one. Converted with Bio-Formats (single-scene `.czi`), QC'd with GrandQC,
  placed on the whole slide, then registered per core (or once for a whole slide) with VALIS (the
  lab's fork, 1.2.2): the DNA against the H&E's hematoxylin, on 1000 px (rigid) and 4000 px
  (non-rigid) images, plus micro registration on a whole slide only. A failed registration keeps
  the stages it finished; a killed one falls back to the placement; neither stops the run.
  `he_margin_um` sets the crop margin. Needs `use_preprocessing` and `pixel_size`. Stage the VALIS,
  GrandQC and Bio-Formats images first.
- H&E tabs in the QC report and a per-core table in the slide report. Native H&E, GrandQC and
  registration maps and QC are published to `he/` and `registration/`.
- `tools/he_landmark_error.py`: registration error at QuPath landmarks, run by hand.
- `skills/histo-params/SKILL.md`: a guide any AI assistant reads to help write or check `params.yml` and the sheets.
- `patches_per_task` (default 32): patches one segmentation task segments, with the model loaded once.
- QC reports in tabs, one per step: Overview, Preprocessing, Dearray, Background, Segmentation,
  H&E, Features. On a TMA the slide report links each core's report and back. New in them:
  BaSiC profiles, the Coreograph sweep and choice, each core's crop (clipped, or holding another
  core's centre), background subtraction before and after (pictures and per cell), the whole
  image with the segmented region, the projection in the crops, the H&E placement, and a
  warning when registration found no automatic landmark.
- `_qc.json` gains `backsub_cells` (each subtracted channel's mean before and after in up to
  10,000 cells), `before.removed` and, on a TMA core, `region`. `qc_images.json` gains
  `overview`, `backsub` and `projection`.

### Changed

- The TMA sweep score weighs core count three times: `3 × count_error + diam_error + size_cv`.
  The chosen factor can change.
- Coreograph's `--buffer` is chosen per slide so crops hold each core's region, up to two core
  diameters. The sweep TSV gains `buffer` and `crop_needed_px`; `selection.json` gains `buffer`.
- On a TMA, projection percentiles and VirTues tissue statistics come from the core's region only.
- `mdc` profile: with `-with-tower`, a lost Seqera Platform connection aborts the run after ~1 h
  of retries, not ~5 s.
- `coreograph_args` with `--tissue` is rejected.
- SLURM `submitRateLimit` is 50 per minute (was 10), so many short tasks, such as a TMA's per-core
  segmentation, are not throttled.
- `maxRetries` is 2 (3 under `size_huge`), so a task killed for resources may run a third time.
- Segmentation runs 32 patches per task, not one: a TMA core is one task per method and target.
  `patches_per_task: 1` restores one task per patch.
- Segmentation task time grows with the batch and, above 2000 px, with patch area. A params file
  with a large `patch_width_pixel` should drop it or lower `patches_per_task`: at 5000 px a
  32-patch CPU task asks for 51 h.
- `-resume` from an earlier TMA run stops at `COREOGRAPH_SELECT` ("sweep metrics predate this
  pipeline version"): run without `-resume`.
- `SEGMENT_PATCH_*` processes are `SEGMENT_PATCHES_*`; custom configs selecting the old names no longer
  apply, and `-resume` from an earlier run segments again.
- Ashlar 1.22.2 (`josenimo/ashlar`) uses all the task's CPUs (`--jobs ${task.cpus}`); output is
  identical to 1.22.1. It writes a fixed OME UUID itself, so the module no longer runs `sed` over
  the whole mosaic. `-resume` from an earlier run stitches again.
- QC pairs channels before and after background subtraction by `marker_name`, so channels
  removed by backsub no longer break the comparison; `before.matched_by` is `"name"` when the
  original marker sheet is staged, else `"position"` as before.
- An optional QC section that fails (per-cell background, overview, before and after images,
  projection) is recorded as `{"error": ...}` and shown as a warning (per-cell background: a note
  in the Background tab, and the slide report names the core); a report tab that fails
  shows its error in place. Neither fails the run.
- The projection appears only in Cellpose QC reports.
- QC report images are JPEG, and a report over 20 MB has its images shrunk to aim below it, with a
  note. Files in
  `qc_images/` are JPEG, not PNG.

### Removed

- Leiden clustering, the cluster tree and representative cells from the QC report: the clusters
  were not reproducible between seeds. Scanpy and igraph are no longer called.

### Fixed

- One sbatch timeout no longer stops the run: the task is retried in a fresh work dir.
- TMA cells were counted twice when a crop held parts of neighbouring cores (every crop on
  `P06E05_TMA1`). Each core is now segmented only within its own region (`region_of_interest`).
- A patch clipped to a sliver narrower than `patch_overlap_pixel` is skipped (sopa's
  `min_patch_size`). A 20 px sliver crashed InstanSeg on the GPU.
- `CORE_REGIONS` failed on a small TMA where the slide edge cuts every crop. It now works out
  Coreograph's crop size from all crops, not from the largest file.

## v3.2.0 - [2026-11-27]

### Added

- `use_nimbus`: per-cell marker positivity scores from Nimbus, one `{method}_nimbus` table per
  segmentation method, tiled so memory does not grow with the image. `nimbus_channels` picks the
  markers. Provenance is published to `learned_features/`.
- `use_virtues`: 512-number VirTues embeddings per cell (`{method}_virtues`), per 128 µm tissue
  square (`virtues_niches`, `virtues_niches_table`) and per core or slide (`virtues_tissue`), tiled
  so memory does not grow with the image. Needs `use_gpu`, `use_preprocessing`,
  `use_tissue_segmentation`, `segment_cells`, `pixel_size` and a `uniprot_id` column in the marker
  sheet. `virtues_stats` reuses one statistics file. Weights (`sp32`) are CC BY-NC 4.0.
- `tools/build_sif.sbatch`: builds a SIF from a registry ref or a local `docker save` / OCI archive
  into Nextflow's cache, never replacing an image there. Logs go to the cache's `logs/`.
- `tools/segmentation_benchmark/`: scores Cellpose-SAM settings against hand-drawn outlines on
  SLURM. Results are on the site's Segmentation benchmark page.

### Changed

- Cellpose uses `cpsam_v2` (cellpose's own default); cell counts shift. `pretrained_model: cpsam`
  restores the old model.
- Cellpose defaults from a segmentation benchmark against manual outlines: `flow_threshold`
  0.6, `cellprob_threshold` -1, no CLAHE (`clip_limit` 0), no smoothing (`gaussian_sigma` 0,
  `projection_sigma` 0). Mean F1 rises from 0.53 to 0.73 on mIF crops; cell counts shift. sopa's
  old values: `flow_threshold: 2`, `cellprob_threshold: -6`, `clip_limit: 0.2`,
  `gaussian_sigma: 1`, `projection_sigma: 1`.

### Fixed

- QC's before-and-after background subtraction comparison never ran: the
  pre-subtraction image lacked the sample keys QC joins on. Broken since at least 2.0.0.

### Deprecated

- `instanseg_pixel_size` is now `pixel_size`, shared by InstanSeg and Nimbus. The old name still
  works and warns; setting both to different values is an error.

## v3.1.0 - [2026-11-07]

### Added

- Documentation website (MyST, GitHub Pages): getting started, inputs, outputs and their
  reports, tutorials on the exemplar data, one page per module, and a parameter reference
  generated from the schema. Parameter rules
  (requires, conflicts, ignored unless) are in the schema `help_text`.

### Changed

- Docs site navigation restructured: inputs, outputs by kind, tutorials on the exemplar data, one
  page per module; how-to guides dropped.
- Metro map redrawn as two lines on two rows, larger and with higher contrast.

## v3.0.0 - [2026-11-07]

### Breaking

- Table `var_names` are `{marker}_{statistic}` (`CD3_mean`), with `var` columns `marker` and
  `statistic`; 2.x had one column per marker. See [output.md](https://github.com/CosciaLab/histo/blob/dev/docs/output.md#from-2x).
- `obs['area']` is `obs['cell_area']` (`nucleus_area` in a nuclei-only run).
- `X` and the layers are float32.
- QC reads the `mean` columns, so it needs a 3.0 table.

### Added

- `quantification_statistics` (default `mean,median,std`; also `min`, `max`, `q25`, `q75`,
  `q90`) sets the statistics per marker. `mean` is required.
- Shape features in `obs` for the cell and, where linked, the nucleus: `cell_*` and `nucleus_*`
  area, perimeter, circularity, solidity, eccentricity and axis lengths, in px.
- `nc_ratio`, `nucleus_area / cell_area`.
- `uns['quantification']`: the statistics, `tile_size` and the largest read window.

### Changed

- `use_gpu` gives InstanSeg patch tasks a GPU too. InstanSeg on GPU takes at most 10 channels
  until its GPU memory is measured; more stops the run at startup.

- Segmentation, aggregation and linking run from `docker.io/josenimo/sopa:2.3.0` (was 2.2.12);
  the only change for histo is sopa's InstanSeg fix for CUDA.

## v2.0.0 - [2026-11-04]

### Breaking

- `use_tma_dearray` needs `tma_expected_cores` and `tma_core_diameter_mm`, or
  `coreograph_args` to run Coreograph exactly as given. `coreograph_args` has no default.
- Tables and shapes are per method `{m}`: `tables/table` is now `tables/{m}_table`, and
  `shapes/{m}_boundaries` is `shapes/{m}_cells`. Table rows are indexed by the shapes' cell ids
  (`{image}_{m}_{target}_{n}`), not renumbered. See [output.md](https://github.com/CosciaLab/histo/blob/dev/docs/output.md#from-1x).
- QC files carry the method: `qc/{sample}_{m}_qc.json`, `_qc_report.html`, `_qc_images/`, and
  `qc/{slide}_{m}_slide_report.html`.
- Removed parameters stop the run at startup: `use_stardist`, `stardist_model_type`,
  `stardist_channels`, `stardist_kwargs`, `prob_thresh`, `nms_thresh`, `instanseg_target`,
  `min_intensity_ratio`, `technology` and `aggregate_channels`.
- Segmentation processes are renamed (`SEGMENT_PATCH_CELLPOSE`, `SEGMENT_PATCH_INSTANSEG`,
  `RESOLVE`), so custom configs selecting the 1.x names no longer apply, and `-resume` from 1.x
  redoes segmentation.

### Added

- TMA dearray chooses Coreograph's `--downsampleFactor` per slide. Cores are detected at
  factors 3 to 7 without writing tiles, scored against `tma_expected_cores` and
  `tma_core_diameter_mm`, and Coreograph runs once with the best, on the marker sheet's first
  `dna` channel. The comparison is in `preprocessing/dearray/sweep/`.
- `use_cellpose` and `use_instanseg` together, each with its own table.
- `segment_cells` (default true) and `segment_nuclei`. With both, `LINK_COMPARTMENTS` links each
  nucleus to the cell holding at least half of it and derives the cytoplasm: shapes
  `{m}_nuclei` (with `linked_cell_id`) and `{m}_cytoplasm`, table layers `nucleus` and
  `cytoplasm`, and `obs` columns `n_nuclei`, `nucleus_id`, `nucleus_area`, `cytoplasm_area`.
- `uns['segmentation']`: the settings each segmentation was requested with.
- QC: link counts per method; `qc/{sample}_comparison.json` and `.html` when both methods
  segment cells (counts, areas, one-to-one matches, shared crops).

### Changed

- A hook lints `nextflow_schema.json` after each agent edit and at commit.
- One task writes the store, `WRITE_SEGMENTATIONS`; patch, resolve, link and aggregate tasks
  write files. Aggregation is our own copy of sopa's, with polygon holes honoured.
- `WRITE_SEGMENTATIONS` removes pipeline-named shapes and tables the run no longer produces,
  e.g. after dropping a method. See [output.md](https://github.com/CosciaLab/histo/blob/dev/docs/output.md#spatialdata-directory).
- `use_gpu` with `use_instanseg` runs InstanSeg on CPU and warns, instead of stopping.
- Cells are never dropped at aggregation. A cell covering no pixel centre has NaN intensities
  (was 0); `obs.area` and centroids are of the unexpanded cell under `expand_radius_ratio`.
- A segmentation that resolves to no cells or nuclei fails the run, naming it.
- A `cellpose_kwargs` or `instanseg_kwargs` key that a dedicated parameter sets (e.g.
  `diameter`, `channels`) fails the patch task, naming it.

### Fixed

- Cells crossing an image chunk edge were measured with a shifted mask (sopa 2.2.12), so their
  1.x intensities were wrong. Other cells are unaffected.
- Numeric parameters given on the command line (e.g. `--instanseg_pixel_size 0.65`) failed in
  InstanSeg's memory request: they arrive as Strings.

### Removed

- StarDist, its modules and image. `DROP_PROJECTION`, folded into `WRITE_SEGMENTATIONS`.

## v1.4.2 - [2026-11-02]

### Added

- A warning when an InstanSeg patch task would ask for more than 64 GB, naming a
  `patch_width_pixel` that fits.

### Changed

- `patch_width_pixel` defaults to 2000 and `patch_overlap_pixel` to 100; unset, sopa used 5000
  and 100. InstanSeg's memory grows with patch area: at 5000 its patches ran out of memory. Runs that left them
  unset now patch differently, so `-resume` redoes segmentation.
- Cellpose and InstanSeg patch tasks on CPU ask for 4 CPUs, not 1 and 2: PyTorch uses every
  thread it gets.

### Fixed

- `AGGREGATE` failed after InstanSeg with "no valid segmentation boundary": its sopa (2.2.9) does
  not look up `instanseg_boundaries`. It is now told the boundaries of the backend that ran.
- `use_gpu` with `use_instanseg` is rejected at startup. It failed in every patch task: sopa's
  InstanSeg wrapper does not move the result off the GPU.
- InstanSeg patch tasks asked for 12 GB whatever the channel count, so 37 channels ran out of
  memory twice and failed. The request now follows channel count, patch width and pixel size.

## v1.4.1 - [2026-10-31]

### Changed

- InstanSeg with `instanseg_channels` unset reads the channels from each sample's marker sheet:
  `dna` and `marker` for `instanseg_target` `cells`, `dna` only for `nuclei`. Autofluorescence,
  blank and backsub-removed channels are left out. Before, it failed in sopa, which accepts no
  channel list only for 3-channel RGB images. Without a marker sheet (`use_preprocessing: false`),
  `instanseg_channels` is now required and checked at startup.

## v1.4.0 - [2026-10-30]

### Added

- `assets/params_template_compact.yml`: every parameter on one line with its default and a
  one-sentence description, for editing. Generated from the schema by a prek hook, like
  `assets/params_template.yml`, which stays the full reference. Both explain `null` at the top.
- `qc/{sample}_projection.json`: `win_share`, the share of pixels each marker is the brightest
  in, and `dominant`, any marker brightest in over half of a channel. The log warns about it.
- `keep_projection`: with `use_projection`, keep the projected `nuclear` and `cell` image in the
  published store as `<image>_projected`.

### Changed

- **Breaking:** `use_gpu` replaces `cellpose_use_gpu` and `instanseg_device`: one GPU per Cellpose
  or InstanSeg patch task (`conf/gpu.config`); an A40 under `-profile slurm,mdc`. GPU tasks fail
  if CUDA is not usable instead of falling back to CPU. Not supported with StarDist.
- **Breaking:** `use_cellpose` runs Cellpose-SAM (`cpsam`) instead of Cellpose 3 (`cyto3`),
  from `docker.io/josenimo/sopa:2.2.12` with the weights baked in. `cellpose_diameter` and
  `cellpose_model_type` are removed; configs that set them fail. Slower per patch on CPU.
- QC reads the image named by the store's `cell_segmentation_image` attribute instead of
  requiring exactly one image element.

### Fixed

- `PROJECT_CHANNELS` published a full copy of each sample's store to `qc/{sample}.zarr`; only
  the projection PNG and JSON are published now.

## v1.3.0 - [2026-10-29]

### Added

- Channel projection for 2-channel Cellpose, `use_projection`: a nuclear and a cell channel built
  from the marker sheet, which gains an optional `segmentation` column. Publishes
  `qc/{sample}_projection.png` and `.json`. Parameters `projection_method`,
  `projection_low_percentile`, `projection_high_percentile` and `projection_sigma`.
- `use_instanseg`: InstanSeg as a tiled segmentation backend, mirroring Cellpose. Requires
  `instanseg_pixel_size`. Runs from `docker.io/josenimo/sopa:2.2.12` (sopa 2.2.12, InstanSeg
  0.1.2, cellpose 4.2.1.1; weights baked in).
- `assets/params_template.yml`: every parameter with its description and default, for
  `-params-file`. Generated from the schema by a prek hook.

### Changed

- The repository moved to `CosciaLab/histo`. Run `nextflow run CosciaLab/histo`; an old
  `~/.nextflow/assets/josenimo/histo` clone is no longer updated.
- Docs consolidated: testing, containers and the metro map now live in `docs/CONTRIBUTING.md`,
  image staging in `docs/usage.md`, the pipeline paths in `docs/output.md`; the README is the
  docs index. Images run on Apple Silicon only in part; see CONTRIBUTING.

### Fixed

- `QC_IMAGES` draws the boundaries of whichever backend ran; it failed with StarDist (and
  InstanSeg) by assuming Cellpose's.

## v1.2.0 - [2026-10-21]

### Added

- `preprocessing_only`: stop after preprocessing and keep the stitched images (with `use_qc`,
  also Ashlar's QC). Requires `use_preprocessing`; no segmentation backend is needed.
- `mdc` profile: with `slurm`, requests nodes with Ceph storage (`--constraint=ceph`).
- Stitching and registration QC. Ashlar runs from `josenimo/ashlar:1.22.1` and, with
  `use_qc`, publishes `preprocessing/registration/{sample}_ashlar_qc/` (summary JSON, per-pair
  and per-tile CSVs, cycle overlays, Ashlar's PDF report, console log). The QC report, or the
  slide report on a TMA, gains a "Stitching and registration" section.

### Changed

- `-profile test` is stub-only: sopa's synthetic `toy_dataset` reader is gone.
- Ashlar 1.19.0 (BioContainers) is replaced by `josenimo/ashlar:1.22.1` (fork, branch
  `histo-qc`). Pre-stage the new image before running. Against 1.19.0 it adds rotation
  correction between cycles and per-cycle `-c -1`. Stitched images therefore differ slightly
  from 1.1.0. A QC failure never stops the mosaic.
- `expand_radius_ratio` is a number in the schema, not a string. A quoted value in a params file
  (`"0.1"`) now fails validation; drop the quotes.
- `use_qc`, `preprocessing_only` and `ashlar_args` descriptions cover the Ashlar QC output.

### Deprecated

- `technology` (now always `ome_tif`) and `aggregate_channels` (now always on) are ignored with a
  warning. They will stop the run from 2.0.

### Removed

- Fluorescence annotation (`FLUO_ANNOTATION`) and its parameters `use_fluorescence_annotation`,
  `fluorescence_cell_type_key` and `marker_cell_dict`. A params file that still sets any of them
  now stops at startup as an unknown parameter; delete those lines.
- Parameters `image_scale` (sopa has no such option) and the transcript-only `aggregate_genes`
  and `min_transcripts`. As above, a params file that still sets them stops at startup.
- Profiles `wave` and `arm64`, which pulled containers at launch; the unused `test_cellpose*`
  profiles; and the sopa instrument profiles (`hyperion_base`, `macsima_base`,
  `phenocycler_base_*`).
- Ashlar's conda environment: the fork is not on bioconda, so `-profile conda` or `mamba` cannot
  run Ashlar. Use Singularity, Apptainer or Docker.

### Fixed

- Ashlar's stage model misplaced model-placed tiles in later cycles by (stage scale − 1) × half a
  tile (13 µm on exemplar-001). Fixed in the fork.
- A sample that failed before QC no longer aborts the run with a Groovy `MissingMethodException`
  that hid the real error; QC skips it and other samples' tasks finish.

### Known broken

- QC_IMAGES with `use_stardist`: it reads `cellpose_boundaries` only. See ROADMAP, v1.3.

## v1.1.0 - [2026-10-09]

### Added

- Marker sheet `remove` is checked at startup: with backsub, at least one `dna` channel must stay
  and segmentation channels must not be removed; without backsub, `remove` warns that it is ignored.
- The run stops at startup when Ashlar's alignment channel or Coreograph's dearray channel is not
  a `dna` channel in the marker sheet. `skip_reference_dna_check` runs anyway, with a warning.

### Fixed

- `obs/slide` is the samplesheet sample, not sopa's image element name, which carried
  `_backsub` and went stale after the TMA merge. TMA cells also get `obs/core_id`.

## v1.0.0 - [2026-10-06]

First release. Both halves run end to end on real data: raw cycles through illumination
correction, stitching, optional background subtraction and TMA dearray, then segmentation,
aggregation and a QC report. Verified on mIF, TMA and WSI slides; see
[ROADMAP.md](https://github.com/CosciaLab/histo/blob/dev/ROADMAP.md) for what each run measured and what is deliberately absent.

### Compatibility

This release fixes the input contract. The samplesheet and marker sheet columns that exist
now will keep working:

- **Samplesheet** — `sample`, `cycle_number`, `image_tiles`, `marker_sheet`, and the optional
  `dfp` and `ffp`.
- **Marker sheet** — `channel_number`, `cycle_number`, `marker_name`, `channel_role` required;
  `channel_compartment`, `filter`, `excitation_wavelength`, `emission_wavelength`, `exposure`,
  `background`, `remove` optional.

Three planned features want more marker sheet columns: reading `.czi` metadata, dearraying
across every nuclear channel, and dearraying before stitching. Those columns will be **added
as optional**, in minor releases. A column that exists today will not change meaning or become
required without a major version. Say so here rather than in a design note, because the
previous entry said "the input format is still changing" and that is no longer a licence this
project grants itself.

Boolean parameters still cannot be set on the command line. Use a params file. The attempt is
rejected at startup rather than silently inverted; the reasoning is in ROADMAP under Known
limitations.

### Added

- The preprocessing half, from nf-core/mcmicro: BaSiCPy and ASHLAR under `use_preprocessing`,
  then optional background subtraction (`use_backsub`) and Coreograph TMA dearray
  (`use_tma_dearray`).

- The TMA path. Each dearrayed core is processed on its own, then `MERGE_SPATIALDATA` merges
  the cores into one store per slide and `MERGE_REPORT` writes one QC page per slide,
  `{sample}_slide_report.html`.

- Resource profiles `size_tiny`, `size_small`, `size_medium` and `size_huge`, and
  `conf/slurm.config`.

- A container manifest (`tools/container_manifest.py`) and pre-staging instructions in
  [docs/usage.md](https://github.com/CosciaLab/histo/blob/dev/docs/usage.md#staging-images-into-the-shared-cache).

- Tests: pytest, validation and stub nf-tests in CI, and two exemplar runs on the cluster (`tests/exemplar00{1,2}.nf.test`) with cell-count baselines.

- StarDist to `CITATIONS.md`.

- `PUBLISH_SPATIALDATA`, a publish sink whose only job is to copy the finished store into the
  output directory. `publishDir` is a process directive, so publishing a channel means declaring
  it as some process's output; aggregation and fluorescence annotation both write into the store
  and which runs last depends on `use_fluorescence_annotation`, so neither can own the
  publication. On the TMA path it runs after `MERGE_SPATIALDATA` and publishes the merged store
  only, once per slide. The per-core stores are no longer published, because the merged store
  copies every element family and every table out of them, prefixed by core.

- A metro map of the three paths that have been run on real data, in `docs/pipeline_paths.mmd`,
  rendered to SVG with [nf-metro](https://github.com/seqeralabs/nf-metro) and described in
  `docs/CONTRIBUTING.md` (Metro map).

- Citations for the Leiden algorithm and python-igraph, which the QC report's clustering calls
  through `sc.tl.leiden(flavor="igraph")`.

- Project context (`CLAUDE.md`) and the phased plan (`ROADMAP.md`). The linting
  configuration that was proposed under `planning/` now lives in `.pre-commit-config.yaml`.

- Copyright notice alongside the retained nf-core/sopa notice in `LICENSE`, as MIT requires for
  derivative works.

- MCMICRO, BaSiC, ASHLAR, background_subtraction and Cellpose to `CITATIONS.md`.

- QC report, per sample. `QC_METRICS` writes every metric as machine-readable JSON, `QC_IMAGES`
  renders segmentation overlays and clusters the cells, and `QC_REPORT` renders both as one
  self-contained HTML file. Published to `<outdir>/qc`. `--use_qc` and `--use_qc_images` switch
  them; everything else is `ext.args` in `conf/modules.config`. See
  [docs/output.md](https://github.com/CosciaLab/histo/blob/dev/docs/output.md).

### Changed

- Imported the [nf-core/sopa](https://github.com/nf-core/sopa) `dev` tree at
  `c2b4e5fe1f5291a3f079e55859cd2f42e588e324` as the starting point for the downstream half, on an
  orphan branch with no inherited history. The import commit is deliberately unmodified so it can be
  verified against upstream.

- Rebranded to `josenimo/histo`: pipeline name, manifest, schema metadata, workflow identifiers
  (`SOPA` to `HISTO`, `NFCORE_SOPA` to `HISTO_PIPELINE`), startup banner, email templates, README,
  config headers, `modules.json` name and homepage, and the GitHub issue and PR templates. Module and
  subworkflow SHA pins in `modules.json` verified unchanged.

- Reset the version to `0.1.0dev`. The previous history in this file described nf-core/sopa's
  releases, which do not apply to this pipeline.

- Replaced the nf-core ASCII logo in the startup banner with a plain banner driven by
  `workflow.manifest`, so it cannot go stale.

- Rewrote `docs/usage.md` for mIF input. It documented sopa's samplesheet format for spatial
  transcriptomics platforms, none of which is in scope.

- Replaced `docs/CONTRIBUTING.md`'s nf-core community contribution process with pointers to
  `CLAUDE.md` and `AGENTS.md`, keeping the AI and LLM guidance.

- **Breaking.** The marker sheet moved from the `--marker_sheet` parameter to a required
  `marker_sheet` column in the samplesheet, one sheet per sample. The parameter is gone, and a
  samplesheet without the column fails at startup. A marker sheet describes a sample, and two
  samples in one run may have different channel layouts, which one parameter could not express.
  Every cycle row of a sample must name the same file, since the sheet describes the whole
  stitched image rather than one cycle of it. See [docs/usage.md](https://github.com/CosciaLab/histo/blob/dev/docs/usage.md).

- The marker sheet gained two columns. `channel_role` is required and is one of `dna`, `marker`,
  `autofluorescence` or `blank`; `channel_compartment` is optional and is `nuclear`, `cytoplasm`,
  `membrane` or a `+`-joined combination. They are separate columns because role decides control
  flow and compartment decides interpretation. Two checks arrive with them: every cycle needs at
  least one `dna` channel, and `background` must name a channel whose role is `autofluorescence`.
  QC finds the nuclear channel by `channel_role`, not by its name.

- backsub receives the marker sheet as written instead of a six-column rewrite. It reads the CSV
  with `pd.read_csv` and addresses columns by name, so columns it has no use for pass through into
  its own marker output. Dropping the rewrite is what allowed the sheet to become per sample: the
  rewrite produced one shared file.

- On the TMA path, Coreograph runs before background subtraction, so each core keeps a
  before-image and the QC report can compare before and after.

- `MERGE_SPATIALDATA` publishes only its manifest, from a selector in `conf/modules.config`
  rather than a `publishDir` in the module. The merged store itself is published by
  `PUBLISH_SPATIALDATA`, and the unfiltered directive this replaces also dropped a stray
  `versions.yml` in the output root.

### Fixed

- `ASHLAR` records `ashlar: stub` on a stub run instead of a blank. It captured its version with
  `eval("ashlar --version | sed 's/^.*ashlar //'")`, and the pipe meant the exit status was
  `sed`'s, so an absent `ashlar` produced a task that succeeded and wrote `ashlar:` with nothing
  after it into `histo_software_versions.yml`. A blank in a provenance file reads like a captured
  value, so this was a silent wrong answer rather than a visible gap. Patched the same way as
  `backsub`.

- The background subtraction path can be stub-run. `modules/nf-core/backsub` declared its version
  with `eval('backsub --version')`, and Nextflow evaluates an `eval` output even under `-stub`, so
  the task died with `bash: backsub: command not found` on any machine without the tool and that
  path had no stub coverage at all. Patched with `nf-core modules patch` to
  `eval(workflow.stubRun ? 'echo stub' : 'backsub --version')`, so a real run still fails loudly
  if the tool is missing while a stub run records `backsub: stub` like every other module.

- A samplesheet that repeats a `cycle_number` within a sample is rejected at startup. It was
  previously accepted, and since a cycle is identified by `sample` and `cycle_number` together, two
  such rows were the same cycle as far as the pipeline could tell: each cycle's BaSiCPy profile went
  to whichever image finished first, and the run reported success. Found on a real three-cycle run
  numbered 1, 2, 2. Gaps are rejected too, which `assets/schema_input_cycle.json` had promised in
  its `errorMessage` without anything enforcing it.

- Parameters the schema does not declare, and booleans given on the command line, now stop the run
  at startup. `use_use_tma_dearray = true` was previously accepted and ignored, and `--use_qc false`
  previously enabled QC: Nextflow reads the flag alone, sets it true and discards the `false` before
  any pipeline code runs, so the value cannot be recovered or corrected afterwards. `--use_qc=false`
  arrived as a truthy string. All three are rejected with a message naming the parameter, and for a
  misspelling, the parameter that was probably meant. Booleans belong in a params file; a bare flag
  switches one on. See [docs/usage.md](https://github.com/CosciaLab/histo/blob/dev/docs/usage.md).

- The marker sheet reached `SET_CHANNEL_NAMES` as a queue channel holding one item whenever
  background subtraction was off, so Nextflow paired it element-wise against the stores and stopped
  at the shorter of the two. A dearrayed slide with four cores had its channels named on one core
  while the other three never reached the rest of the pipeline, and the run reported success. With
  no marker sheet at all the same channel was empty and the process ran zero times, which made the
  entire downstream half do nothing and still exit 0. Marker sheets are now keyed per sample and
  joined, so neither shape can occur.

- `SET_CHANNEL_NAMES` no longer fails when `use_backsub` is true. It asked for the image element
  named after `meta.sample`, but `sopa convert` names the element after the file it converted, and
  backsub's output carries a `_backsub` suffix. The two agreed only when no step renamed the image,
  so the run died with `no image element 'sample'. Present: ['sample_backsub']`. The module now lets
  the script find the sole image element instead. Channel labels always came from the marker sheet,
  never from the filename, so only the lookup changes.

- BaSiCPy on `.czi` input. Bio-Formats defaults to `zeissczi.autostitch=true`, which merges a tile
  mosaic into a single stitched image before the field count, leaving BaSiC one field to fit from. It
  then either failed as single-sited or, with `-ie`, fitted a meaningless profile. The reader now
  passes `zeissczi.autostitch=false` and `zeissczi.attachments=false` for `.czi` input. This meant
  vendoring the container's `/opt/main.py` as `bin/basicpy_main.py` and patching
  `modules/nf-core/basicpy` to call it from `PATH`, recorded with `nf-core modules patch`. Verified
  on real `.czi` data.

### Removed

- `REPORT`, and with it `sopa report`'s `{sample}_analysis_summary.html` and the stray
  `versions.yml` its unfiltered `publishDir` dropped in the output root. Its cell counts, area
  distribution and per-channel intensity distributions are all in the QC report, which is
  self-contained and backed by a machine-readable JSON. Two figures are genuinely lost: the UMAP,
  and the spatial cell-annotation scatter, which only ever rendered under
  `use_fluorescence_annotation`. Its transcripts section had always returned `None` here.

- The `rm -r ${sdata_path}/.sopa_cache` that `REPORT` inherited from nf-core/sopa. Nextflow stages
  the store as a symlink, so the deletion reached back into a completed task's output and left it
  no longer matching what that task produced. The cache is 2.4 MB in a 57 MB store, reproducible
  from the store, and now ships with it. Nothing writes to the store after aggregation any more, so
  QC, `MERGE_SPATIALDATA` and `PUBLISH_SPATIALDATA` fan out from one channel instead of chaining
  through `REPORT` to avoid racing it.

- The `(planned)` markers on BaSiCPy, ASHLAR and background_subtraction in `CITATIONS.md`. All
  three have been wired in since the preprocessing half landed.

- The nf-core Zenodo DOI from the manifest and README. It belongs to nf-core/sopa and retaining it
  would have claimed another project's citation.

- nf-core organisation files: code of conduct, RO-Crate provenance metadata, and logos.

- nf-core organisation CI: AWS megatests, release announcements, and the triage, lint-fix, PR-comment
  and template-version bots. Kept `nf-test.yml`, `linting.yml` and `download_pipeline.yml`.

- The completion email's embedded logo, which was read from disk at runtime and would have thrown
  after the logo files were deleted.

- The `workflow.manifest.doi` interpolation from the citation footer, which called `.tokenize()`
  unguarded on a field the manifest no longer defines.

- `.devcontainer/`, which configured a GitHub Codespaces environment that is unused.

### Not yet done

- `use_preprocessing = false` and StarDist are tested by stub runs only, not on real data.

- Cellpose downloads its model weights at run time, so segmentation needs network access.

- H&E input. Only `ome_tif` mIF works today, which the manifest description now says.

- The pass-or-fail QC gate. The metrics and the report exist and `{sample}_qc.json` is the
  contract a gate would read; the thresholds need more than one dataset behind them.
