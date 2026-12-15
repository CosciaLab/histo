# QC report: tabs per module, shared library

Status: design, approved approach C (2026-12-10).

## Why

The QC report is one long page (`bin/qc_report.py`, ~2,100 lines) that mixes steps and misses
several. On a TMA the user reads the slide report first, then opens specific cores to check that
dearraying and segmentation worked. The report must make that path short and show every step
that can go wrong.

## Goals

- One tab per pipeline step, in both reports. A tab with nothing to show is not rendered.
- Slide report (TMA) is the entry point; each core links to its report, each core report links
  back to its slide.
- New content: BaSiC profiles, Coreograph sweep and choice, core regions and crop check,
  background subtraction (images and cells), Cellpose projection with outlines, H&E whole-slide
  placement, tissue mask.
- Shared rendering library; both report scripts become thin command-line wrappers.

## Non-goals

- No thresholds, verdicts or exit codes (unchanged: observations only).
- No change to the metrics JSON's existing keys; new keys only. It is the machine-readable
  contract (`subworkflows/local/qc/main.nf`).
- Not merging `COMPARE_SEGMENTATIONS` into the report; the Segmentation tab links to its HTML
  when it exists. Not adding a run-settings/versions panel. Both go to ROADMAP.

## Anti-goals

- A report that needs network, external files or a server. Each HTML stays self-contained.
- A report over 20 MB (the email limit). A large report is shrunk, never failed.
- New containers. All QC steps keep the current `python_sopa` image.

## Removed

From `QC_IMAGES` and the report: Leiden clustering, the cluster tree, the cluster heatmap and the
representative cell snapshots. `qc_images.py` keeps the segmentation crops. Drop the
`scanpy`/`igraph` lines from its `versions.yml` and the related `ext.args` comment.

## Layout

```
Slide report (TMA)                      Core / whole-slide report
[Overview][Preprocessing][Dearray]      [Overview][Preprocessing*][Dearray**]
[Background][Segmentation][H&E]         [Background][Segmentation][H&E][Features]
[Features]
 * whole-slide images only   ** TMA cores only
```

Tabs are radio inputs plus CSS, so they work without script; the existing `JS` (theme,
lightbox, tooltips) stays. Overview keeps the hero number, tiles and integrity checks; each
other tab may add its own status rows to Overview's integrity list.

## Tab content

| Tab           | Slide report                                                                                                                                                                                   | Core / whole-slide report                                                                                                                    |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| Overview      | totals, integrity roll-up, cells per core with a link per core                                                                                                                                 | hero, tiles, integrity, link to slide (core)                                                                                                 |
| Preprocessing | BaSiC dfp/ffp per cycle; Ashlar (existing section)                                                                                                                                             | same, whole-slide only (on a TMA these are per slide)                                                                                        |
| Dearray       | sweep table, sweep overlays, chosen factor and buffer highlighted, warning from `selection.json`; core regions overlay; per-core table: crop size, clipped, other core centres inside the crop | this core's row of that table and its region over a thumbnail                                                                                |
| Background    | heatmap cores × channels of the share of cells pushed to zero; existing zero-pixel table in a `details`                                                                                        | per subtracted channel: whole-image before/after and two zooms; per-cell density plot, median change, share pushed to zero                   |
| Segmentation  | cells per core, cell area across cores                                                                                                                                                         | cell area, cells per patch, segmentation crops, tissue mask or core region outline and its area, projection (below), link to comparison HTML |
| H&E           | whole-slide placement (`placement.jpg`) with its gap; GrandQC table and overlay; per-core registration table (existing)                                                                        | registration tiles, rows, overview and 160 µm crops (existing); GrandQC only on a whole-slide image                                          |
| Features      | channels across cores, nuclear stain across cycles, Nimbus/VirTues summaries                                                                                                                   | channels, zero pixels, cycle ratio, nuclei per cell, Nimbus, VirTues (existing)                                                              |

## Decided details

