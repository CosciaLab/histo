# Plots and reports

A run that finishes is not a run that worked: nothing fails on bad QC. Look at the outputs in
this order, cheapest first: the QC report, then the stitched image, then the store.

% source: docs/output.md#qc-report

## The QC report

Open `qc/{sample}_{m}_qc_report.html` in a browser; it opens offline and can be emailed (it is
shrunk to aim below 20 MB). On a TMA, start with the [slide report](#slide-report). With
`preprocessing_only` there is no report; check stitching in
`preprocessing/registration/{sample}_ashlar_qc/{sample}_ashlar_report.pdf`.

The report gives numbers, not a verdict: it sets no thresholds. It has one tab per step of the
pipeline; a tab with nothing to show is left out. Add the tab's name to the address to open it
directly, e.g. `…_qc_report.html#segmentation` (H&E is `#he`). A tab that could not be drawn
shows the error in its place; the run does not fail for it.

| Tab           | What it shows                                                           | When                                       |
| ------------- | ----------------------------------------------------------------------- | ------------------------------------------ |
| Overview      | cell count, summary tiles, integrity checks                             | always                                     |
| Preprocessing | illumination correction (BaSiC), stitching and registration (Ashlar)    | whole-slide images; on a TMA, slide report |
| Dearray       | this core's crop and region                                             | TMA cores                                  |
| Background    | each subtracted channel before and after                                | `use_backsub`                              |
| Segmentation  | cell areas, cells per patch, the whole image, outlines, projection      | always; images with `use_qc_images`        |
| H&E           | placement, registration, artefacts                                      | `use_he`                                   |
| Features      | channels, nuclear stain across cycles, nuclei per cell, Nimbus, VirTues | always                                     |

% source: docs/output.md#qc-report
% source: bin/qc_report.py
% source: bin/qc_html/page.py

:::{note} Figure pending
The Overview tab of an exemplar-001 QC report: cell count, tiles and integrity checks.
:::

### Overview

**Summary tiles**: the number of cells segmented, then the channel count, the image size, the
median cell area, the number of cells below the minimum area, and the number of patches with
how many came out empty. Compare the median area with the cells you expect: at 0.65 µm per
pixel, a cell 10 µm across is about 190 px².

**Integrity checks**: a list of yes/no observations. ✓ is yes, ⚠ is worth a look, ✗ is a check
that failed. A ✗ is not always a problem: one speck below 10 px² or one empty patch at the
tissue edge also gives ✗. Read its detail before acting. No check stops the run.

| Check                                           | A "no" means                                                                         | From tab     |
| ----------------------------------------------- | ------------------------------------------------------------------------------------ | ------------ |
| Table and image agree on channel names          | the measurements may belong to the wrong marker                                      |              |
| Image matches the marker sheet                  | the sheet lists different names or a different number of channels than the image has |              |
| Every channel has a `channel_role`              | a row of the marker sheet is incomplete                                              |              |
| A nuclear stain is declared                     | no `dna` channel; the cross-cycle check guesses from the names                       |              |
| No cells below 10 px²                           | some outlines are specks, not cells; set `min_area_pixels2` to drop them             | Segmentation |
| Every patch produced cells                      | a patch found nothing; see [Cells per patch](#cells-per-patch)                       | Segmentation |
| No marker dominates a channel                   | one marker decides what Cellpose sees; see [Projection](#projection-for-cellpose)    | Segmentation |
| Background subtraction compared by channel name | before and after could not be paired by marker name                                  | Background   |
| H&E registration finished                       | registration failed or did not finish; see [H&E](#he-registration)                   | H&E          |
| H&E registered to this image, not only placed   | the H&E in the store is only roughly aligned                                         | H&E          |
| H&E placement is unambiguous                    | two whole-slide positions fit almost equally well; check the placement picture       | H&E          |
| Automatic landmarks found at the stage used     | nothing checked the registration automatically; look at the pictures                 | H&E          |
| … drawn, … rebuilt                              | a picture could not be made; the error says why                                      | any          |
| … tab rendered                                  | the tab failed; the error is shown in its place                                      | any          |

On a core of a TMA the tab links to the slide report.

% source: bin/qc_html/overview.py
% source: bin/qc_html/segmentation.py
% source: bin/qc_html/background.py

### Preprocessing

#### Illumination correction (BaSiC)

For each cycle, the darkfield (top row) and flatfield (bottom row) BaSiC removed, one small
picture per channel, and a table of their ranges. The flatfield is the uneven brightness of
the microscope's field of view; the darkfield is the offset it added. When BaSiC did not fit a
darkfield (all zero), the report says "darkfield not fitted (all zero)" and draws only the
flatfield.

- **Good:** a smooth flatfield that fades gently toward the edges.
- **Bad:** a strong gradient, or a pattern with tissue shapes in it: BaSiC learned the sample,
  not the microscope.

% source: bin/qc_html/preprocessing.py

#### Stitching and registration

From Ashlar's own records. The tile map draws each tile at its stitched position; thick lines
placed tiles, thin lines agreed, **dashed red lines were rejected**. A cluster of red lines
inside tissue is where stitching failed. "Later cycles against cycle 1" counts the tiles of each
cycle that could not be aligned and were placed by the stage position instead, and shows the
cycle overlays: white where cycles align, magenta and green fringes where they do not.

Its status rows stay in this tab and do not reach Overview: "Every neighbouring tile pair
aligned", "Stitched tiles form one connected mosaic", "Cycle N: every foreground tile
registered" and "Ashlar raised no data warnings". Each shows ✗ for even one rejected pair or
tile, which is normal at the tissue edge and on empty glass; it matters inside tissue.

- **Good:** few red lines, all at the tissue edge; overlays white.
- **Bad:** red lines or discarded tiles in the middle of tissue; coloured fringes.

What to change: [Ashlar](../modules/ashlar.md#when-stitching-looks-wrong). On a TMA both parts
are in the slide report, not the cores'.

% source: bin/qc_html/preprocessing.py

### Dearray

On a TMA core: the crop Coreograph cut around this core, a small picture of it with the region
that was segmented, and whether the crop cut the core or holds part of another core. The whole
slide's view is in the [slide report](#slide-report).

% source: bin/qc_html/dearray.py

### Background

With [`use_backsub`](../inputs/parameters-full.md#use_backsub). One block per subtracted
channel:

- **Pictures**: the whole image and two close-ups, before (top) and after (bottom), shown with
  the same brightness so the difference is real. The close-ups are two of the places shown
  in the segmentation overlay.
- **Density plot**: each cell's mean intensity before (across) and after (up), for a sample of
  up to 10,000 cells. The dashed line is no change. Cells along the bottom row were pushed to
  zero: their signal was removed with the background.
- The median before and after, and the share of cells pushed to zero.

Channels that subtraction removed (the `remove` column of the marker sheet) are listed, not
compared.

- **Good:** cells sit a little below the line; few on the bottom row; the after pictures keep
  the stained structures.
- **Bad:** most cells on the bottom row, or stained structures gone after: the background was
  over-subtracted, often from a wrong `exposure` in the marker sheet.

% source: bin/qc_html/background.py
% source: bin/qc_metrics.py

### Segmentation

#### Cell area distribution

A histogram of cell areas in px², up to the 99th percentile, with a table of percentiles.

- **Good:** one peak where your cells are.
- **Bad:** a second peak of tiny objects (noise segmented as cells), or a long tail of huge
  ones (cells merged together, or patches of tissue taken as one cell).

#### Cells per patch

The number of cells in each patch, laid out as the patch grid. An empty patch at the slide's edge
is background; **an empty patch in the middle of tissue is a failure**. Patches overlap, so the
counts add up to more than the total.

#### Whole image

With `use_qc_images`, on a whole-slide image: the nuclear stain, small, with the tissue region
that was segmented outlined in yellow and its area (when tissue was detected). On a TMA core
this is in the Dearray tab.

- **Bad:** tissue left outside the yellow outline is not segmented.

#### Segmentation overlay

With `use_qc_images`: full-resolution windows with the outlines in red over the nuclear stain,
chosen from the densest to the sparsest part of the image. Click to enlarge.

- **Good:** one outline per cell, following its edge, in packed and sparse areas alike.
- **Bad:** cells split in two, neighbours merged, outlines that ignore cell edges and tile the
  tissue, or empty areas with outlines.

#### Projection for Cellpose

With [`use_projection`](../inputs/parameters-full.md#use_projection) and `use_qc_images`, in
the Cellpose report only: what Cellpose saw, the nuclear channel in magenta and the cell channel
in green, for the whole image and in the same windows as the overlay, with the outlines. A table
per channel lists its markers and how often each is the brightest; a warning names a marker that
is brightest in over half of a channel.

- **Bad:** one marker dominates the cell channel; cells without that marker are missed. See
  [Channel projection](../modules/projection.md).

With both Cellpose and InstanSeg, the tab ends with a link to the
[comparison report](#comparison-report).

% source: bin/qc_html/segmentation.py

### H&E

(he-registration)=

#### H&E registration

With [`use_he`](../inputs/parameters-full.md#use_he). How well the H&E was lined up with this
image, and what the H&E itself looks like.

- **Whole-slide placement** (whole-slide images; on a TMA, in the slide report): the H&E with
  the mIF placed on it in green. The gap, in the status rows, says how clearly this position won
  over the next best.
- **Map used**: how far the alignment got, from rough to fine: `placement only` (the rough
  whole-slide position), `rigid`, `nonrigid` (bent to fit), `micro` (a finer pass, whole slides
  only). `placement only` means the fine alignment failed or ran out of memory or time, and the
  H&E in the store is only roughly aligned.
- **Automatic checks**: matching nuclei found in both images, and how far apart they are
  (median, in µm); how much of the map folds over itself; how far a point drifts when mapped to
  the H&E and back. They hint at problems but cannot prove the alignment right. When no
  matching nuclei were found, a warning says the registration could not be checked
  automatically: look at the pictures.
- **Pictures**: the mIF nuclear stain, the H&E on the mIF grid, and a checkerboard of the two.
  Edges should run straight across the squares.
- **H&E artefacts** from GrandQC, a published model that marks folds, dark spots, pen, air
  bubbles and blurred areas: each as a share of the tissue, over the whole slide (on a TMA, in
  the slide report).

- **Good:** map `nonrigid` on a TMA core, `micro` on a whole slide; little folded tissue;
  checkerboard edges continuous.
- **Bad:** `placement only`, an ambiguous placement, or edges that jump at the squares. Draw a few
  matching points by hand in QuPath, on the core and `he/{sample}.ome.tif`, to measure the error;
  see [H&E registration](../modules/he-registration.md#checking-the-alignment).

% source: bin/qc_html/he.py
% source: docs/output.md#hematoxylin-and-eosin

### Features

#### Channels

One row per channel: a small intensity histogram, its role, the compartment it is expected in,
and the mean, median and share of zero pixels. Measured on every pixel of the full-resolution
image. All histograms share one scale, so a curve hugging the left is a dim channel.

- **Good:** each marker has a spread of intensities, with a tail of bright pixels.
- **Bad:** a marker whose histogram looks like background, or many zero pixels in a channel
  that should have signal.

"Zero pixels per channel" follows. With background subtraction it shows each channel before
and after: pixels driven to zero are signal it removed.

#### Nuclear stain across cycles

Per cell, the last cycle's nuclear stain divided by the first cycle's, on a log2 scale: 0 is no
change, −1 is half. Every cycle images the same nuclei, so a drop is the sample or the optics,
not biology.

- **Good:** a narrow peak near 0.
- **Bad:** a shoulder on the left, cells that lost their signal: tissue that detached or folded
  in a wash. A whole peak shifted left is photobleaching or a dimmer last cycle.

#### Nuclei per cell

With cells and nuclei: how many cells hold 0, 1 or more nuclei, how many nuclei belong to no
cell, and how many cells their nuclei fill completely.

- **Good:** most cells hold one nucleus.
- **Bad:** many cells with none (cells drawn where there is no nucleus) or with two or more
  (merged cells; some are dividing).

With [`use_nimbus`](../modules/nimbus.md) or [`use_virtues`](../modules/virtues.md), a short
summary of each follows.

% source: bin/qc_html/features.py

## Comparison report

`qc/{sample}_comparison.html`, when both Cellpose and InstanSeg segment cells. It shows the cell
count and median area of each method, the share of each method's cells that the other found as
well (paired one-to-one when their shared area is at least half of their combined area, IoU ≥
0.5), and both outlines on the densest, median and sparsest window: Cellpose in orange,
InstanSeg in blue.

Neither method is the reference. Large differences in count or area show where to look in the
overlays; the overlays decide which method suits your tissue.

% source: bin/compare_segmentations.py:225-285

## Slide report

`qc/{slide}_{m}_slide_report.html`, on a TMA: the place to start. One page for the whole slide,
with the same tabs, built from the cores' results:

| Tab           | What it shows                                                                                                                          |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| Overview      | cells on the slide; integrity checks rolled up (a check passes only when every core passes; the others are named); a link to each core |
| Preprocessing | BaSiC and Ashlar for the slide                                                                                                         |
| Dearray       | the downsample factors Coreograph tried, the one chosen (in bold), the core regions overlay, and a row per core                        |
| Background    | per core and channel, the share of cells pushed to zero; zero pixels per channel and core below                                        |
| Segmentation  | cells per core                                                                                                                         |
| H&E           | the whole-slide placement, GrandQC, and each core's registration                                                                       |
| Features      | mean intensity per channel, one column per core; nuclear stain across cycles, per core                                                 |

- **Dearray**: in the table, a core whose crop is **clipped** lost tissue at the crop's edge,
  and **other cores in the crop** means the crop holds part of a neighbour (only the core's own
  region is segmented, so cells are not counted twice). Both also appear in Overview.
  `tma_map.tif` is Coreograph's own outline of each core, not the sweep's detection, so the two
  can differ.
- **Background**: a column strongly coloured on every core points at that channel's `exposure`
  in the marker sheet; a row strongly coloured across channels points at one core. Click a core
  to open its Background tab.
- **H&E**: whether every core's registration finished and went past placement, which cores
  found no automatic landmarks, and whether the slide's placement is unambiguous. These also
  appear in Overview.
- **Cells per core**: a core far below its neighbours lost tissue or failed segmentation;
  inside that core's own report the count has nothing to be compared with.
- **Channels across cores**: a stain that failed on one core stands out only side by side.

The slide report's Overview adds rows of its own: "Every core carries the same channels", "The
cross-cycle nuclear check ran on every core", "Every patch on the slide produced cells", "No
degenerate cells anywhere on the slide", and, from the sweep, ⚠ "The chosen factor finds the
expected cores at the expected size" when the chosen factor misses the expected core count or
diameter.

Then open the reports of the cores it names; each links back to the slide report.

% source: bin/merge_report.py
% source: bin/qc_html/dearray.py
% source: bin/qc_html/background.py
% source: bin/qc_html/he.py
% source: docs/output.md#qc-report

## Viewers

### The stitched OME-TIFF

`preprocessing/registration/{sample}.ome.tif` is the stitched image, and the file to open first
when segmentation looks wrong. Its channels have no names: names are added only in the store.

- [QuPath](https://qupath.github.io) opens it; QuPath recommends OME-TIFF.
- [napari](https://napari.org), with a TIFF reader plugin.

% source: docs/output.md#preprocessing
% source: docs/decisions.md#channel-names
% source: https://qupath.readthedocs.io/en/stable/docs/intro/formats.html

:::{note} Figure pending
The stitched exemplar-001 OME-TIFF in QuPath, nuclear channel and one marker.
:::

### The store

Open `{sample}.zarr` with [napari-spatialdata](https://spatialdata.scverse.org/projects/napari/en/latest/)
(`pip install "napari-spatialdata[all]"`) to see the cell outlines over the image:

```python
import spatialdata as sd
from napari_spatialdata import Interactive

sdata = sd.read_zarr("results/sample.zarr")
Interactive(sdata).run()
```

Add the image and `{m}_cells` from the plugin's element list. With `keep_projection`, the store
also holds `<image>_projected`, what Cellpose segmented, to view under the outlines. More on the
store: [The Zarr store](zarr.md).

:::{warning} Outlines do not load in napari-spatialdata 0.7.4 or earlier
The plugin expects integer shape ids; the store's are strings (`{image}_{m}_cells_{n}`), so a
shapes element loads nothing and shows no error
([scverse/napari-spatialdata#404](https://github.com/scverse/napari-spatialdata/issues/404)).
To look at outlines, renumber them in memory before `Interactive`:

```python
for gdf in sdata.shapes.values():
    gdf["cell_id"] = gdf.index.astype(str)
    gdf.index = range(len(gdf))
```

This breaks the link to `{m}_table`, so colour by table values does not work. Do not write
this `sdata` back.
:::

% source: https://github.com/scverse/napari-spatialdata/issues/404

% source: https://spatialdata.scverse.org/projects/napari/en/stable/notebooks/spatialdata.html
% source: docs/output.md#spatialdata-directory

:::{note} Figure pending
napari-spatialdata with `cellpose_cells` over the image of an exemplar-001 store.
:::

:::{note} Odon
Odon, a Rust-based OME-Zarr viewer, will be documented here.
:::

## Common failures

For stitching and registration, see [Ashlar](../modules/ashlar.md#when-stitching-looks-wrong).

| What you see                                                             | Likely cause                                                                                                    | Where to look                                                                       |
| ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| Cells tile the whole tissue, ignoring membranes                          | sopa's Cellpose thresholds (2, -6) or CLAHE set; see [Segmentation benchmark](../benchmark.md)                  | Segmentation tab: overlay and projection                                            |
| Cellpose misses whole groups of cells                                    | One bright marker dominates the projected cell channel                                                          | Overview's warnings; Segmentation tab: projection                                   |
| A TMA core is missing, split, or two cores are one                       | Wrong Coreograph downsample factor                                                                              | Slide report, Dearray tab; `preprocessing/dearray/sweep/{slide}_sweep_overlays.png` |
| Cells cut off at a TMA core's edge                                       | The core's image is smaller than the core                                                                       | Slide report, Dearray tab: "Clipped"                                                |
| A channel almost all zero after subtraction                              | Wrong `exposure` or `background` in the marker sheet                                                            | Background tab; on a TMA, the slide report's                                        |
| An empty patch inside tissue                                             | Segmentation failed in that patch                                                                               | Segmentation tab: "Cells per patch"                                                 |
| Many tiny cells                                                          | No area filter: `min_area_pixels2` unset is 0                                                                   | Overview's integrity checks; Segmentation tab                                       |
| Last cycle's nuclear stain weaker than the first                         | Cells lost between cycles, or photobleaching                                                                    | Features tab: "Nuclear stain across cycles"                                         |
| Marker columns named `Channel:0:0`, `Channel:0:1`, …                     | Pre-stitched input whose OME-TIFF has no channel names                                                          | Features tab: "Channels"; `var['marker']` of `tables/{m}_table`                     |
| A pre-stitched run stops at `QC_IMAGES`: "no nuclear channel identified" | No channel name contains `DAPI`, and there is no marker sheet to say which is the nuclear stain                 | Name it with `DAPI`, or set `use_qc_images: false`                                  |
| NaN in `cytoplasm_area` or the `cytoplasm` layer                         | No linked nucleus, nuclei fill the cell, or the cell covers no pixel centre; see [NaN and 0](zarr.md#nan-and-0) | Features tab: "Nuclei per cell"                                                     |
| The store does not match the parameters                                  | `-resume` back to earlier parameters reuses in-place writes; see [Pitfalls](zarr.md#pitfalls)                   | `uns['segmentation']` of `tables/{m}_table`                                         |

% source, row by row:
% thresholds: docs/usage.md#two-channel-segmentation-use-projection, bin/qc_html/segmentation.py
% dominant: docs/usage.md#two-channel-segmentation-use-projection, bin/qc_html/segmentation.py
% TMA core: docs/output.md#preprocessing, ROADMAP.md#known-limitations, bin/qc_html/dearray.py
% core edge: docs/output.md#preprocessing, bin/core_regions.py, bin/qc_html/dearray.py
% all zero: bin/qc_html/background.py
% empty patch: bin/qc_html/segmentation.py
% tiny cells: ROADMAP.md#known-limitations, bin/qc_html/segmentation.py, docs/output.md:227-228
% later cycles: bin/qc_html/features.py
% Channel:0:0: docs/decisions.md#channel-names, docs/output.md:50-52, bin/qc_html/features.py
% NaN: docs/output.md:168-176, bin/qc_html/features.py
% -resume: docs/usage.md#id-resume-and-the-store, docs/output.md:163-164
