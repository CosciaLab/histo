# Automatic size tiers

## Why

Users pick `-profile size_tiny|small|medium|huge` by stitched image size, and the choice sizes
every task. On a TMA it is wrong twice: the slide's tier also sizes the per-core tasks, and only
one tier fits a run with slides of different sizes. test19 (sets 02-04, three mDVP17 TMAs) used
30 % of the CPU-hours and 15 % of the memory-hours it reserved. Per-core BACKSUB reserved 96 GB
and peaked at 3.5 GB. 96 GB BaSiCPy tasks waited 1 h in the queue (median); tasks of 32 GB or less
waited seconds. Data: `HISTO/test19_full_slides/runs/dev_f32f23d/20261210-102358_4142497/resource_report/`.

The user's goals: colleagues never think about sizes, requests are estimates plus 20-25 %, and
robustness comes first.

## Goals

- The pipeline picks a tier per slide from its input size, before any task runs. No user choice.
- TMA cores get their own tier, the same on every slide.
- Every request is a plain number per process and tier, with the measurement it came from.
- A wrong estimate costs a retry, never a failed run.
- The chosen tier is visible in the log for each sample.

Non-goals: per-GB formulas (considered, below); retry sizing from the last attempt's peak
(`task.previousTrace`, later if confirmed for Nextflow 25.10); segmentation tasks, which are sized
by patches, not slides (ROADMAP 3.3); GPU memory.

Anti-goals: a run that fails where it used to pass; a request nobody can trace to a measurement
or to "not measured"; a new user parameter.

## Approaches considered

|                              | how                                                                                  | trade-off                                                              |
| ---------------------------- | ------------------------------------------------------------------------------------ | ---------------------------------------------------------------------- |
| Static TMA/WSI split         | keep `size_*`; add `meta.slide ? core : slide` per process, as `HE_REGISTER` does    | config only, ~1 day; user still picks a size; one tier per run         |
| Per-GB formulas              | each request = fixed + k x image GB                                                  | most precise; requests harder to read; flat per-core costs fit badly   |
| **Automatic tiers (chosen)** | the four tiers stay plain tables; the pipeline picks one per slide, cores get `core` | no user choice, readable numbers; a slide gets its whole tier's values |

Chosen 2026-12-11: "a great middle ground". Simpler to maintain than formulas and removes the
user's choice, which the static split does not.

## Design

### Measuring and choosing the tier

At samplesheet parsing (`subworkflows/local/utils_nfcore_histo_pipeline/main.nf`), once per sample:

- `use_preprocessing`: the sum of the sample's IF cycle file sizes (`image_tiles`). Raw CZI sums
  run ~0.9x the stitched OME-TIFF (K10a 107 vs 118 GB, K89 120 vs 132, TMA1 42 vs 46.5), so the
  stitched thresholds apply to the raw sum unchanged.
- Pre-stitched (`data_path`): its size; for a directory, the sum of its files.

Tiers by that size, the boundaries `docs/usage.md` already documents:

| tier     | input size             | measured on                                                 |
| -------- | ---------------------- | ----------------------------------------------------------- |
| `tiny`   | < 1 GB                 | exemplar-001/002 (`size_tiny` comments)                     |
| `small`  | 1-50 GB                | test19 06 (11 GB raw), test5 (7 GB), test19 05 TMA1 (42 GB) |
| `medium` | 50-200 GB              | test19 02-04 (80-120 GB raw)                                |
| `huge`   | >= 200 GB              | nothing; keeps today's `size_huge` values                   |
| `core`   | any dearrayed TMA core | test19 02-05, 281 cores of 0.7-3.5 GB                       |

The boundaries are today's documented ones, not fitted. Revisiting them from measured runs is a
follow-up (ROADMAP), once more slide sizes have traces.

The function that maps bytes to a tier sits in one place with the thresholds as named constants,
and is unit-tested. The head logs one line per sample, e.g.
`mDVP17_K10a: inputs 107.1 GB -> size tier medium`.

### Carrying it