- **Channel pairing (fix).** Today before/after pair by position and give up when backsub's
  `remove: true` dropped channels, the usual case. QC gains the original per-core marker sheet
  (a new `PREPROCESS_IMAGES` emit from `ch_dearrayed_markers`, or the sample's sheet off a TMA)
  as an input to `QC_METRICS` and `QC_IMAGES`, and pairs by `marker_name`; `before.matched_by`
  becomes `"name"`. Removed channels are listed, not compared.
- **Background, cells.** For a random sample of up to 10,000 cells (fixed seed), measure each
  paired channel's mean inside the cell's polygon in both the before image and the store image,
  with the same polygon (not the table's `mean`, which may use sopa's expanded polygon). Store
  per channel: 2D histogram (log bins), median before, median after, share of cells with
  after = 0. Numbers in the metrics JSON, so the slide heatmap reads them with no images. Same
  grid: the before image is per core on a TMA.
- **Background, images.** `QC_IMAGES` gets the before image as a new optional input. Zooms reuse
  the segmentation crops' windows, so the same cells appear in both tabs. Display bounds are
  shared between before and after of one channel, so the difference is visible.
- **Projection.** The projected image is deleted before QC (`keep_projection: false`), so
  `QC_IMAGES` gets `{sample}_projection.json` (new optional input) and rebuilds the projection
  only inside the crop windows from its `lo`/`hi`, `method` and `sigma`, reusing
  `project_channels.py`'s functions. Outlines drawn on top. The tab also shows the existing
  `_projection.png` and the per-channel marker table with `win_share` and `dominant` warnings.
- **Dearray inputs.** `MERGE_REPORT` gains the slide's `sweep.tsv`, `sweep_overlays.png`,
  `selection.json`, `core_regions.png`, `core_regions.json` and centroids. "Other core centres
  inside the crop" is computed from centroids and `crop_px` (KB, no images). A note says
  `tma_map` is Coreograph's per-core refinement, not the sweep's detection.
- **Preprocessing inputs.** BaSiC profiles, computed or supplied, per cycle, rendered as small
  images with min/max. To the slide report on a TMA, to the sample report otherwise.
- **H&E inputs.** `placement.jpg` (new wiring; today only `placement.json` reaches QC) and
  GrandQC are drawn in the slide report on a TMA and in the sample report otherwise. GrandQC
  still reaches every core's metrics JSON (contract unchanged); core reports just do not draw it.
- **Dependencies.** The report scripts drop the standard-library-only rule: pandas, numpy,
  tifffile and PIL (all in `python_sopa`) for tables, BaSiC rendering and JPEG re-encoding.
  Update the comment in `modules/local/qc_report/main.nf`.
- **Charts.** Inline SVG with the existing hover tooltip and "Show as table", extended to the new
  charts (density plot, cores × channels heatmap). Not Plotly: it is not in `python_sopa` (a new
  image to build and stage) and inlining plotly.js adds ~4 MB to every report.
- **Size budget.** Images are JPEG (quality ~85). The renderer totals the embedded bytes; above
  20 MB it re-encodes the largest images smaller until under, and adds a note saying so.
- **Links.** All reports publish flat to `qc/`, so links are relative file names:
  `{core}_{method}_qc_report.html` and `{slide}_{method}_slide_report.html`.

## Library shape

```
bin/qc_html/            primitives: esc, number formats, charts, table, details, figure,
  __init__.py           tile, status_row, css, JS, tabs(), image encoding and size budget
  overview.py  preprocessing.py  dearray.py  background.py
  segmentation.py  he.py  features.py
bin/qc_report.py        CLI: load inputs, call each tab's core(...), render
bin/merge_report.py     CLI: load inputs, call each tab's slide(...), render
```

Each tab module exposes `core(...)` and `slide(...)` returning a tab (title, HTML, integrity
rows) or `None`. Imports via `sys.path` as `merge_report.py` does today. Existing unit tests
move with the code they test.

## Constraints

- Stubs: every changed module's stub mirrors its outputs in the same commit; stub nf-tests
  (`tests/qc.nf.test`, `tests/tma.nf.test`, `tests/projection.nf.test`) and snapshots updated.
- No new schema params; tuning stays in `ext.args`.
- Docs: `docs/output.md` QC section, the site's report pages (plain language), `CHANGELOG.md`.
- Mac: verify HTML with headless Chrome on a stub-free unit fixture; real runs only on a one-patch
  crop. The cluster is the reference: one TMA and one whole-slide run before release.
- Metro map unchanged unless the QC wiring changes the drawn graph.

## Approaches considered

- **A. Tabs in both scripts, linked.** Least change; duplicated logic stays split across two
  2,000-line files.
- **B. One slide page embedding every core.** One file, but a 68-core TMA becomes hundreds of MB.
  Rejected.
- **C. A plus a shared library, one module per tab (chosen).** Moderate refactor, cleanest result;
  both reports read the same tab code.

## Delivery

One branch (`feat/qc-report-tabs`), one PR into `dev`. Refactor commits first (no output change,
tests green), then single-concern commits per tab.

## Left to the builder

Exact visuals within the existing style; bin sizes; the order of commits, provided each is
single-concern and passes tests; the name `qc_html`.
