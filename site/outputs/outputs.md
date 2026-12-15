# Outputs

What a finished run leaves in `--outdir`, and which parameters change it.

```text
<outdir>/
├── preprocessing/
│   ├── illumination/            illumination profiles, per cycle
│   ├── registration/            {sample}.ome.tif, the stitched image; {sample}_ashlar_qc/
│   ├── background_subtraction/  with use_backsub
│   └── dearray/                 with use_tma_dearray
├── he/                          with use_he: the H&E as scanned, and its artefact check
├── registration/                with use_he: how the H&E was lined up, per core
├── {sample}.zarr/               the SpatialData store: image, cell outlines, cell table
├── qc/                          QC reports, metrics, images
└── pipeline_info/               Nextflow reports, tool versions, parameters used
```

% source: docs/output.md#pipeline-overview
% source: conf/modules.config:15-166
% source: modules/local/publish_spatialdata/main.nf:5

On a TMA, `{slide}_merged.zarr/` and `{slide}_merge_manifest.json` take the place of per-core
stores. With `preprocessing_only`, `preprocessing/` and `pipeline_info/` are the whole output.

% source: docs/output.md#spatialdata-directory
% source: docs/output.md#preprocessing

File by file:

- [Preprocessing](preprocessing.md): profiles, the stitched image, subtracted and dearrayed images.
- [QC files](qc.md): what each file in `qc/` holds.
- [Plots and reports](reports.md): how to read the reports, which viewer to use, common failures.
- [The Zarr store](zarr.md): the cells, outlines and measurements, and how to keep the store
  healthy.