- `meta.size_tier` is added to every cycle's meta at parsing and survives to the stitched image:
  the Ashlar grouping keeps it (`meta.subMap('id')` in `preprocess_images/main.nf` becomes
  `subMap('id', 'size_tier')`).
- Dearrayed cores (`preprocess_images/main.nf`, `meta + [id: core_id, slide: meta.id]`) get
  `size_tier: 'core'` and keep the slide's tier as `slide_size_tier`.
- `MERGE_SPATIALDATA`'s meta, rebuilt from `meta.slide` in `workflows/histo.nf`, gets
  `size_tier: meta.slide_size_tier`.
- The builder greps every other place a meta is rebuilt from scratch (`[id: ...]`) and carries
  the key where a sized process consumes it. Joins keyed on `[id:]` metas (the marker-sheet joins
  in `preprocess_images/main.nf`) must keep matching once the key grows: key them on `id` or add
  `failOnMismatch`, so a mismatch fails loudly instead of dropping samples.
- BASICPY uses the sample's tier, not its own cycle file (builder's call): one meaning for
  `size_tier`, and the row is sized to the tier's top (below) so large cycles fit.

Adding a meta key changes every task hash once: a `-resume` across this change reruns the run.

### Requests

`conf/sizes.config` keeps its name and drops the `profiles` scope. One `withName` block per sized
process; each directive is a map literal keyed by tier, so a row reads as a table:

```groovy
withName: 'BACKSUB' {
    // peak RSS: core 3.5 GB, 2.4 min (test19, 281 cores); small 4.1 GB on 7 GB (test5) -> x 50 GB x 1.25; medium, huge not measured
    memory = { [tiny: 4.GB, small: 37.GB, medium: 96.GB, huge: 128.GB, core: 5.GB][meta.size_tier ?: 'huge'] * task.attempt }
}
```

The lookup is one expression for every row: the row's value for `meta.size_tier`; else, for a
core whose process has no `core` value, the slide's tier (`meta.slide_size_tier`), so cores of an
unmeasured process (WRITE_FEATURES, VIRTUES, VIRTUES_HISTOGRAM, NIMBUS, TISSUE_SEGMENTATION) keep
today's requests; else `huge`. The builder may use a small helper if Nextflow 25.10's config
syntax allows one cleanly; plain map literals otherwise. `resourceLimits` caps everything.

Values, from `resource_report/` plus test5 and the existing `size_tiny` comments:

- **Measured, slide tiers** (`tiny` to `huge`): data covers only part of a tier (whole-slide
  `small` was measured at ~7 GB of a 1-50 GB tier), so memory is scaled to the tier's top: the
  highest peak RSS per input GB among the measurements x the tier's upper bound x 1.25, rounded
  up to whole GB, at least 2 GB, never above today's value. Examples: BASICPY medium ~75 GB
  (today 96), ASHLAR medium ~43 GB (150), whole-slide BACKSUB small ~37 GB (48). Input GB is the
  tier's measure (raw cycle sum, or the pre-stitched file). User chose this 2026-12-11 over
  keeping today's values unless the tier's top half was measured.
- **Measured, `core`**: cores were measured across their range and peaks barely depend on core
  size, so memory = max peak RSS x 1.25, rounded up to whole GB, at least 2 GB.
- **Both**: CPUs = p95 CPUs used x 1.25, rounded up, at least 1; tools that scale
  with threads keep their thread count (HE_REGISTER 8, BIOFORMATS2RAW 12). Time = 2 x max
  runtime, rounded up to 30 min, at least 1 h; on slide tiers the runtime is first scaled to the
  tier's top as memory is (highest runtime per input GB x upper bound), never above today's value.
- **Not measured**: today's value for that tier, unchanged, with a "not measured" comment.

Time gets 2x rather than 1.25x: runtime varies with node and filesystem load more than memory
does, a time kill reruns the whole task, and a long limit costs little in the queue. User
agreed 2026-12-11, as with `core` and the `huge` fallback.

