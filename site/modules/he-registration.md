# H&E registration: the H&E on the mIF

## What it does

When the section imaged for mIF is then stained with H&E, the two images show the same cells,
but shifted, turned and slightly stretched. This step lines the H&E up with the mIF image and
adds it to each store as an image called `he`. Cell outlines from the mIF then fit over the
H&E, and annotations drawn on the H&E fit the mIF cells. It also checks the H&E for artefacts
such as folds and blur.

It does not segment or measure the H&E: run H&E models on the store afterwards.

% source: docs/decisions.md#he
% source: docs/usage.md#hematoxylin-and-eosin

## Parameters

- [`use_he`](../inputs/parameters-full.md#use_he): turns it on. Each sample needs its H&E in the
  [samplesheet](../inputs/samplesheet.md#adding-the-h-e).
- [`pixel_size`](../inputs/parameters-full.md#pixel_size), required: your mIF image's µm per pixel.
- [`use_preprocessing`](../inputs/parameters-full.md#use_preprocessing), required (the default):
  the rough placement needs the whole stitched mIF.
- [`he_margin_um`](../inputs/parameters-full.md#he_margin_um): µm of H&E kept around each core
  (or the whole mIF image) before fine alignment, default 500.

The pipeline stops at startup if one of these is missing. The H&E must be one `.czi` with a
single scene: a colour brightfield scan with its pixel size recorded. Anything else stops the
run with a message saying what is wrong.

% source: nextflow_schema.json (he_integration)
% source: subworkflows/local/utils_nfcore_histo_pipeline/main.nf (validateHeRows, use_he checks)

## How it works

| Step        | What happens                                                                                          |
| ----------- | ----------------------------------------------------------------------------------------------------- |
| Convert     | The `.czi` is read with Bio-Formats and written as one OME-TIFF. Tiles sit where the scanner put them |
| Check       | GrandQC marks tissue and artefacts on the whole H&E                                                   |
| Place       | The whole mIF slide is found on the whole H&E, roughly, by matching where nuclei are dense            |
| Crop        | Each mIF core's area is cut from the H&E, with a margin                                               |
| Align       | VALIS bends the H&E's nuclear stain onto the core's last-round DNA; a whole slide gets a finer pass   |
| Check again | Nuclei matched automatically in both images show how close the alignment is                           |
| Warp        | The H&E is redrawn on the mIF grid, N times finer, and added to the store before the QC report        |

On a tissue microarray each core is aligned on its own, in parallel; a whole slide is aligned in
one piece, then again more finely (VALIS micro registration, at the coarser of the two images'
pixel sizes), since its first pass covers the whole slide in 4000 px. Cores get no micro pass: it
made every tested core worse. The H&E track runs beside segmentation and joins it just before the QC report.

**A failed alignment never stops the run.** If VALIS fails part way, the H&E uses the finest
step that finished (on a whole slide, the first pass if the finer one fails). If it does not
finish at all (stopped or crashed), that core's H&E follows the rough placement. The QC report
says which was used, and every store gets an `he`. A whole slide can need more memory than the
cluster profile allows, and then gets the rough placement. The other H&E steps (converting,
checking, placing, cropping, warping) stop the run on an error, like any step.

**Disk space.** The lined-up H&E is large: N × N H&E pixels per mIF pixel, about 100 GB
uncompressed for a whole slide before it is written, so the work folder needs room for it.

**Nothing is decided from the QC.** Artefacts and alignment checks are reported, never used to
stop a run or drop a core.

**N** is the smallest whole number that keeps the H&E's detail: for 0.325 µm mIF pixels and
0.22 µm H&E pixels, N = 2. What `he` is, and how to use it: [The H&E image](../outputs/zarr.md#the-h-e-image).

% source: docs/output.md#hematoxylin-and-eosin
% source: docs/decisions.md#he
% source: conf/slurm.config (HE_REGISTER)

## Outputs

| Where                    | What                                                                                                                 |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `images/he` in the store | The H&E lined up with the mIF                                                                                        |
| `he/{sample}.ome.tif`    | The H&E as scanned, not lined up                                                                                     |
| `he/{sample}_he_qc/`     | GrandQC: artefact shares (`he_qc.json`), a class mask and an overlay                                                 |
| `registration/{slide}/`  | The rough placement of the slide (`placement.json`, `placement.jpg`)                                                 |
| `registration/{core}/`   | Per core (or once for a whole slide): where the crop is (`crop.json`), the alignment maps, their checks and pictures |
| The QC report            | An H&E tab per core; on a TMA, a table of all cores in the slide report                                              |

File by file: [output.md](../reference/output.md).

% source: docs/output.md#hematoxylin-and-eosin
% source: conf/modules.config (HE* and he* publishDir blocks)

## Checking the alignment

The automatic checks are hints. The real measure is matching points placed by hand in QuPath:

1. Open the core, `preprocessing/dearray/{slide}_coreNNN.ome.tif` (a whole slide:
   `preprocessing/registration/{sample}.ome.tif`), and the H&E as scanned, `he/{sample}.ome.tif`.
2. Place points on the same structures in both, with the same names: `L1`, `L2`, … Name every
   point, and use each name once per image.
3. Export each image's points with File > Export objects as GeoJSON.
4. Run `tools/he_landmark_error.py <outdir>/registration/<core or sample> mif.geojson he.geojson`
   from a copy of the pipeline's code, with Python and numpy (or ask whoever runs the pipeline).
   It prints the error in µm for each alignment stage.

% source: tools/he_landmark_error.py

## Open points

- Checked on real data only with the automatic nuclei matches (well under 1 µm on test cores and
  a whole-slide piece). Not yet checked with points placed by hand, nor whether bending the H&E
  changes what an H&E model finds.
- GrandQC was tested on other scanners, not Zeiss, and not on H&E stained after mIF: read its
  numbers as a guide.

% source: ROADMAP.md (H&E follow-ups)

## Read more

- VALIS: [doi:10.1038/s41467-023-40218-9](https://doi.org/10.1038/s41467-023-40218-9).
  [VALIS on GitHub](https://github.com/MathOnco/valis). MIT.
- GrandQC: [doi:10.1038/s41467-024-54769-y](https://doi.org/10.1038/s41467-024-54769-y).
  [GrandQC on GitHub](https://github.com/cpath-ukk/grandqc). Code and artefact weights CC BY-NC-SA 4.0, tissue weights CC BY-NC 4.0: non-commercial use only.
- Runs the lab's [VALIS fork](https://github.com/josenimo/valis), with fixes for H&E against mIF.
- Adapted from `valis_pipeline` by Levente Temesvári-Nagy, a master's student in the lab.

Version used:

```{include} ../_generated/modules/he-registration.md

```
