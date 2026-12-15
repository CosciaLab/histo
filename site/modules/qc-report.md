# QC report

## What it does

Every run checks its own result: the image, the segmentation and the table. It writes the numbers
as a web page for you to read and a JSON file for scripts. It reports numbers, not a verdict:
nothing fails on bad QC, so read the report.

% source: docs/output.md#qc-report
% source: bin/qc_report.py
% source: bin/qc_metrics.py:1-5

## Parameters

- [`use_qc`](../inputs/parameters-full.md#use_qc), default on: everything on this page, and
  Ashlar's stitching report. To turn it off, write `use_qc: false` in your `params.yml`; on the
  command line it is refused.
- [`use_qc_images`](../inputs/parameters-full.md#use_qc_images), default on: off keeps the
  numbers and charts but drops the pictures, which take minutes rather than seconds.

More in [Quality control](../inputs/parameters.md#quality-control).

% source: nextflow_schema.json:474-494
% source: docs/output.md#qc-report

## How it works

The report has one tab per step, in pipeline order:

- **Overview**: the cell count and the integrity checks, including whether the image, the table
  and the marker sheet agree on channel names. Other tabs add their warnings here, except
  Preprocessing.
- **Preprocessing**: BaSiC's illumination profiles, and Ashlar's own report; see
  [Ashlar](ashlar.md). On a TMA, in the slide report only.
- **Dearray**, on a TMA: in a core's report its crop and region; in the slide report also the
  downsample factor chosen and the core regions overview.
- **Background**, when subtraction ran: each channel before and after, as pictures and per
  cell, matched by marker name.
- **Segmentation**: the area distribution, the count of tiny cells (below 10 px²), cells per
  patch laid out as the patch grid, and (`use_qc_images`) the whole image, outlines on
  full-resolution crops across the density range, and, with `use_projection`, what Cellpose
  saw.
- **H&E**, with `use_he`: registration; placement and GrandQC too in a whole slide's report (on a
  TMA, in the slide report).
- **Features**: intensity statistics on every pixel of the full-resolution image, zero pixels,
  the nuclear stain across cycles (to see cells lost in later cycles), nuclei per cell, and
  Nimbus or VirTues when they ran.

% source: docs/output.md#qc-report
% source: bin/qc_html/
% source: bin/qc_metrics.py:1-5

:::{note} Figure pending
The Overview tab of an exemplar-001 QC report: cell count, tiles and integrity checks, from
`qc/{sample}_cellpose_qc_report.html`.
:::

QC runs per sample and method (per core on a TMA), reads the store and never changes it. On a TMA,
a slide report compares the cores and links to each core's report. When both methods segment
cells, a comparison page shows their
counts, median areas, the share of cells matched one-to-one (shared area at least half of the two cells' combined area, IoU ≥ 0.5),
and both outlines on the same crops.

% source: subworkflows/local/qc/main.nf:1-64
% source: workflows/histo.nf:116-170
% source: bin/compare_segmentations.py:1-20

**Inputs and outputs.** In: the finished store, the marker sheet, BaSiC's profiles, Ashlar's QC
folder, and when they ran, the image before background subtraction, the projection summary, the
TMA's dearray files and the H&E's QC. Out, under `qc/`: `{sample}_{method}_qc_report.html`, a
self-contained page, aiming below 20 MB, you can copy anywhere and open offline;
`{sample}_{method}_qc.json`; the report's images; and `{sample}_comparison.html` or `{slide}_{method}_slide_report.html` when they
apply. File by file: [QC files](../outputs/qc.md). What each chart means:
[Reports](../outputs/reports.md#the-qc-report).

% source: docs/output.md#qc-report
% source: docs/output.md#what-runs

## Similar tools

- **MultiQC** collects the logs of standard tools into one report; it has no checks for
  segmented images.
- **Looking by eye** in napari or QuPath, which the report does not replace; see
  [Reports](../outputs/reports.md).

The report is written for this pipeline, so problems are visible without opening the store. A
pass/fail threshold was considered and deferred: the numbers that would justify one need more than
one dataset behind them.

% source: docs/output.md#qc-report
% source: ROADMAP.md#deferred-deliberately
% source: https://multiqc.info

## Read more

- [QC files](../outputs/qc.md), one by one, and [Reports](../outputs/reports.md).
- [When stitching looks wrong](ashlar.md#when-stitching-looks-wrong).

Version used:

```{include} ../_generated/modules/qc-report.md

```