Processes covered: every process in today's `sizes.config`; the per-core processes that today
fall to `base.config` labels (SET_CHANNEL_NAMES, SET_CORE_REGION, MAKE_IMAGE_PATCHES,
PROJECT_CHANNELS, HE_CROP, HE_WARP, HE_REGISTRATION_QC, ADD_HE) get a tier row too; `HE_REGISTER`'s
`meta.slide` switch becomes its `core` entry. H&E slide steps (BFTOOLS_SHOWINF, BIOFORMATS2RAW,
RAW2OMETIFF, HE_DESCRIBE, HE_QC, HE_PLACE) get fixed measured values, no tier: one H&E file per
slide, ~10 GB, off the critical path. Labels in `base.config` stay as the fallback for any process
not listed.

`conf/gpu.config` picks Cellpose's CPUs and memory from `workflow.profile` containing
`size_tiny|size_small`. That becomes one fixed value from test19 (1 CPU used, 4.1 GB peak).

`size_huge`'s extra retry (`maxRetries = 3`) goes; all tiers keep `maxRetries = 2` unless the
builder confirms `maxRetries` accepts a closure on `meta.size_tier`.

### The old profile names

`size_tiny`, `size_small`, `size_medium`, `size_huge` stay as empty profiles for one release, with
a description saying they are ignored, so existing launch scripts (the test19 runners among them)
keep working. CHANGELOG announces removal in the next minor.

### Recalibration

