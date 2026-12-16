# CosciaLab/histo: Output

## Introduction

This document describes the output produced by the pipeline.

## What runs

Three example routes; the metro map in the [README](https://github.com/CosciaLab/histo/blob/dev/README.md#what-it-does) draws the whole-slide and TMA ones. Everything else is
off by default. Each column's segmentation is an example: any methods and targets fit any route.

Read down a column to get one run's process list, in order. The QC steps and
`COMPARE_SEGMENTATIONS` read the store without writing to it, so they run alongside publishing.

| Station                     |              mIF slide               | WSI, background subtracted |            TMA, dearrayed             |
| --------------------------- | :----------------------------------: | :------------------------: | :-----------------------------------: |
| Segmentation                | Cellpose + InstanSeg, cells + nuclei |      Cellpose, cells       |       InstanSeg, cells + nuclei       |
| `BASICPY`                   |                  x                   |             x              |                   x                   |
| `ASHLAR`                    |                  x                   |             x              |                   x                   |
| `COREOGRAPH_DETECT`         |                                      |                            | factors 3-7, unless `coreograph_args` |
| `COREOGRAPH_SELECT`         |                                      |                            |      x, unless `coreograph_args`      |
| `COREOGRAPH`                |                                      |                            |                   x                   |
| `CORE_REGIONS`              |                                      |                            |               per slide               |
| `BACKSUB`                   |                                      |             x              |               optional                |
| `TO_SPATIALDATA`            |                  x                   |             x              |                   x                   |
| `SET_CHANNEL_NAMES`         |                  x                   |             x              |                   x                   |
| `SET_CORE_REGION`           |                                      |                            |                   x                   |
| `MAKE_IMAGE_PATCHES`        |                  x                   |             x              |                   x                   |
| `SEGMENT_PATCHES_CELLPOSE`  |          per batch × target          |         per batch          |                                       |
| `SEGMENT_PATCHES_INSTANSEG` |          per batch × target          |                            |          per batch × target           |
| `RESOLVE`                   |         per method × target          |             x              |              per target               |
| `LINK_COMPARTMENTS`         |              per method              |                            |                   x                   |
| `AGGREGATE`                 |              per method              |             x              |                   x                   |
| `WRITE_SEGMENTATIONS`       |                  x                   |             x              |                   x                   |
| `MERGE_SPATIALDATA`         |                                      |                            |                   x                   |
| `PUBLISH_SPATIALDATA`       |                  x                   |             x              |             x, per slide              |
| `QC_METRICS`                |              per method              |             x              |                   x                   |
| `QC_IMAGES`                 |              per method              |             x              |                   x                   |
| `QC_REPORT`                 |              per method              |             x              |                   x                   |
| `COMPARE_SEGMENTATIONS`     |                  x                   |                            |                                       |
| `MERGE_REPORT`              |                                      |                            |                   x                   |

Everything after `COREOGRAPH`, `BACKSUB` included, runs once per core on the TMA path, except
`CORE_REGIONS`.
`MERGE_SPATIALDATA` then puts one slide's cores back together, and `PUBLISH_SPATIALDATA`
publishes the result, so publication happens once per slide rather than once per core. The
per-core stores are not published: the merged store copies every element family and every table
out of them, prefixed by core, so publishing both would write the slide out twice.

Variations not in the table:

- `LINK_COMPARTMENTS` runs for a method with both targets (`segment_cells`, `segment_nuclei`).
  `COMPARE_SEGMENTATIONS` runs when both methods segment cells and `use_qc` is true.
- `TISSUE_SEGMENTATION` is off in all three runs. It sits before `MAKE_IMAGE_PATCHES`, and on
  a TMA before `SET_CORE_REGION`.
- `use_preprocessing = false` is a fourth entry point, for images arriving pre-stitched. It
  starts at `TO_SPATIALDATA` and skips `SET_CHANNEL_NAMES`, because such an image is assumed to
  carry its own channel names.
- Supplying illumination profiles in the samplesheet bypasses `BASICPY`.
- `preprocessing_only` ends every path at the preprocessing outputs.
- `use_projection` adds `PROJECT_CHANNELS` before `MAKE_IMAGE_PATCHES`; Cellpose segments the
  projection, and `WRITE_SEGMENTATIONS` removes it unless `keep_projection`.
- `use_he` adds an H&E track beside the mIF one: `BFTOOLS_SHOWINF`, `BIOFORMATS2RAW`,
  `RAW2OMETIFF`, `HE_DESCRIBE`, `HE_QC` and `HE_PLACE` per slide, then `HE_CROP`, `HE_REGISTER`,
  `HE_REGISTRATION_QC` and `HE_WARP` per core (or once for a whole slide). `ADD_HE` adds the
  result to each store just before QC.

## Pipeline overview

The directories listed below will be created in the results directory after the pipeline has finished. All paths are relative to the top-level results directory.

The pipeline is built using [Nextflow](https://www.nextflow.io/) and outputs the following information:

- [Preprocessing](#preprocessing) - Illumination profiles, the stitched image, and the optional background-subtracted and dearrayed images.
- [Hematoxylin and eosin](#hematoxylin-and-eosin) - With `use_he`: the converted H&E, its QC, and the registration to the mIF.
- [SpatialData directory](#spatialdata-directory) - Full [SpatialData](https://spatialdata.scverse.org/en/stable/) object with the segmented and aggregated data.
- [QC report](#qc-report) - Per-sample HTML summary of segmentation and aggregation
- [Pipeline information](#pipeline-information) - Report metrics generated during the workflow execution

### Preprocessing

<details markdown="1">
<summary>Output files</summary>

- `preprocessing/illumination/`
  - `{sample}_cycle{n}-dfp.ome.tif` and `-ffp.ome.tif`, the dark-field and flat-field profiles
    BaSiCPy wrote for each cycle. Absent for a cycle whose profiles were supplied in the
    samplesheet, since nothing was computed.
- `preprocessing/registration/`
  - `{sample}.ome.tif`, the stitched and registered mosaic from Ashlar. **This is the handoff
    boundary between the two halves of the pipeline**, and the file to inspect first when
    segmentation looks wrong.
  - `{sample}_ashlar_qc/`, Ashlar's own account of how it stitched and registered, when
    `use_qc` is true. On a TMA it is per slide, since Ashlar runs before dearraying.
    `qc.json` summarises it; `edges.csv` has one row per neighbouring tile pair in cycle 1
    (shift, error, why it was rejected), `tiles.csv` one row per tile per cycle (nominal and
    final position, residual, angle, why it was discarded), `null_errors.csv` the errors of
    random non-overlapping strips the rejection threshold comes from; `overlay_cycleN.jpg` puts
    cycle 1 in magenta over cycle N+1 in green at their final positions, beside each cycle's
    `thumb_cycleN.jpg`; `{sample}_ashlar_report.pdf` has per-tile maps; `ashlar.log` is the
    console output. Ashlar counts cycles from 0 in the JSON and CSVs; the reports count from 1.
    Written before the mosaic, so a failed write still leaves it in the task's work directory.
- `preprocessing/background_subtraction/`
  - `{sample}_backsub.ome.tif` and `{sample}_backsub.csv`. Only when `use_backsub` is true. The
    CSV is backsub's own marker sheet rather than a copy of the input: rows whose `remove` column
    was set are gone and `channel_number` is renumbered over what survives, so this is the sheet
    that describes the image everything downstream reads.
- `preprocessing/dearray/`
  - `{slide}_core001.ome.tif` and one per core, plus `masks/{slide}_core001_mask.tif`,
    `{slide}_coremask.tif`, `{slide}_tma_map.tif` and `{slide}_centroids.txt`. Only when
    `use_tma_dearray` is true. When a core is missing or two cores merged, check the sweep's
    `{slide}_sweep_overlays.png` first: its detection decides the cores. The TMA map and `masks/`
    are Coreograph's own refinement and can differ; neither is the region a core is segmented
    in, which is in `regions/`.
- `preprocessing/dearray/regions/`, with `use_tma_dearray`:
  - `{slide}_core_regions.png`: red, each detected core; cyan, the region segmented for it;
    yellow, its crop. Check this first when cells look duplicated or cut at core edges.
  - `{slide}_core001_region.json` and one per core: `core` (its number), `origin_yx` and
    `crop_hw` (the crop in slide pixels, as y, x), `clipped` (the crop cuts the detected core),
    `other_cores_in_crop` (other cores whose centre lies in the crop) and `polygons`, the region
    in the crop's pixels as [x, y] rings. Holes are rings of their own, combined even-odd: read
    the rings together, not as separate polygons.
  - `{slide}_core_regions.json`: `scale` (slide pixels per Coreograph pixel), `crop_px` (the
    side of each core's image), `median_diameter_px`, `n_cores`, `clipped`, the cores whose crop
    cuts them (also a run-log warning that points at the PNG), and `with_other_cores`.
- `preprocessing/dearray/sweep/`
  - `{slide}_sweep.tsv`: one row per downsample factor, best first, with its core count,
    median diameter, size spread, `crop_needed_px` (the crop that holds 95 % of regions whole, in
    pixels of that factor's downsampled image, like `core_px_at_k`),
    the `buffer` Coreograph would get, score and any warning. `{slide}_sweep_overlays.png` shows
    the detected cores at every factor side by side. Only without `coreograph_args`.
  - `{slide}_selection.json` (the chosen factor and buffer), and per factor
    `{slide}_k{k}_metrics.json`, `_coremask.tif`, `_centroids.txt` and `_overlay.png`.

</details>

The `_backsub` suffix appears on backsub's own two files and on the store's image element. Core
identity comes from the slide name rather than from the filename it was cut out of, so a slide
processed with and without background subtraction produces cores with matching names.

With `preprocessing_only`, these files and `pipeline_info/` are the whole output. There is no
HTML report then, so `{sample}_ashlar_qc/{sample}_ashlar_report.pdf` is where to check stitching.

### Hematoxylin and eosin

<details markdown="1">
<summary>Output files</summary>

- `he/`, per sample (the slide on a TMA):
  - `{sample}.ome.tif`: the native H&E, pyramidal RGB, unregistered. Tiles sit at the stage
    positions the `.czi` records; they are not registered to each other.
  - `{sample}.xml.gz`: the `.czi` metadata (`showinf -omexml`): scenes, pixel size, compression.
  - `{sample}_he_qc/`: GrandQC on the whole slide. `he_qc.json` has the tissue fraction and, per
    artefact class, its share of the tissue area; `mask.png` is the class per pixel at 1.5 µm/px;
    `overlay.jpg` draws the classes over the H&E.
- `registration/{slide}/placement.json` and `placement.jpg`: the coarse placement of the whole
  mIF slide on the whole H&E: `angle_deg`, `mirror`, the matrix (`reference_um_to_moving_um`),
  `score`, and the best distinct other pose's `rival_score`. `ambiguous: true` when that pose
  scored nearly as well (`gap`); the run goes on, and only the picture can settle it.
- `registration/{id}/`, per core (`{id}` the core), or once for a whole slide (the sample):
  - `crop.json`: the H&E window registered, the mIF area plus `he_margin_um`; `he_origin_px` is
    its top-left corner in the native H&E. `outside_he: true` when the mIF area maps outside the
    H&E: registration then fails and `he` is white.
  - `registration/registration.json`: `status` (`ok` or `failed`), `error`, the `stages`
    written, VALIS version, `rigid: "given"` (the placement, not refined), image sizes
    (`processed_px`, `nonrigid_px`), `micro` (`null` on a core; on a whole slide `requested`,
    `target_um`, `micro_px`, the field's pixel size, or `skipped` and why), `hematoxylin` (the H&E's
    measured `glass` brightness and `h_max` ceiling, or `skipped` when the crop had no stain to
    measure and VALIS's default optical density was used), minutes and peak memory.
  - `registration/maps/{stage}/mif_to_he` and `he_to_mif`: one map per stage in both
    directions, `.json` (3 × 3 matrix) for `placement` and `rigid`, `.npz` (point map on a 5 µm
    grid) for `nonrigid` and `micro`.
  - `registration_qc/`: `summary.json` (`stage_used`, and per stage the landmark median
    `auto_landmark_median_um`, found `auto_landmark_n` of `auto_landmark_tried`), `overview.jpg` and
    `crops.jpg`.
  - `he_warp.json`: the stage the store's `he` went through (`stage_used`), the registration's
    outcome (`registration`: `ok`, `failed` or `did_not_finish`), N, its pixel size and shape.

</details>

Stages, coarse to fine: `placement`; `rigid`, the same placement as VALIS applies it, not
refined; `nonrigid`, on images of at most 4000 px across the tissue; and `micro`, on a whole slide
only, at the coarser of the two pixel sizes. Micro is skipped, and recorded, when non-rigid was
already as fine as that. The warp uses the finest that exists.
A failed registration keeps the stages it finished; one that did not finish (killed or crashed;
see the `HE_REGISTER` task log) publishes no `registration/` or `registration_qc/`, and its core
falls back to the placement.
Either way the store gets `he`, and the QC report names the stage used.

Maps are in µm, (x, y), with 0 at the centre of the top-left pixel: mIF pixel index ×
`pixel_size`, and H&E crop pixel index × the H&E pixel size.

GrandQC ([Weng et al. 2024](https://doi.org/10.1038/s41467-024-54769-y)) is a deep-learning
model that finds tissue on an H&E slide and marks artefacts: folds, dark spots and foreign
objects, pen, air bubbles and slide edges, and out-of-focus areas. It was validated on Leica and
Hamamatsu scans, not on Zeiss scans or on H&E stained after mIF, so read its numbers as a guide.
Its licence, CC BY-NC-SA 4.0, allows non-commercial use only.

Registration QC is automatic and descriptive: landmarks found by matching mIF nuclei to
hematoxylin (the median error per stage), where the map folds over (`folded_tissue_percent`),
and the 95th percentile of the mIF → H&E → mIF round trip. Landmarks miss errors larger than
their search window, so these are indicators. Accuracy needs landmarks drawn by hand in QuPath
on the mIF image registered (`preprocessing/dearray/{slide}_coreNNN.ome.tif` on a TMA, else
`preprocessing/registration/{sample}.ome.tif`; a `_backsub` image has the same pixels) and on the
native `he/{sample}.ome.tif`, then `tools/he_landmark_error.py registration/{id} mif.geojson
he.geojson`. It reads both pixel sizes and the crop's origin in the native H&E from `crop.json`.

### SpatialData directory

<details markdown="1">
<summary>Output files</summary>

- `{sample}.zarr/`, per method `{m}` (`cellpose`, `instanseg`):
  - `images/`: the image. With `keep_projection`, also `<image>_projected`: the `nuclear` and
    `cell` channels Cellpose segmented, at full resolution.
  - `shapes/region_of_interest`: where segmentation ran. The tissue outline with
    `use_tissue_segmentation`; on a TMA, the core's region, cut to the tissue outline when tissue
    segmentation ran, which is then kept as `region_of_interest_tissue`.
  - `shapes/{m}_cells` (`segment_cells`): cell polygons, indexed by cell id.
  - `shapes/{m}_nuclei` (`segment_nuclei`): nucleus polygons. With both targets, its
    `linked_cell_id` names the cell holding at least half of the nucleus; null if none.
  - `shapes/{m}_cytoplasm` (both targets): each cell minus its linked nuclei, for cells with
    non-empty cytoplasm only, indexed by their cell ids.
  - `tables/{m}_table`: one row per cell, or per nucleus in a nuclei-only run. Below.
  - `tables/{m}_nimbus` (`use_nimbus`): Nimbus scores, one row per cell. See [Nimbus scores](#nimbus-scores).
  - `tables/{m}_virtues` (`use_virtues`): VirTues embeddings, one row per cell. See [VirTues embeddings](#virtues-embeddings).
  - `shapes/virtues_niches`, `tables/virtues_niches_table`, `tables/virtues_tissue` (`use_virtues`): 128 µm tissue squares and their embeddings, and one embedding per store.
  - `images/he` (`use_he`): the H&E registered onto the mIF. See [The `he` image](#the-he-image).
- `{slide}_merged.zarr/` and `{slide}_merge_manifest.json`
  - **Dearrayed slides only**, instead of per-core stores: every core's elements in one store,
    and the manifest of what was merged.

</details>

The `{sample}.zarr` directory contains a [SpatialData](https://spatialdata.scverse.org/en/stable/) object, where the `sample` name is either (i) specified by the samplesheet, or (ii) based on the name of the corresponding input directory.

Shapes and tables named `{cellpose,instanseg}_{cells,nuclei,cytoplasm,table}` belong to the
pipeline: each run replaces those it writes and removes the rest, logging each. With `use_he`,
so does the image `he`. Do not give your own elements these names.

Cell ids are `{image}_{m}_cells_{n}` (`{image}_{m}_nuclei_{n}` for nuclei), unique within a
store: the shapes' index and the table's `obs_names` and `obs['cell_id']` are the same ids.
napari-spatialdata (up to 0.7.4) cannot show shapes with string ids
([#122](https://github.com/CosciaLab/histo/issues/122), which gives a workaround).
`{m}_table` holds:

- `X`: the statistics per marker over the whole cell (the nucleus in a nuclei-only run), after
  `expand_radius_ratio` if set, float32. `var_names` are `{marker}_{statistic}` (`CD3_mean`);
  `var` has columns `marker` and `statistic`. Statistics are set by `quantification_statistics`
  (default `mean,median,std`); `std` is the population SD.
- `layers['nucleus']`, `layers['cytoplasm']` (both targets): the same `var` over the cell's
  nucleus compartment (its linked nuclei, clipped to the cell) and over its cytoplasm.
- `obs`: `region` (`{m}_cells`, or `{m}_nuclei`), `cell_id`, `slide`, and `core_id` on a
  dearrayed TMA. Shape features of the unexpanded polygon, in px and px²: `cell_area`,
  `cell_perimeter`, `cell_circularity` (NaN below 30 px²), `cell_solidity`, `cell_eccentricity`,
  `cell_major_axis_length`, `cell_minor_axis_length`. With both targets also `n_nuclei` (linked
  nuclei), `nucleus_id` (the largest), `cytoplasm_area`, the same seven as `nucleus_*` over the
  nucleus compartment, and `nc_ratio` (`nucleus_area / cell_area`). A nuclei-only run has
  `nucleus_*` for its own rows and no `cell_*`.
- `obsm['spatial']`: centroids of the unexpanded cells.
- `uns['quantification']`: `statistics`, `tile_size` and `max_window_px`, the largest read window.
- `uns['segmentation']`: the settings each segmentation was requested with, keyed by name
  (`{m}_cells`, `{m}_nuclei`). Unset options are absent; sopa's defaults applied.
  `{m}_kwargs` is kept as given, as text, in `method_kwargs_extra`. Lists such as `channels`
  read back as numpy arrays of `StringDType`, not Python lists.

NaN means "not measured", 0 means "measured, nothing there":

| Cell                   | `layers`                   | `nucleus_area` | `cytoplasm_area` |
| ---------------------- | -------------------------- | -------------- | ---------------- |
| No linked nucleus      | `nucleus`, `cytoplasm` NaN | 0              | NaN              |
| Nuclei fill the cell   | `cytoplasm` NaN            | > 0            | 0                |
| Covers no pixel centre | `X` and both layers NaN    |                |                  |

Without a linked nucleus, the other `nucleus_*` shape columns and `nc_ratio` are NaN.

Cells are never dropped.

To select one statistic:

```python
adata[:, adata.var.statistic == "median"]
```

`slide` and `core_id` say where cells came from: `slide` is the sample name from the
samplesheet, `core_id` the core (e.g. `TMA01_core001`). Runs without dearraying have no
`core_id` column. Ids may repeat across stores, so keep these columns when concatenating tables
of several stores, and make `obs_names` unique (e.g. `anndata.concat(..., index_unique="-")`).

Refer to the [SpatialData docs](https://spatialdata.scverse.org/en/stable/) for usage details, or to the [documentation of `sopa` as a Python package](https://prism-oncology.github.io/sopa/).

`PUBLISH_SPATIALDATA` copies the store here, and exists only for that: it runs after the last
step that writes to the store.

#### Nimbus scores

`use_nimbus` adds `tables/{m}_nimbus` for each method: the same cells as `{m}_table`, one column per
marker, each value a confidence in [0, 1] that the marker is positive in that cell.

```python
sdata["cellpose_nimbus"][:, "CD3"].X
```

- `X`: float32, cells by markers. NaN for a channel with no nonzero pixel, or a cell covering no
  pixel centre.
- `var_names`: the marker names, in `nimbus_channels` order when given, else marker-sheet order.
- `obs`: `region`, `slide`, `core_id` and `cell_id` where present, copied from `{m}_table`.
- `uns['nimbus']`: how the scores were made.

| `uns['nimbus']` key | Meaning                                                                                                                                 |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `nimbus_version`    | Nimbus-Inference version.                                                                                                               |
| `weights`           | Weights file.                                                                                                                           |
| `weights_sha256`    | sha256 of the weights file.                                                                                                             |
| `channels`          | Markers scored.                                                                                                                         |
| `factors`           | Per-channel normalisation factor (0.999 quantile).                                                                                      |
| `unscored`          | Channels with no nonzero pixel; their columns are NaN.                                                                                  |
| `pixel_size`        | µm per pixel given by `pixel_size`.                                                                                                     |
| `model_um_per_px`   | µm per model pixel (1.0). Provisional; see [decisions](https://github.com/CosciaLab/histo/blob/dev/docs/decisions.md#learned-features). |
| `magnification`     | `10 * model_um_per_px / pixel_size`.                                                                                                    |
| `tile_size`         | Tile edge, in image pixels (2048 model pixels).                                                                                         |
| `margin`            | Context added around each tile, in image pixels.                                                                                        |
| `halo`              | Model halo measured at start-up, in model pixels.                                                                                       |
| `min_window`        | Smallest window, in image pixels (1056 model pixels).                                                                                   |
| `test_time_aug`     | Always `true`.                                                                                                                          |
| `device`            | `cpu` or `cuda`.                                                                                                                        |

The same keys are published as `learned_features/{sample}_{m}_nimbus.json`, so provenance can be read without
opening the store.

#### VirTues embeddings

`use_virtues` adds three kinds of table, each row a 512-number embedding:

- `tables/{m}_virtues`, for each method: the same cells as `{m}_table`.
- `shapes/virtues_niches` and `tables/virtues_niches_table`: non-overlapping 128 × 128 µm squares
  with at least 30% tissue, one row each, with `tissue_fraction` in `obs`. Neither exists when no
  square qualifies.
- `tables/virtues_tissue`: one row per store (a core on a TMA, else the image): the mean of the kept
  squares, with `n_niches` in `obs`. NaN when no square is kept, or when tissue segmentation found no
  tissue in the store; its cells are still embedded.

```python
sdata["cellpose_virtues"].X  # cells x 512, float16
```

- `X`: float16. NaN for a cell covering no pixel at 1 µm/px, counted in `n_cells_without_pixel`.
- `var_names`: `virtues_0` to `virtues_511`. The columns have no marker meaning.
- `obs`: `region`, `slide`, `core_id` and `cell_id` where present, copied from `{m}_table`. The
  cell table's region is `{m}_cells` and its instance key `cell_id`; the squares' is `niche_id`.
- `uns['virtues']`: how the embeddings were made, the same on all of them.

| `uns['virtues']` key     | Meaning                                                                |
| ------------------------ | ---------------------------------------------------------------------- |
| `virtues_commit`         | VirTues code commit.                                                   |
| `weights`                | Weights file (`sp32`).                                                 |
| `weights_sha256`         | sha256 of the weights file.                                            |
| `esm_model`              | ESM-2 model that embeds each marker's sequence.                        |
| `uniprot_release`        | UniProt release of the sequences.                                      |
| `channels`               | Marker name to `uniprot_id`, for channels embedded.                    |
| `unembedded`             | Channels without an ID, left out.                                      |
| `stats`                  | Per marker: `uniprot_id`, `cap`, `mean`, `sd`, `tissue_pixels`.        |
| `pixel_size`             | µm per pixel given by `pixel_size`.                                    |
| `model_um_per_px`        | µm per model pixel (1.0).                                              |
| `crop_size`, `crop_step` | Crop edge (128) and step between a cell's crops (42), in model pixels. |
| `patch_size`             | Patch edge (8), in model pixels.                                       |
| `padding`                | Zeros added round the image edge (120), in model pixels.               |
| `tile_size`              | Tile edge (2048), in model pixels.                                     |
| `batch_size`             | Crops per GPU batch.                                                   |
| `device`                 | `cuda`.                                                                |
| `n_cells`                | Cells per method.                                                      |
| `n_cells_without_pixel`  | Cells per method with a NaN row.                                       |
| `n_niches_kept`          | Squares kept.                                                          |
| `n_niches_dropped`       | Squares dropped for too little tissue.                                 |

Also published to `learned_features/`: `{sample}_virtues.json` with these keys, and, unless
`virtues_stats` is given, `{slide}_virtues_stats.json` with the statistics computed, one per slide.

#### The `he` image

`use_he` adds `images/he`: the H&E warped onto the mIF pixel grid, so it lines up with the mIF
image and every shape in `global`. N is the smallest integer with mIF µm/px ÷ N ≤ H&E µm/px
(0.325 µm mIF against 0.22 µm H&E gives N = 2), so the H&E keeps its resolution.

| Property        | Value                                                                             |
| --------------- | --------------------------------------------------------------------------------- |
| Shape and dtype | (3, N·H, N·W), uint8, for an H × W mIF image                                      |
| Channels        | `r`, `g`, `b`                                                                     |
| To `global`     | `Scale([1/N, 1/N])` on y, x: the mIF pixel grid                                   |
| Pyramid         | `scale_factors` [N, 2, 2, …]: level 1 is on the mIF pixels, an N × N block mean   |
| Outside the H&E | white (255), as are unscanned (pure black) areas of the H&E                       |
| Map used        | the finest registration stage there is; `registration/{id}/he_warp.json` names it |

On a TMA the merged store holds `{core_id}__he`. Each pyramid level is rounded down to uint8,
and the rounding adds up level by level, so coarse levels can be a few grey levels darker.

Downstream pitfalls:

- `rasterize`, `transform` and `spatialdata.aggregate` point-sample, so they are off by
  (N−1)/(2N) mIF px. Use pyramid level 1 or a block mean.
- `aggregate` on a store read back from disk raises on `Scale(c,y,x)` vs `(y,x)`
  (spatialdata #1205, open).
- Pixel parameters for H&E models (diameter, patch width) scale by N.
- Shapes from H&E models should be written in `global` with `Identity`.

```python
he_on_mif = sdata["he"]["scale1"]["image"]  # (3, H, W), on the mIF pixels; N > 1 only
```

#### From 1.x

| 1.x                                                  | 2.0                                          |
| ---------------------------------------------------- | -------------------------------------------- |
| `tables/table`                                       | `tables/{m}_table`                           |
| `shapes/cellpose_boundaries`, `instanseg_boundaries` | `shapes/{m}_cells`                           |
| `qc/{sample}_qc.json`, `_qc_report.html`             | `qc/{sample}_{m}_qc.json`, `_qc_report.html` |
| `qc/{sample}_qc_images/`                             | `qc/{sample}_{m}_qc_images/`                 |
| `qc/{slide}_slide_report.html`                       | `qc/{slide}_{m}_slide_report.html`           |
| `obs_names` renumbered by sopa                       | the cell ids of the shapes                   |
| a cell covering no pixel centre: `X` 0               | NaN                                          |

Removed parameters stop the run at startup: `use_stardist` and every StarDist option,
`instanseg_target` (use `segment_cells`, `segment_nuclei`), `min_intensity_ratio`,
`technology` and `aggregate_channels`. Cells crossing an image chunk edge were measured with a
shifted mask in 1.x, so their intensities change ([CHANGELOG](https://github.com/CosciaLab/histo/blob/dev/CHANGELOG.md)).

#### From 2.x

- `obs['area']` is `obs['cell_area']` (`nucleus_area` in a nuclei-only run).
- Columns are per statistic: `adata[:, "CD3"]` is `adata[:, "CD3_mean"]`.
- `X` and the layers are float32.

### QC report

<details markdown="1">
<summary>Output files</summary>

- `qc/{sample}_{method}_qc.json`
  - Every QC metric as machine-readable JSON. **This is the file an unattended run should
    read.** Per-channel intensity statistics measured on every pixel of the full-resolution
    image, cell-area distribution and the count below a degenerate-cell threshold, channel-name
    agreement between the image, the table and the marker sheet, cells per segmentation patch,
    and — when background subtraction ran — the same channel statistics from before
    subtraction, so the two can be compared. That comparison is available on dearrayed slides
    too: `COREOGRAPH` runs before `BACKSUB`, so every core is subtracted on its own and keeps
    an unsubtracted twin of matching shape. With both targets, `linking`: cells by number of
    nuclei (0, 1, 2+), unlinked nuclei and cells without cytoplasm. With `use_he`, `he`: the
    H&E's GrandQC artefact shares, placement, registration status and automatic registration QC
    (see [H&E](#hematoxylin-and-eosin)). It sets no thresholds and
    returns no exit code: the numbers that would justify a threshold need more than one dataset
    behind them.
  - Keys: `sample`, `table`, `store`, `image_element`, `image` (shape, dtype, pyramid levels),
    `cells` (area distribution, `n_cells`, degenerate counts), `channels` (`table_names`,
    `image_names`, `table_matches_image`; with a marker sheet `matches_marker_sheet`, `roles`,
    `compartments`, `channels_without_role`; `per_channel` statistics keyed by `image_names`, each
    with a `before` twin after backsub), `before`, `backsub_cells`, `cycle_ratio` (`available`,
    else a `reason`), `region`, `linking`, `patches` (`null` when the image was not tiled), and
    with their options `nimbus`, `virtues` and `he`.
  - Background subtraction: `before.matched_by` is `"name"` when the original marker sheet was
    staged (channels paired by `marker_name`), else `"position"`; `before.removed` lists the
    channels backsub dropped, which are not compared. `backsub_cells` holds, for up to 10,000
    cells (fixed seed) in up to 25 windows of 1024 px, each subtracted channel's mean inside
    the same polygon before and after: `median_before`, `median_after`, `fraction_zero_after`,
    and `hist2d`, a 32 × 32 histogram of `log1p` means (rows after, columns before) up to
    `log1p_upper`, whose last bin holds everything above. Absent when no channel has a
    `background`, when channels were paired by position, or when `before` holds an `error`
    (the sheet and the image disagree); `before.removed` too is only there when paired by name.
    `{"error": "<Type>: <message>"}` when it could not be measured (e.g. the two images' grids
    differ), with one line in the task's stderr; the run goes on.
  - `region`, on a TMA core: its `{core}_region.json` without the polygons.
- `qc/{sample}_{method}_qc_report.html`
  - The same metrics rendered for a person, plus the images, in one tab per step: Overview
    (cell count, tiles, integrity checks; each other tab adds its own checks here, except
    Preprocessing, whose Ashlar rows stay in its tab),
    Preprocessing (BaSiC profiles and Ashlar's QC; whole-slide images only), Dearray (TMA cores:
    this core's crop and region), Background (per subtracted channel: whole image and two zooms
    before and after on shared display bounds, and the per-cell density plot), Segmentation
    (cell area, cells per patch, the whole image with the segmented region, outline crops, the
    projection inside the crops, a link to the comparison page), H&E (with `use_he`) and Features
    (channels, zero pixels, cycle ratio, nuclei per cell, Nimbus, VirTues). A tab with nothing to
    show is left out; a tab that fails shows its error in place and adds a critical row to
    Overview. Self-contained: no external scripts, fonts or network access. Images are
    JPEG; a page over 20 MB has its images shrunk to aim below it, never failed, with a note
    saying so. Most charts have a table view beneath them.
  - Status rows: ✓ passed; ⚠ a warning, for something to look at that the run tolerates (a
    registration that fell back, channels paired by position, a failed optional section); ✗ a
    check that failed, which may still be harmless (one cell below 10 px², one rejected tile pair
    at the tissue edge): read its detail before acting. No row stops the run.
  - The Preprocessing tab shows "Not computed: Ashlar QC schema N" when the Ashlar image wrote
    QC this report cannot read: the cached Ashlar image is not the one this pipeline version
    pins (`containers.tsv`).
- Stitching and registration QC
  - Not copied into `qc/`: the report's Preprocessing tab (on a TMA, the slide report's) reads
    `preprocessing/registration/{sample}_ashlar_qc/` (above) and links to its PDF. It shows
    whether every tile pair aligned, whether the mosaic is one connected piece, how many tiles
    each cycle discarded and why, the residual misalignment per cycle, and the cycle overlays.
    See [usage.md](usage.md#when-stitching-or-registration-looks-wrong) for what to change.
- `qc/{sample}_projection.png` and `qc/{sample}_projection.json`
  - **With `use_projection` only.** The two channels Cellpose segmented, downsampled, nuclear in
    magenta and cell in green; and the markers in each, their rescaling bounds, the share of
    pixels in which each is the brightest (`win_share`), and the method. `dominant` lists any
    marker brightest in over half of a channel, which then decides that channel alone; the task
    log warns about it too. The projection is removed from the store unless `keep_projection`.
- `qc/{sample}_{method}_qc_images/`
  - The JPEGs the report embeds, kept as files so they can be used on their own, indexed by
    `qc_images.json`: `crops` (outlines in red), `overview` (the nuclear stain at a coarse
    level, the store's `region_of_interest` outlined in yellow, with `scale` and
    `region_area_px` in full-resolution pixels), `backsub` (per subtracted channel: thumbnails
    and two zooms before and after, with their shared display bounds) and `projection` (the
    projected channels rebuilt inside the crop windows, from `{sample}_projection.json`; Cellpose
    only). `backsub` and `projection` are present only when their inputs were. `overview`,
    `backsub` or `projection` holds `{"error": "<Type>: <message>"}` when it could not be drawn;
    the report shows it as a warning. Absent when `use_qc_images: false`.
- `qc/{slide}_{method}_slide_report.html`
  - **Dearrayed slides only.** The entry point on a TMA: one page for the whole slide, from the
    per-core metrics and the slide's own files, in the same tabs. Overview: totals, the
    integrity checks rolled up (a check passes only when every core passes; the others are
    named) and a link to every core's report, which links back. Preprocessing: BaSiC and Ashlar
    for the slide. Dearray: the Coreograph sweep with the chosen factor and buffer, the core
    regions overlay, and per core its crop size, whether the crop clips it, and other cores'
    centres inside its crop; a note says `tma_map` is Coreograph's per-core refinement, not the
    sweep's detection. Background: the share of cells pushed to zero, cores × channels, with the
    zero-pixel table below. Segmentation: cells per core. H&E: the whole-slide placement,
    GrandQC and the per-core registration table. Features: mean intensity per channel, one
    column per core, which a core's own page cannot compare, and each core's nuclear stain
    across cycles. Same 20 MB aim as the core reports. Core detail (crops, per-channel
    histograms, patch layout) stays in the core's report.
- `qc/{sample}_comparison.json` and `qc/{sample}_comparison.html`
  - **When both methods segment cells, with `use_qc`.** On a TMA, one per core
    (`{core}_comparison.*`), linked from that core's reports, not from the slide report. Its
    images are not shrunk. Cell counts, median areas (px²), the share of each
    method's cells matched one-to-one at IoU ≥ 0.5, and both outlines on the same three crops
    across the density range. Keys are listed in `bin/compare_segmentations.py`.

</details>

The QC report is produced per sample and method (`cellpose`, `instanseg`), which on a dearrayed
slide means per core and method. `use_qc: false`
skips it entirely; `use_qc_images: false` keeps the metrics and the charts but drops the
images, which are the slow part. Tuning (crop size and count for `QC_IMAGES`; cells and windows
for the per-cell background comparison in `QC_METRICS`) goes through `ext.args` in
`conf/modules.config` rather than through pipeline parameters.

> [!NOTE]
> Booleans cannot be switched off from the command line, and the pipeline now stops at startup
> rather than doing the opposite of what was asked. `--use_qc false` used to enable QC: Nextflow
> reads the flag on its own, sets it true, and throws the `false` away before any pipeline code
> runs. Set booleans in a params file (`use_qc: false`), which is where a real boolean survives.
> A bare flag still works to switch one on. This applies to every boolean the pipeline has, not
> only these two.

Upstream nf-core/sopa also produced a `{sample}.explorer/` directory holding a Xenium Explorer
bundle and a standalone `adata.h5ad`. **This pipeline does not export to Xenium Explorer.** The
cell tables are inside `{sample}.zarr` under `tables/`, and can be pulled out with
`spatialdata.read_zarr(...).tables`.

### Pipeline information

<details markdown="1">
<summary>Output files</summary>

- `pipeline_info/`
  - From Nextflow: `execution_report_{ts}.html`, `execution_timeline_{ts}.html`,
    `execution_trace_{ts}.txt` and `pipeline_dag_{ts}.html`.
  - `histo_software_versions.yml`, every tool version, and `params_{ts}.json`, the parameters used.
  - `pipeline_report.html` and `.txt`, only when `email` or `email_on_fail` is set.

</details>

[Nextflow](https://www.nextflow.io/docs/latest/tracing.html) provides excellent functionality for generating various reports relevant to the running and execution of the pipeline. This will allow you to troubleshoot errors with the running of the pipeline, and also provide you with other information such as launch commands, run times and resource usage.
