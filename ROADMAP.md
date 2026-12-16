# Roadmap

The tracker for this project; GitHub Issues is not used. Reasoning is in
[docs/decisions.md](docs/decisions.md). Priorities, in order: transparency, robustness,
troubleshootability. Sizes are focused working time, estimated before the release; rough.

## Next releases

Released work is in the [CHANGELOG](CHANGELOG.md); 3.2 shipped Nimbus, VirTues and Cellpose
defaults from the segmentation benchmark. Next: tiling and resources, more learned features, then
the rest of the QC report overhaul. Each release adds a QC report chapter for what it measures (MultiQC suits
tool logs, not our figures).

### 3.3: tiling and resources

1. **Resources by tile size.** Run exemplar-001 crops from 256 px to the whole image as single
   patches, CPU and GPU, and fit CPUs, memory, GPU memory and time to tile area. Replaces the
   size-profile stopgap for GPU tasks, InstanSeg's 10-channel GPU cap and the fixed 4 CPUs for
   segmentation. Crops and configs are ready outside the repo.
2. **Segmentation batch size.** Measure per-patch time on the cluster (`conf/base.config`: the CPU
   rate is a guess, the GPU rate 3× test17's 39 s) and memory over a 32-patch batch, then revisit
   the default `patches_per_task` of 32. Below ~512 patches per spec it leaves GPUs idle (16 run
   at once); `ceil(patches / 16)` would not.

### 3.4 onward: learned features

KRONOS, on the stage Nimbus and VirTues use. One interface: image and shapes in, `obs`/`obsm`
out. Reuses 3.3's GPU sizing; weights baked into the image, as for Nimbus and VirTues. Not in
bioconda, so expect a private image. Check weight licences first.

**VirTues follow-ups:**

1. **QC plots** for the embeddings, after real-data validation. Only facts are in the QC report now.
2. **Per-tile tasks**, one GPU job per tile then a gather, if one task per store is too slow.
3. **A crop-step parameter**, now fixed at upstream's 42 px.
4. **Pre-stitched input**, which has no marker sheet and so no UniProt IDs.
5. **Per-slide statistics without waiting for the whole run.** Histograms are grouped with no
   size, so no `VIRTUES` starts until every store is histogrammed. `groupKey(slide, n_cores)`
   would pipeline multi-slide runs.

### H&E follow-ups

1. **Validate on the TMA dataset.** Run with `use_he`, check tile seams in `he/{sample}.ome.tif`
   and that each core gets its own H&E, then score QuPath landmarks (dearrayed core and
   `he/{sample}.ome.tif`) with `tools/he_landmark_error.py`. Does the non-rigid warp change H&E
   model results enough to matter?
2. **VALIS micro registration** runs on whole slides only: it made every test15 core worse on
   1.2.2 ([#253](https://github.com/MathOnco/valis/issues/253)). Score micro against non-rigid with
   hand landmarks on a whole slide, measure its memory and time for `conf/sizes.config`, and warp
   through the best stage, not the finest, if micro loses.
3. **Compare with Levente's `valis_pipeline` (commit 6df4c18)** once the share is back: the
   internals of `he_place`, `he_register`, `he_registration_qc` and `he_warp` were redesigned
   without it.
4. **H&E resources.** Levente's whole-slide runs needed about 256 GB; the `slurm` cap is
   172 GB, so a whole slide falls back to the placement today. Measure `ADD_HE` and per-core
   `HE_REGISTER` on real data too.
5. **Report.** Embed `placement.jpg`, and add a row of H&E source facts (pixel type,
   compression, N, `output_um`), as the spec asked.
6. **`HE_WARP` guards.** Cap per-tile read windows from a degenerate map; cancel queued tiles
   when one fails.
7. **Test gaps.** VALIS's `(None, None, None)` path, an anisotropic truth map, and `he_crop`
   with `outside_he`, SYX strips and JPEG tiles. No stub runs `use_he` with `use_backsub`: the
   nf-core `BACKSUB` stub writes an empty marker CSV, which `HE_REGISTRATION` cannot parse.

### Carried over, not yet scheduled

Left from 3.0 and 3.1.

1. **Cell filtering.** One `obs` boolean per rule plus `keep`; never drop cells. Not
   `passes_filtering`, which sopa deletes. Counts per rule in `{sample}_{method}_qc.json` and the
   report; check `MERGE_SPATIALDATA` carries the columns. 2–3 days.
2. **Site figures.** Fill the slots in `site/FIGURES.md` from exemplar-001 runs and viewer
   screenshots.
3. **Odon.** Document it under Viewers in `site/outputs/reports.md`.
4. **Dark-field.** Decide whether BaSiCPy should fit one. It never does today
   (`bin/basicpy_main.py` `--darkfield` is off, no parameter exposes it), yet
   `docs/output.md` calls the profiles "fitted".

### Then: QC report overhaul

The reports have one tab per step, and the slide report links its cores (CHANGELOG, Unreleased).
Left:

1. **Check the 20 MB cap on a real 68-core slide.** Images are shrunk to fit; tested only on
   fixtures.
2. **A run-settings and versions panel** in each report: the parameters and tool versions behind
   it.
3. **Merge the segmentation comparison into the report.** The Segmentation tab only links to
   `{sample}_comparison.html`.
4. **One report per sample, methods side by side.** Channel, nuclear stain and stitching still
   repeat per method, and `QC_METRICS` recomputes the image histograms per method.
5. **Read only the polygons QC needs.** `QC_METRICS` and `QC_IMAGES` load every cell polygon to
   measure ≤10,000 cells or draw the region; on a ~2M-cell whole slide that is the memory peak.
   Read only the sampled rows and the elements drawn.
6. **Cap whole-slide figures.** `ImageBudget` shrinks every image by one factor; a `max_side` on
   whole-slide figures would leave the zooms their detail.

Severity and wording, from test22 (job 4174751). Settle them with more runs and by looking at the
reports:

7. **Ashlar's "unit undefined, assuming µm"** makes "Ashlar raised no data warnings" critical on
   both exemplars. It is harmless; a note, not a critical row.
8. **One tiny or degenerate cell** (0.002–0.006 % of cells) makes "No cells below 10 px²" and "No
   degenerate cells" critical. Flag a fraction, not a single cell.
9. **Empty patches on TMA cores** are expected (crop corners outside the core) yet critical, and
   read "all 21 patches; 5 empty". Count only patches inside the core region, and fix the wording.
10. **Slide rollup rows hide the reason.** `rollup()` lists the failing cores after a passing label
    ("…ran on every core: 4 of 4: core001…"), without why; test22 04's cross-cycle check could not
    run because DNA was left in one cycle. Say "failed on 4 of 4" and give the core's reason.

**Cross-run dashboard with [Depictio](https://github.com/depictio/depictio)** (MIT,
self-hosted, pre-production per its docs), for comparing runs, slides and users:

1. **Summary table.** Each run writes one flat TSV/Parquet from its `_qc.json` files: cell
   counts, areas, per-channel stats, linking, Ashlar and Coreograph status, version. Useful
   without Depictio, which ingests tables and MultiQC, not JSON. 2–3 days.
2. **Pilot.** `depictio local up` on the Mac with 2–3 delivered runs. ~1 day.
3. **Server.** Needs a lab VM reachable from the ceph nodes and browsers; SLURM cannot host
   it. The dropbox ingests a run once it is COMPLETED. Pin a version: releases are daily.

Images stay in our HTML reports: Depictio shows PNG/JPG only, not OME-TIFF or Zarr.

### Separate track: dearray before Ashlar

Not scheduled. It changes the preprocessing outputs, so it needs a major release. Likely to
change, as is Longer term item 4.

Most valuable and most dangerous. Today Ashlar registers about 1000 tiles × 7 cycles in one job;
one failure ruins the slide. Per core it would be about 36 tiles × 7 cycles, giving per-core
parallelism, a better-conditioned registration, and failures limited to one core.

Hard parts:

- **Finding cores without stitching.** A downsampled mosaic from stage positions alone should
  be enough for Coreograph. Without this the idea is circular.
- **Mapping cores to tiles exactly.** An off-by-one silently crops a core.
- **Per-core, per-cycle sub-images with correct stage positions in the OME-XML.** Wrong
  positions give a confidently misregistered image with no error. Prototype first, trust last.
- **Keep BaSiCPy global.** 36 tiles per core is too few for a good profile; estimate per cycle
  on the whole acquisition, apply per core.

Order: (1) check Coreograph finds the same cores on the naive mosaic, else stop; (2) tile
mapping, verified against known cores; (3) one core, one cycle through Ashlar, compared with
the whole-slide result; (4) only then restructure `PREPROCESS_IMAGES`.

Downstream is untouched: core identity, `meta.slide` and `MERGE_SPATIALDATA` already exist.

## Before every release

Two runs on the cluster, by hand. Images are 8.8 GB (mIF) to 14.7 GB (with Coreograph), too
large for GitHub runners. Commands and what each run covers are in
[CONTRIBUTING](docs/CONTRIBUTING.md#testing). Cell counts must stay within ±2% of the baselines
in `tests/exemplar001.nf.test` and `tests/exemplar002.nf.test`. Nothing checks
`use_preprocessing = false` on real data (stub only).

## Longer term

Not scheduled. The marker sheet already has the columns these need (`channel_role`, `exposure`,
`background`, `filter`).

1. **Ashlar registration QC: thresholds.** The fork's `--qc-output` is in the reports; what
   counts as bad still needs exemplar-001, exemplar-002 and a real slide behind it. Offering
   `--qc-output` upstream would let the module return to a bioconda image.
2. **Imaging QC.** Saturation per channel is under a day (the histograms exist). Focus and
   artefacts are open-ended and need labelled examples. Start on the stitched image; report, do not fail,
   until thresholds come from real datasets. 5–10 days.
3. **Read `.czi` metadata** for backsub exposure. `bioio_bioformats` is already in the BaSiCPy
   image, so no new container. `.czi` channel names are dyes, not markers: they can check the
   `filter` column, not name channels. Sheet values always win. Check Ashlar's `.czi` support on
   real files first. 1–2 weeks.
4. **Dearray across every nuclear channel** to detect cores lost between cycles. One Coreograph
   call per `dna` channel; each writes every core again, so disk grows with cycles. Decide first
   what a missing core means (drop it, fewer channels, or fail): QC or control flow. 1–1.5 weeks.
5. **HistoQC** beside or instead of GrandQC for H&E QC: stain and brightness drift, which
   matter after mIF cycling. BSD, classical, no weights. Decide once GrandQC is seen on real data.
   First real data (test15, Zeiss, 2026-12-08): grey-cyan glass (~181,193,192 RGB) gave a 95 %
   tissue map and patch-sized blocks of artefact classes. Try white balance first; advisory until then.
6. **Segmentation preview**, so users pick settings by eye instead of worrying about optimising
   them. A mode that stops after segmenting ~5 crops chosen to span the slide (dense, sparse,
   tissue edge, brightest cell marker) over a small grid: `cellprob_threshold`, `flow_threshold`,
   `clip_limit`, and with projection max or sum. An HTML sheet, settings by crops, shows each
   row's cell count, median area and nuclei inside cells, and a params snippet to paste; a rerun
   with `-resume` then reuses preprocessing. Works on copied crops, never the run's store. GPU
   only: 3 × 3 × 2 settings on 5 crops is ~30 min on an A40. Complements the segmentation benchmark,
   which set the defaults. Starts from `tools/benchmark_projection.py`. 1–2 weeks.
7. **Slide-wide Nimbus normalisation**, as an option beside the per-core default. One factor per
   channel across all cores, so a core with no positive cells is not stretched to [0, 1].
8. **Remove `instanseg_pixel_size`** at the next major release; `pixel_size` replaces it.
9. **Segmentation benchmark follow-ups.** Nuclear smoothing (`projection_sigma: 1`) helped
   nuclei at 0.4 / 0 but is untested at the new 0.6 / -1: two settings on the cluster. A
   three-channel CPSAM input (membrane and cytoplasm split) may need retraining, per the
   cellpose docs; test with `tools/segmentation_benchmark` first.

Items 3, 4 and dearray-first all need richer marker sheet metadata: design the columns once. If
dearray-first happens, item 4 becomes "dearray the naive mosaic once per `dna` channel".

## Open

### Findings

- **Every `-stub` run warns about a positional argument `true`.** Nextflow 26.04.6 leaves it in
  the args for both `-stub` and `-stub-run`. Harmless.
- **An unchanged `-resume` reruns everything from `MAKE_IMAGE_PATCHES`.** Only `TO_SPATIALDATA`
  is cached (seen in the Nimbus Mac run, 2026-11-12). Suspect the in-place Zarr mutation.
  Also on the cluster (test13 07/08, 2026-11-27): the cache breaks at `SET_CHANNEL_NAMES`, same script.
- **A spaced boolean (`--use_qc false`) is reported as a samplesheet error.** The startup check
  above catches it, but the message points at the wrong thing.
- **`bin/project_channels.py` reads tissue polygons as full-resolution pixels.** sopa stores
  `region_of_interest` at the coarsest pyramid level (`Scale(16)`), so its tissue mask covers
  about 1/16 of the tissue, top left. Use `to_image_pixels` from `bin/virtues_stats.py`.
  TMA cores are unaffected: `SET_CORE_REGION` rewrites it in image pixels.
- **`QC_IMAGES` on prestitched input needs a channel named `DAPI`.** `--nuclear-pattern` is not
  exposed as a parameter.
- **On `-resume`, a tissue rerun that finds no tissue writes no ROI**, so `SET_CORE_REGION`
  may still cut the core to an earlier `region_of_interest_tissue` copy.
- **InstanSeg nuclei look sparse on test15 (K10a).** In a 180 µm window of core001, 92 outlines
  where DAPI_4 shows far more nuclei. It segments on all five DNA channels, and tissue changes
  between cycles; check that before tuning.

### Known limitations

- **Booleans cannot be set false on the command line.** `--use_qc=false` is a truthy string;
  `--use_qc false` becomes `true`. Both are rejected at startup. Coercion is impossible:
  `params` ignores writes to set keys (Nextflow 26.04.6). Use a params file.
- **InstanSeg on GPU is capped at 10 channels.** A stopgap (`instansegGpuMaxChannels`): sopa
  runs a whole patch at once, an A40 has 48 GB, and on CPU 37 channels at 2000 px peak near
  70 GB. 3.3 item 1 measures GPU peaks by channels and tile area; replace the cap with a warning
  or a patch width that fits, and size InstanSeg's GPU tasks (CPUs, host memory) from the same runs.
- **Segmentation-time area filtering is off by decision.** `min_area_pixels2 = null` means
  sopa's CLI uses 0. Filtering belongs after aggregation (Cell filtering, above). Note:
  `sopa/cli/resolve.py` takes `min_area` in µm², the segmentation CLI in px².
- **TMA cores can be split into several labels.** On `P06E05_TMA1` at k=6 some cores are 2–3
  labels (top right: 1/2/3, 4/7, 5/6), so one core becomes several samples.
- **An sbatch error can leave an orphan job.** The retry runs in a fresh work dir, but any task
  that writes into a store in place (e.g. `ADD_HE`, sopa's in-place steps) can race the orphan
  on the same Zarr, and the run may still succeed. Not seen yet; `scancel` the orphan or make
  such writes atomic if it is.
- **Submission retries share `maxRetries` with resource retries** and run without backoff, so a
  long slurmctld outage can still stop a run. Option: `maxRetries` 4, with resource kills
  retried only up to attempt 3.
- **Size tiers: what is not measured** (`conf/sizes.config` says "today" there). Benchmarks, most
  useful first: (1) a whole slide without dearray at `medium`, BACKSUB to QC_IMAGES with nuclei,
  both methods and projection; (2) learned features on cores and a WSI (NIMBUS, VIRTUES and its
  histogram and statistics, WRITE_FEATURES); (3) a `huge` slide (>= 200 GB raw) end to end;
  (4) whole-slide H&E registration with micro on a `medium` slide, with ADD_HE (the 11 GB subset
  scaled to 50 GB needs ~90 GB, above `small`'s 48 GB); (5) ASHLAR 1.22.2 memory at `medium`.
  Whole-slide BACKSUB and TO_SPATIALDATA above 7-11 GB are scaled from one small slide.
- **Size tier bounds are not fitted.** 1, 50 and 200 GB are the former profiles' documented
  bounds; refit them from traces once more slide sizes have run.
- **Retries on out-of-memory kills are unproven on the cluster.** No HISTO trace has reached
  attempt 2 for resources; a forced run (test24) must show it before size tiers is released.
- **histo-dropbox: drop its `size:` key**; the profile it maps to is ignored.

### Tooling

- **Local Mac test profile for the partial path.** Ashlar, backsub, sopa, Cellpose and InstanSeg
  run under `docker,emulate_amd64,laptop`; BaSiCPy and Coreograph do not (no AVX under
  Rosetta). A real-data test without those two would catch tool behaviour before the cluster.
  Use a one-patch crop of exemplar-001: stubs cover the wiring, and Cellpose-SAM takes 40 to
  55 min per 1600 px patch under Rosetta. See [CONTRIBUTING](docs/CONTRIBUTING.md#on-the-mac).
- **`bin/set_channel_names.py` element selection is untested.** Make it a pure function; test it.
- **`tests/unit/test_set_core_region_sopa.py` calls sopa's private `StainingSegmentation._run_patch`.**
  Recheck it on every sopa bump.
- **nf-metro.** The map needs 2.1.0, pinned only in CONTRIBUTING. Decide whether the
  pre-subtraction edge into QC belongs on the map.
- **Offer upstream to sopa** (decisions.md, Segmentation): `--image-key` for staining
  segmentation, then drop `bin/segment_patches.py`; hole-aware rasterize.
- **napari-spatialdata needs integer shape ids** (#122, upstream #404). Fix upstream (map
  index to position), or write an integer instance column next to `cell_id`.

### From 2.0

- **Repair geometry once in `RESOLVE`** (`make_valid`, polygonal parts), so `{m}_cells` and
  `{m}_nuclei` areas agree with the linking's; `LINK_COMPARTMENTS`' repair becomes a safety net.
- **`uns['segmentation']` records the requested spec**, not sopa's defaults filled in later.
- **Tests to add:** a TMA slide report gets only its own method's cores; two samples through
  `SEGMENTATION` (store re-attached to the wrong sample).
- **`WRITE_SEGMENTATIONS` clears old elements before parsing the new ones**; a retry recovers.
- **The writer re-consolidates metadata only when it removed something**: a narrow kill window.
- **An unhashable key in a `*_kwargs` string** fails with an error that does not name the param.
- **The nf-core `BACKSUB` stub writes an empty marker sheet**: no stub run of exemplar-002.
  Candidate `nf-core modules patch`.
- **A user table annotating a removed reserved shape is left dangling.**
- **`QC_METRICS` repeats the image histograms per method**; once per sample would do.

### Resources and configuration

- **`ashlar`, `backsub`, `basicpy` and `coreograph` carry local patches.** Upstream still has no
  stub-aware `eval` for ashlar and backsub. Upstream backsub moved to a Seqera container; taking
  it means pre-staging a new image.
- **Singularity bind mounts** in `conf/slurm.config` are a commented TODO.

## Deferred deliberately

- **Channel names in the OME-TIFF header.** Would mean copying the whole image, since a task
  must not mutate its input. Names go in the Zarr instead.
- **Pixel size in the Zarr.** Would silently reinterpret `patch_width_pixel` as microns.
- **A cropped TMA fixture.** Coreograph may miss cores on a crop, giving a misleading red test.
- **`groupKey` for the cycle regroup.**
- **A `reference_dna` marker sheet column.** The sheet is already wide. Instead, the run stops
  when the Ashlar or Coreograph channel index is not `dna` (`skip_reference_dna_check` overrides).
- **A soft QC gate.** Few samples; each user reads their own QC report. The summary table
  is planned (QC report overhaul); failing on it is not.
- **A run-level resource QC script.** Seqera Platform (`-with-tower`) shows retries and memory.
- **Running the exemplar nf-tests on the cluster.** Releases are checked by hand; revisit with
  more contributors.
- **Template 4.0.3 → 4.1.0.** `TEMPLATE` was merged into `dev` with `-s ours`, so
  `nf-core pipelines sync` will not bring it; port about 10 small hunks by hand. 1–2 h.
  `nf_core_version` in `.nf-core.yml` says 4.2.0 so CI lints with the tools we use locally;
  the template files are still 4.0.3's.