`tools/resource_report.py` (from the test19 report's `scripts/`) reads a run's traces and prints
per process and tier: tasks, requests, peak RSS, CPUs used, runtime, queue wait. Recalibrating is
rerunning it after a large run and editing numbers by hand. CONTRIBUTING says how.

### Docs

`docs/usage.md` (Profiles: size is automatic; the tier table), `site/mdc.md` and the site's usage
guide (drop `size_*` from commands), `docs/CONTRIBUTING.md`, `tests/*.nf.test` comments,
`tools/fetch_exemplars.sh`, the resume hint in `utils_nfcore_histo_pipeline/main.nf`,
`docs/decisions.md` (automatic tiers and why not formulas), `ROADMAP.md` (drop "Resource profiles
are estimates"; add: huge tier and whole-slide BACKSUB/TO_SPATIALDATA above 7 GB unmeasured;
tier boundaries fitted from traces),
`CHANGELOG.md`.

### Data coverage

Which step and tier has measurements to estimate from (✓), only part of the tier (~, scaled to
the tier's top), or none (—, today's value kept; benchmark it). n/a: the step never runs at that
tier. Sizes are raw input GB. Sources: test19 sets 02-04 (medium, 81-120 GB), 05 TMA1 (small,
42 GB), 06 subset (small WSI, 11 GB), cores of 02-05 (281); tiny from the `size_tiny` comments
(exemplar-001/002).

| step                                                                              | runs once per           | tiny                                                                          | small                   | medium | huge | core |
| --------------------------------------------------------------------------------- | ----------------------- | ----------------------------------------------------------------------------- | ----------------------- | ------ | ---- | ---- |
| BASICPY, ASHLAR                                                                   | slide x cycle; slide    | ✓                                                                             | ✓ 11, 42                | ✓      | —    | n/a  |
| COREOGRAPH_DETECT, COREOGRAPH, COREOGRAPH_SELECT, CORE_REGIONS                    | slide (TMA)             | —                                                                             | ✓ 42                    | ✓      | —    | n/a  |
| MERGE_SPATIALDATA, MERGE_REPORT                                                   | slide (TMA)             | —                                                                             | ✓ 42                    | ✓      | —    | n/a  |
| BACKSUB                                                                           | core, or slide (WSI)    | —                                                                             | ~ 11                    | —      | —    | ✓    |
| TO_SPATIALDATA, RESOLVE, AGGREGATE                                                | core, or slide (WSI)    | ✓                                                                             | ~ 11                    | —      | —    | ✓    |
| SET_CHANNEL_NAMES, MAKE_IMAGE_PATCHES, WRITE_SEGMENTATIONS, QC_METRICS, QC_REPORT | core, or slide          | —                                                                             | ~ 11                    | —      | —    | ✓    |
| LINK_COMPARTMENTS, COMPARE_SEGMENTATIONS, QC_IMAGES, PROJECT_CHANNELS             | core, or slide          | —                                                                             | —                       | —      | —    | ✓    |
| SET_CORE_REGION                                                                   | core                    | n/a                                                                           | n/a                     | n/a    | n/a  | ✓    |
| HE_CROP, HE_WARP, HE_REGISTRATION_QC, ADD_HE                                      | core, or slide          | —                                                                             | —                       | —      | —    | ✓    |
| HE_REGISTER                                                                       | core, or slide          | —                                                                             | —                       | —      | —    | ✓    |
| BFTOOLS_SHOWINF, BIOFORMATS2RAW, RAW2OMETIFF, HE_DESCRIBE, HE_QC, HE_PLACE        | H&E file (fixed values) |                                                                               | ✓ 7.5-11.9 GB H&E files |        |      |      |
| VIRTUES                                                                           | core, or slide          | ✓                                                                             | —                       | —      | —    | —    |
| NIMBUS, VIRTUES_HISTOGRAM, VIRTUES_STATS, WRITE_FEATURES, TISSUE_SEGMENTATION     | core, or slide          | —                                                                             | —                       | —      | —    | —    |
| SEGMENT*PATCHES*\*                                                                | patch batch             | out of scope: sized by patches; GPU measured in test19, CPU not (ROADMAP 3.3) |                         |        |      |      |
| PUBLISH_SPATIALDATA                                                               | slide                   | n/a: native task, no resources                                                |                         |        |      |      |

Benchmarks still needed, most useful first:

1. **A whole slide without dearray at medium size** (50-200 GB): every per-sample step from
   BACKSUB to QC_IMAGES, with nuclei, both methods and projection on, so the WSI rows stop being
   guesses or low-end scaling.
2. **Learned features on cores and a WSI:** NIMBUS, VIRTUES (+ HISTOGRAM, STATS), WRITE_FEATURES.
3. **A huge slide** (>= 200 GB raw), end to end.
4. **Whole-slide H&E registration** (no dearray), with ADD_HE and the H&E per-sample steps
   (ROADMAP H&E 4).
5. **ASHLAR again after parallel Ashlar lands** (its CPU and memory change).
6. **Tiny tier for the dearray and backsub steps** (exemplar-002 TMA), cheap and fills the `—`.

`ROADMAP.md` gets these as the follow-up list.

### Retries must actually fire

No task in any HISTO trace has ever reached attempt 2 for resources, so the safety net is
unproven on MDC. Before any number shrinks, the user submits one small forced run (exemplar-002,
`-c` config giving BACKSUB too little memory and TO_SPATIALDATA too little time) and the trace must
show attempt 2 succeeding for both. A node-failure kill already came back as exit 143 and retried
(test19 01_K6a), so time-limit kills likely work; out-of-memory kills are the open case. If they
return no exit code, `errorStrategy` in `base.config` must treat a missing exit status as a retry.

## Testing

- nf-test function tests for the tier function: each boundary, a directory input, a missing file
  (fails at parsing with a clear message).
- `nf-core pipelines lint`, prek, stub nf-tests unchanged otherwise. The exemplar tests run at
  `tiny` without `size_*` in the profile.
- Stubs cannot check requests. On the cluster, the next production run checks the trace: each
  task's request equals its tier's row, and no task is killed for resources beyond one retry.

## Constraints and coordination

- `feat/ashlar-parallel` (Task 11) edits `ASHLAR` CPUs in `sizes.config`. Whichever lands second
  folds into the other's format; Ashlar's CPU values come from that work.
- `resourceLimits` (32 CPUs, 172 GB) still caps every request.
- Core size depends on core diameter and pixel size, not slide size. A larger core than test19's
  (3.5 GB) may exceed the `core` row once; the retry doubles it.

## Left to the builder

The helper-vs-literal choice; the exact numbers from the rules above (shown to the user before
committing); meta rebuild sites beyond the three named; test layout.
