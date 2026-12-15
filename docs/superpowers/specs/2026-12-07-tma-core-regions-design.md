# TMA core regions and per-slide crop size

## Why

`P06E05_TMA1_v9` double-counted cells: every Coreograph crop contained neighbouring cores, and
each crop is segmented as its own sample. Fix it so tight arrays are tolerated, not just
slides with well-spaced cores.

## What happened in v9

- The sweep chose k=7 (68 cores, 78 expected) over k=6 (79). At k=7 neighbours merge into
  blobs; Coreograph sizes every crop from the 99th-percentile blob, so crops were 3.07 core
  diameters (D) wide and all 68 held another core.
- Cores are 1.18 D apart centre to centre. No square crop both holds a whole core and
  excludes neighbour tissue on every core.
- Neither k is clean: k=7 merges, k=6 splits some cores (1/2, 4-7) and labels only part of
  faint cores (17, 29, 69, 78).
- Coreograph's per-core masks (`masks/`) are an active contour of all tissue in the crop
  (`findCenter=False`), at 10% resolution, and nothing downstream reads them.

## Goals

- Each cell belongs to at most one core, at any core spacing.
- Crop size adapts per slide, with no new user parameter.
- The sweep stops preferring a k that loses cores.
- Every decision is visible: one overlay and one JSON per slide.

Non-goals: better core detection (sensitivity, model), fixing split cores, dearray before Ashlar.

Anti-goals: changing published core images; silently dropping tissue (clipping must warn);
any launch-time network access.

## Approaches

- **A. Detection labels grown into a partition, written as sopa's `region_of_interest`.**
  Chosen. The watershed labels already separate touching cores; growing them without
  overlap gives disjoint regions. sopa clips patches to the ROI and replaces pixels outside
  it with the channel mean, so neighbours are never segmented.
- B. Coreograph's per-core masks. Rejected: they include neighbours and are low resolution.
- C. Blank pixels outside the core in the TIFF. Rejected: alters published images and QC.

## Design

### 1. `COREOGRAPH_DETECT`: two more metrics

- `blob_radius_px`: `sqrt(maxArea / pi)` at k, so select can solve for `--buffer`.
- `crop_needed_px`: 95th percentile over cores of the grown region's largest half-extent
  from its centroid, times 2, at k.

D here is the expected diameter (`tma_core_diameter_mm`). Growth:
`skimage.segmentation.expand_labels(labels, distance=0.5 D at k)`. It stops where
regions meet, so regions stay disjoint. The 0.5 D cap is our call: k=6 labels are smaller
than faint cores, so a small cap would cut real tissue. Growth is written once and shared
with step 3.

### 2. `COREOGRAPH_SELECT`: score and buffer

- Score: `3 x count_error + diam_error + size_cv`. On v9 this picks k=6 (0.56 vs 0.76).
  Uncertain; validated by replay (Testing T2) before trusting it.
- Crop size: `min(crop_needed_px, 2 D at k)`. Buffer: `crop / (1.2 x blob_radius_px)`,
  rounded up to 2 decimals so Coreograph's `round()` never shrinks the crop.
- `selection.json` gains `buffer`; the TSV gains `buffer` and `crop_needed_px` columns.
- `conf/modules.config` uses `--buffer ${meta.dearray_buffer}`. `coreograph_args` still
  overrides everything.

### 3. New `CORE_REGIONS` (local module, one task per slide)