- [H&E registration](../modules/he-registration.md#outputs): what is in `he/` and
  `registration/`.

`pipeline_info/` holds Nextflow's execution report, timeline and trace, the software versions
(`histo_software_versions.yml`) and the parameters of the run (`params_{timestamp}.json`). Keep
it with the results: it says how they were made.

% source: docs/output.md#pipeline-information

## What changes the outputs

Which parameter adds, removes or changes what, in `--outdir` and in the store. `{m}` is
`cellpose` or `instanseg`; `<image>` is the image element. Defaults are on the
[parameters](../inputs/parameters-full.md) page.

| Parameter                                                                                                                  | Effect on outdir                                                                                                                                                                                           | Effect on the store                                                                                                                                                                                                                           |
| -------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`use_preprocessing`](../inputs/parameters-full.md#use_preprocessing)                                                      | False: no `preprocessing/` and no Ashlar QC.                                                                                                                                                               | False: channel names are the image's own; the marker sheet does not rename them.                                                                                                                                                              |
| [`preprocessing_only`](../inputs/parameters-full.md#preprocessing_only)                                                    | Only `preprocessing/` and `pipeline_info/`; Ashlar's QC still with `use_qc`.                                                                                                                               | No store.                                                                                                                                                                                                                                     |
| [`use_backsub`](../inputs/parameters-full.md#use_backsub)                                                                  | Adds `preprocessing/background_subtraction/{sample}_backsub.ome.tif` and `.csv`. The QC JSON adds channel statistics from before subtraction.                                                              | The image is the subtracted one, named `{sample}_backsub`, so cell ids start with it. Channels marked `remove` are gone.                                                                                                                      |
| [`use_tma_dearray`](../inputs/parameters-full.md#use_tma_dearray)                                                          | Adds `preprocessing/dearray/`, and `dearray/sweep/` unless `coreograph_args` is set. One QC report per core and method, plus `qc/{slide}_{m}_slide_report.html`.                                           | `{slide}_merged.zarr` and `{slide}_merge_manifest.json` instead of per-core stores. Elements are named `{core_id}__{name}`, e.g. `TMA01_core001__cellpose_table`, except an image already named after the core; tables gain `obs['core_id']`. |
| [`use_tissue_segmentation`](../inputs/parameters-full.md#use_tissue_segmentation)                                          | None.                                                                                                                                                                                                      | Adds `shapes/region_of_interest`; `image_patches` covers only the tissue.                                                                                                                                                                     |
| [`use_gpu`](../inputs/parameters-full.md#use_gpu)                                                                          | None.                                                                                                                                                                                                      | None, apart from `gpu: true` in each entry of `uns['segmentation']`.                                                                                                                                                                          |
| [`use_projection`](../inputs/parameters-full.md#use_projection)                                                            | Adds `qc/{sample}_projection.png` and `.json`.                                                                                                                                                             | Cellpose segments `<image>_projected`, which is then deleted unless `keep_projection`.                                                                                                                                                        |
| [`keep_projection`](../inputs/parameters-full.md#keep_projection)                                                          | None.                                                                                                                                                                                                      | Keeps `images/<image>_projected`, channels `nuclear` and `cell`.                                                                                                                                                                              |
| [`use_he`](../inputs/parameters-full.md#use_he)                                                                            | Adds `he/` and `registration/`. The QC JSON adds an `he` block; the report an H&E section.                                                                                                                 | Adds `images/he`, the H&E lined up with the mIF; `{core_id}__he` on a TMA.                                                                                                                                                                    |
| [`use_cellpose`](../inputs/parameters-full.md#use_cellpose), [`use_instanseg`](../inputs/parameters-full.md#use_instanseg) | With `use_qc`, one `qc/{sample}_{m}_qc.json` and `_qc_report.html` per method, and `_qc_images/` with `use_qc_images`; with both methods segmenting cells, also `qc/{sample}_comparison.json` and `.html`. | Shapes `{m}_*` and `tables/{m}_table` per method.                                                                                                                                                                                             |
| [`segment_cells`](../inputs/parameters-full.md#segment_cells)                                                              | False: no `qc/{sample}_comparison.*`.                                                                                                                                                                      | Adds `shapes/{m}_cells`; table rows are cells. False: rows are nuclei, with `nucleus_*` columns and no `cell_*`.                                                                                                                              |
| [`segment_nuclei`](../inputs/parameters-full.md#segment_nuclei)                                                            | With `segment_cells`: the QC JSON adds `linking`.                                                                                                                                                          | Adds `shapes/{m}_nuclei`. With `segment_cells` also `shapes/{m}_cytoplasm`, `linked_cell_id` on the nuclei, table layers `nucleus` and `cytoplasm`, and `obs` columns `n_nuclei`, `nucleus_id`, `cytoplasm_area`, `nucleus_*`, `nc_ratio`.    |
| [`quantification_statistics`](../inputs/parameters-full.md#quantification_statistics)                                      | None.                                                                                                                                                                                                      | One table column per marker and statistic, `{marker}_{statistic}`; also listed in `uns['quantification']`.                                                                                                                                    |
| [`expand_radius_ratio`](../inputs/parameters-full.md#expand_radius_ratio)                                                  | None.                                                                                                                                                                                                      | `X` is measured over the expanded cells. Layers, shape features and `obsm['spatial']` use the unexpanded ones.                                                                                                                                |
| [`use_qc`](../inputs/parameters-full.md#use_qc)                                                                            | False: no QC reports or metrics in `qc/`, and no `{sample}_ashlar_qc/`.                                                                                                                                    | None: QC only reads the store.                                                                                                                                                                                                                |
| [`use_qc_images`](../inputs/parameters-full.md#use_qc_images)                                                              | False: no `qc/{sample}_{m}_qc_images/`; the report keeps metrics and charts, without pictures.                                                                                                             | None.                                                                                                                                                                                                                                         |
| [`publish_dir_mode`](../inputs/parameters-full.md#advanced-and-nf-core-parameters)                                         | How every file reaches `outdir`: `copy` (default), `copyNoFollow`, `move`, `link`, `symlink` or `rellink`. `symlink` and `rellink` point into `work/` and break when it is cleaned.                        | The store is published the same way.                                                                                                                                                                                                          |

% source, row by row:
% use_preprocessing: workflows/histo.nf:49-64 (preprocessing only when true), workflows/histo.nf:73-80 (SET_CHANNEL_NAMES only with it), workflows/histo.nf:112-114 (no Ashlar QC otherwise), docs/output.md:50-52
% preprocessing_only: workflows/histo.nf:66-67, docs/output.md:115-116, nextflow_schema.json:54-57
% use_backsub: conf/modules.config:37-47, subworkflows/local/preprocess_images/main.nf:112-126,135-137, workflows/histo.nf:119-121, modules/local/set_channel_names/main.nf:20, docs/output.md:92-96,144,229-230
% use_tma_dearray: conf/modules.config:49-78,132-149, subworkflows/local/preprocess_images/main.nf:56-105, workflows/histo.nf:137-170, bin/merge_spatialdata.py:4,105, docs/decisions.md#the-tma-path, modules/local/aggregate/main.nf:20-21, docs/output.md:97-107,132-134,154,259-268,276-277
% use_tissue_segmentation: workflows/histo.nf:82-88, bin/project_channels.py:27, site/modules/tiling.md#in-this-pipeline (no publishDir for TISSUE_SEGMENTATION in conf/modules.config)
% use_gpu: modules/local/utils.nf:108,128, bin/aggregate_compartments.py:194-196, docs/output.md:163-164 (no publishDir in conf/gpu.config)
% use_projection: workflows/histo.nf:92-99, modules/local/utils.nf:75, conf/modules.config:89-110, bin/project_channels.py:4-6, docs/output.md:250-255
% keep_projection: conf/modules.config:89-92, bin/write_segmentations.py:88-94,146-147, docs/output.md:124-125
% use_cellpose, use_instanseg: modules/local/utils.nf:83-131, subworkflows/local/qc/main.nf:41-46, workflows/histo.nf:126-132, conf/modules.config:113-166, bin/write_segmentations.py:10-11,26,57-59, docs/output.md:140-142,224-272
% segment_cells: modules/local/utils.nf:59-68, workflows/histo.nf:128-129, modules/local/aggregate/main.nf:22-24, docs/output.md:126,131,154-160
% segment_nuclei: subworkflows/local/segmentation/main.nf:121-149, bin/link_compartments.py:1-9, modules/local/aggregate/main.nf:25-27, docs/output.md:127-130,152-160,232-233
% quantification_statistics: conf/modules.config:84, bin/aggregate_compartments.py:199-207, docs/output.md:148-151,162
% expand_radius_ratio: conf/modules.config:83, bin/aggregate_compartments.py:302-306,344, docs/output.md:148-149,155-161
% use_qc: workflows/histo.nf:116-133, conf/modules.config:29, nextflow_schema.json:480-485, docs/output.md:82-83,277-278
% use_qc_images: subworkflows/local/qc/main.nf:51-58, conf/modules.config:121-130, docs/output.md:256-258,277-279
% use_he: conf/modules.config:80-141, bin/add_he.py, docs/output.md#hematoxylin-and-eosin, docs/output.md#the-he-image
% publish_dir_mode: conf/modules.config (mode on every publishDir), modules/local/publish_spatialdata/main.nf:5, nextflow.config:97,124, nextflow_schema.json:173-181, https://www.nextflow.io/docs/latest/reference/process.html#publishdir

Booleans are switched off in a params file, not on the command line; see
[Parameters](../inputs/parameters.md).

% source: docs/output.md:283-289

A rerun with `-resume` and different parameters can leave the store out of step with them; see
[Resume a run](../getting-started/usage-guide.md#resume-a-run) and [Pitfalls](zarr.md#pitfalls).

% source: docs/usage.md#id-resume-and-the-store