Inputs: the label image (the sweep's uint16 coremask for the chosen k; under
`coreograph_args`, Coreograph's uint8 `*_coremask.tif`), Coreograph's centroids, all core
TIFFs of the slide (headers only) and the stitched slide (header only).

- Scale `2^k` from the slide shape over the label shape, so the `coreograph_args` path needs
  no parsing of free-text args. D is the median detected core diameter, so this path needs
  no diameter parameter.
- Crop origin per core, reproducing Coreograph (`UNetCoreograph.py` L1121-1136): crop size
  `d` = the size that reproduces every core TIFF (a side cut by the slide edge still fixes it);
  origin = `max(0, round(c - d/2))`.
  ±1 px is harmless.
- Core N is label N (Coreograph numbers cores in label order).
- Writes per core `{core}_region.geojson` in crop pixel coordinates, clipped to the crop;
  `{slide}_core_regions.png` (regions, crop boxes, numbers); `{slide}_core_regions.json`
  (per core: origin, crop size, region area, clipped; per slide: clipped count). "Clipped"
  means the crop cuts the detected core itself (tissue lost), not just its grown margin;
  otherwise ~5% of cores would warn on every slide by design.
- Regions cannot overlap: they come from one label raster, and SET_CORE_REGION joins each
  core's contours even-odd, so holes stay holes. No overlap check or count.
- Fails if label count and centroid count differ, or if a uint8 label image is used with
  more than 255 cores. Warns per clipped core.
- Container: an existing image that has scikit-image, tifffile, shapely and matplotlib. No
  new image.

### 4. New `SET_CORE_REGION` (local module, sopa image, one task per core)

Writes the core's polygon into its SpatialData as `region_of_interest`, in full-resolution
pixels with an Identity transform, so `bin/project_channels.py` (assumes Identity) and
`bin/virtues_stats.py` (reads any transform) both read it right. If a region already exists
(`use_tissue_segmentation`), keeps the intersection; fails clearly if it is empty. Mutates the
Zarr in place, like every sopa step.

Intended side effects (user decision): projection percentiles (`PROJECT_CHANNELS`) and VirTues
tissue-pixel statistics come from the core region only, even with tissue segmentation off.

`coreograph_args` containing `--tissue` stops the run at validation: tissue mode sizes each
crop separately, so the origin rule does not hold.

### 5. Wiring and docs

Order per core: `SET_CHANNEL_NAMES` → `TISSUE_SEGMENTATION` (optional) → `SET_CORE_REGION`
(TMA only) → `PROJECT_CHANNELS` → `MAKE_IMAGE_PATCHES`. Publish the overlay and JSON under
`preprocessing/dearray/`.

Docs: `output.md` (new files; `tma_map` is Coreograph's refinement, not the region used),
`usage.md` (buffer is automatic), `CHANGELOG.md`, metro map re-render for a human look,
container manifest if a URI is added. ROADMAP: `project_channels.py` may misread sopa's
tissue ROI, which sopa stores in coarsest-level pixels with a scale (found here, not fixed).

## Testing

| Tier                | What                                                                                                                                                                                                                                                                                                                                                                                                 | Where              |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ |
| T1 pytest           | Growth on synthetic grids at spacing 1.0-1.5 D, touching cores: disjoint, each region holds its centroid and its whole label. Buffer maths, including rounding up. Score ranking on v9's five `metrics.json`. Origin reproduction against Coreograph's formula, edge cores included. uint8 >255 failure.                                                                                             | Mac                |
| T2 replay           | Run detect's region code, select and `CORE_REGIONS` logic on v9's sidecars (metrics, centroids, coremasks; KB-MB). Expect k=6, 0 overlaps, a list of clipped cores; look at the overlay.                                                                                                                                                                                                             | Mac, reads dropbox |
| T3 sopa integration | Patching with sopa 2.2.9 and segmentation with 2.3.0, as the images do: a small synthetic SpatialData with two touching "cores", ROI written by `SET_CORE_REGION`'s script, then `sopa patchify` and a dummy staining segmentation. Pixels outside the ROI are the channel mean; no cells there. Same with an existing tissue ROI (intersection). `project_channels.py` mask covers only the region. | Mac, no container  |
| T4 nf-test stub     | `tma.nf.test`: new processes run, COREOGRAPH args carry `--buffer` from selection, `coreograph_args` path, tissue segmentation on/off, `--tissue` rejected. Stubs for both new modules.                                                                                                                                                                                                              | CI                 |
| T5 cluster          | `-resume` from v9's work dir into a new outdir (user submits). The sweep re-runs (new metrics; the module change forces it). Acceptance: overlay looks right; 0 overlaps; duplicate-cell check (one-off script, not committed): map cell centroids to slide coordinates with the JSON origins, count pairs from different cores within 2 µm. Expect 0 (v9: many). Compare cells per slide with v9.   | Cluster            |
| T6 release          | exemplar-002: core count unchanged. Cell counts will move; re-baseline in its own commit with a CHANGELOG note.                                                                                                                                                                                                                                                                                      | Cluster            |

New cores renumber when k changes, so v9 and the rerun are compared by position, not core
number.

## Left to the builder

Region geometry tooling (rasterio or skimage contours); the exact image for `CORE_REGIONS`;
how detect and `CORE_REGIONS` share the growth code.
