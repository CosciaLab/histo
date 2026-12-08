# H&E integration

Supersedes ROADMAP "Longer term" item 5 (H&E as a separate path).

## Why

In the lab, the same section gets cyclic mIF and then H&E. Users want H&E-derived results
(H&E model inference, pathologist annotations, model embeddings) to sit on the mIF cells.
That needs both images in **one coordinate system: mIF pixels**.

## Goal

With `use_he`, each final SpatialData store holds the mIF image (as today) and one H&E image
warped non-rigidly into mIF pixel space. No other H&E image is in the store.

- **Resolution kept for both.** mIF stays on its own grid. The H&E is written on a grid N times
  finer than mIF, with `Scale(1/N)` to `global`. N is the smallest integer with
  `mIF_um / N <= HE_um`. An example: 0.325 µm mIF against 0.22 µm H&E gives N = 2 (0.1625 µm).
  Downstream tools resample if they need a different size. The H&E is exactly N·H × N·W, and its
  pyramid uses `scale_factors=[N, 2, 2, …]`, so level 1 is a box mean exactly on the mIF grid.
- **TMA.** Each core's store gets its H&E core. The existing `MERGE_SPATIALDATA` carries it as
  `{core_id}__he`.
- **Outside the store:**
  - the stitched native H&E as a pyramidal OME-TIFF, for anyone who wants raw pixels;
  - the registration maps (both directions);
  - registration QC;
  - H&E QC.
- **H&E off.** With `use_he` false, outputs are byte-identical to today's.

## Non-goals

- H&E models inside the pipeline (nuclei, embeddings). Users run them downstream on the store.
  This release is registration only.
- Gating on QC. Both H&E QC and registration QC are descriptive only: report, never stop a run
  or drop a core.
- Serial sections, Xenium, chained registrations (Levente's pipeline covers those).
- Multi-scene `.czi`: a file with more than one scene is refused at startup.
- Pre-stitched input: `use_he` requires `use_preprocessing` (placement needs the whole-slide
  mIF; the DNA channel comes from the marker sheet).
- The native or a rigid-only H&E in the store.

## Anti-goals

- A misregistered H&E that exits 0 with nothing in the report showing it.
- Any runtime network access. VALIS fetches Bio-Formats from Maven unless the jar is bundled in
  the image.

## Decided

| Topic                  | Decision                                                                                                                                                                                                                                                |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Samplesheet            | The H&E is one more row in the cycle samplesheet, marked by a new optional column `IF_or_HE` (empty = `IF`). At most one `HE` row per sample; it needs no `cycle_number`, marker sheet or illumination profiles.                                        |
| Input                  | One H&E `.czi` per slide, **single scene**, tile-based, acquired after mIF on the same section. Imaging profile (objective, tiles, overlap) may differ from mIF, e.g. 20X mIF and 40X H&E.                                                              |
| Stitching              | nf-core `BIOFORMATS2RAW` → `RAW2OMETIFF --rgb`. Tiles placed at stored stage positions (`zeissczi.autostitch`). No tile registration. Not Ashlar.                                                                                                       |
| H&E QC                 | [GrandQC](https://github.com/cpath-ukk/grandqc) (Weng et al. 2024), descriptive only. Pixel masks for tissue, folds, dark spots/foreign objects, pen, bubbles/edge, out-of-focus. Report: class overlay and % tissue area per class, per core or slide. |
| mIF channel registered | The **last cycle's DNA channel**: the closest in time to the H&E.                                                                                                                                                                                       |
| Registration failure   | Allowed; never stops the run. A crashed, killed or empty VALIS result falls back to the coarse placement (step 3), so the store still gets `he`: an empty core shows aligned glass. The report states, per core, which stage the written H&E used.      |
| Registration           | VALIS (lab-tested). Rigid → non-rigid, micro optional. One job per core, in parallel, with high resources.                                                                                                                                              |
| TMA                    | Register per core on crops of both images. Whether the H&E is dearrayed itself or gets the mIF core boxes mapped onto it (the "cheaper path") is decided by spike 2.                                                                                    |
| Store                  | mIF + warped H&E only, both at full resolution (see Goal).                                                                                                                                                                                              |
| Non-rigid effect       | Assumed negligible for H&E models; to be shown on the exemplar.                                                                                                                                                                                         |
| Code                   | Adapt Levente's (lab master's student) `valis_pipeline` scripts as local modules, credited in `CITATIONS.md` and module headers with the source commit.                                                                                                 |

## Approaches considered

**Store contents.**

1. **Warped H&E in the store, native H&E published beside it.** Chosen. Everything in the store
   lines up, and annotations drawn on it land on mIF cells.
2. **Native H&E plus a rigid affine, with model outputs warped through the maps.** This is what
   spatialdata-io and sopa do, but their alignments are affine-only. With non-rigid deformation,
   overlays and annotations drawn in napari are off by the non-rigid residual, silently. Rejected.
3. **Both images in the store.** Rejected: 3–4× the H&E storage, and two H&E images to choose between.

**Stitching.**

| Option                                           | Verdict                                                    |
| ------------------------------------------------ | ---------------------------------------------------------- |
| nf-core `BIOFORMATS2RAW` → `RAW2OMETIFF`         | Chosen: installed, not written.                            |
| Levente's `aicspylibczi.read_mosaic`             | Proven on lab CZIs. Fallback if Bio-Formats misreads ours. |
| Ashlar on the CZI's raw tiles, RGB split to grey | Last resort if stored positions do not line up.            |
| ZEN stitching                                    | Windows only.                                              |

## Findings that shape the design

**SpatialData scale** (researched 2026-11-29, spatialdata 0.8.0, sopa 2.2.12; scratch tests).

- Integer N with `Scale(1/N)` and no translation aligns pixel edges: spatialdata puts pixel
  centres at i + 0.5. The warp must sample fine pixel j at mIF index (j + 0.5)/N − 0.5, which
  Levente's `to_spatialdata.py` already does.
- A non-integer scale works, but extents no longer match the mIF. NGFF per-level scales are
  not read by spatialdata.
- spatialdata-io's readers use `Scale`/`Affine` routinely (Xenium H&E, Visium HD); sopa's
  `to_intrinsic` handles `Scale`.
- Downstream pitfalls, for `docs/output.md`:
  - `rasterize`, `transform` and `spatialdata.aggregate` point-sample, so they are off by
    (N−1)/(2N) mIF px. Use pyramid level 1 or a block mean.
  - `aggregate` on a store read back from disk raises on `Scale(c,y,x)` vs `(y,x)`
    (spatialdata #1205, open).
  - Pixel parameters for H&E models (diameter, patch width) scale by N.
  - Shapes from H&E models should be written in `global` with `Identity`.

**H&E QC model** (researched 2026-11-29).

- Foundation models give embeddings, not artefact scores; none has a released artefact head.
  The strongest (UNI2, CONCH, Virchow2) forbid redistributing weights, so they can't be baked
  into a shared image.
- GrandQC: CC BY-NC-SA 4.0 (weights on Zenodo 14041538, 14507273); a private academic image
  with attribution is fine. Validated on Leica and Hamamatsu scans, not Zeiss or post-mIF H&E.
  Not designed for stain variability.
- Its OME-TIFF script hard-codes `cuda` and `mpp = 0.2425`, and reads level 0 only. The module
  must read the pixel size from OME metadata, use the pyramid level nearest the model's MPP
  (1.5 µm/px default), run on CPU, and pin `torch` and `segmentation_models_pytorch` so the
  pickled checkpoints load.
- HistoQC (BSD, classical) would add stain and brightness drift, relevant after mIF cycling. Left
  for later (ROADMAP), to keep one QC tool for now.

Sources: VALIS `main` (1.2.0), spatialdata 0.8–0.9, spatialdata-io 0.7.1, sopa 2.2.9, and
Levente's code at `/Volumes/RD_Coscia/Levente/valis_pipeline` (read 2026-11-29).

**VALIS output grid.**

- VALIS's own `warp_slide` / `warp_and_save_slide` write onto the **reference** grid, so the H&E
  would come out at mIF resolution.
- Levente's `to_spatialdata.py` instead pulls the native H&E through his saved point map onto an
  N× grid. It samples bilinearly, from the pyramid level closest to the output pixel but not coarser.
- That is the method to adapt: one interpolation, resolution kept.

**SpatialData.** No displacement-field transform in spatialdata 0.9. NGFF 0.6 defines one, but
spatialdata only reads it. So the pixels must be moved.

**Levente's pipeline**, steps prepare → place → register → QC → to_spatialdata:

- Maps are stored as a rigid 3×3 in µm plus non-rigid point maps on a 5 µm grid (`.npz`), in
  both directions.
- QC: landmark errors per stage, folded-tissue %, round-trip error, overview and crop JPEGs.
- Validation landmarks drawn by hand in QuPath are the only true accuracy measure.

**VALIS 1.2.0 patches.** Levente patches 6 bugs at runtime (`valis_fixes.py`). It refuses any
other VALIS version.

**Environments.** VALIS needs numpy 1.26, while the SpatialData steps use numpy 2.4. So: one
VALIS image (with a JVM and the bundled Bio-Formats jar), and the existing SpatialData image for
writing.

**Cost.** Whole-slide registration needed 8 CPUs, 256 GB and up to 24 h. Per-core crops should
cut this a lot.

**Placement.** For mIF → H&E on the same section, the H&E scene was much larger than the mIF.
Levente used `placement: search`, a nuclei correlation over all angles. It stops on ambiguity
for a human, which is incompatible with unattended runs.

**Known VALIS bugs.**

- [#253](https://github.com/MathOnco/valis/issues/253) (open): micro registration worsened
  H&E→mIF alignment in 1.2.0.
- [#159](https://github.com/MathOnco/valis/issues/159): ZEN 3.8+ CZI fails through VALIS's
  Bio-Formats path. VALIS gets OME-TIFFs only.

**Platform limits.** CZI JPEG XR does not decode on Apple silicon. CZI tests and VALIS run on
the cluster only.

## Workflow

Two parallel tracks that reunite at QC. After preprocessing, the mIF track (SpatialData,
segmentation, features) and a new `HE_REGISTRATION` subworkflow run independently; neither waits
on the other. `HE_REGISTRATION` ends with the warped H&E as its own output. Just before QC, each
store and its warped H&E are joined by sample, the `he` element is added, and QC renders the mIF,
H&E and registration sections. The TMA merge follows as today. Tissue segmentation and projection
assume a single image element, which joining late also respects.

1. **Convert.**
   - `BFTOOLS_SHOWINF` records pixel type, compression, scenes and pixel size into the report.
   - `BIOFORMATS2RAW` → `RAW2OMETIFF --rgb` writes the native H&E OME-TIFF (published).
2. **H&E QC.** GrandQC on the native H&E: class mask, overlay and % tissue area per class into
   the H&E report.
3. **Place**, once per slide.
   - Coarse rigid placement of the whole stitched mIF (pre-dearray) on the whole H&E, at low
     resolution.
   - Unattended: an ambiguous placement is reported in QC, not stopped on.
4. **Crop**, per core (TMA) or once (whole slide).
   - Map the mIF region onto the H&E through step 3 and crop the H&E with a margin
     (Levente: 500 µm).
   - The mIF core comes from Coreograph as today.
5. **Register**, one VALIS job per core: rigid (seeded by step 3), non-rigid, optional micro.
   - The mIF side is the last cycle's DNA channel.
   - Writes both maps and `registration.json` (settings, versions, time, peak memory, status).
   - **On failure:** the task still completes, possibly without maps, and records why. That
     covers exceptions, no tissue overlap and a missing core. An out-of-memory kill after
     retries is caught at the Nextflow level. Step 7 then uses the coarse placement.
   - On a whole slide this is one long job (Levente: 8 CPUs, 256 GB, up to 24 h). Accepted: it
     runs alongside segmentation.
6. **Registration QC.** Levente's `qc.py`: auto landmarks, folded %, round trip, crops. Plus
   validation landmarks when supplied.
7. **Warp.** Pull the native H&E crop through the mIF→H&E map onto the N× mIF grid, as the
   track's output (not yet in a store).
   - Outside the image: white.
   - The map is the finest stage that exists for that core: micro, non-rigid, rigid, or the
     coarse placement.
8. **Join, before QC.** Add the warped H&E to the core's store as image element `he` (channels
   `r,g,b`, `Scale(1/N)`).

**Proposed outputs:**

- `<outdir>/he/{sample}.ome.tif` (the cycle-sheet sample: the slide on a TMA)
- `<outdir>/registration/{sample}/` with `maps/`, `qc/` and `registration.json`
- an H&E section in the existing QC report

## Spikes before the build

Throwaway, on the cluster, in this order. Each can change the design, so the plan stops after
them for a decision. The user submits the jobs.

1. **One real `.czi`.**
   - `showinf -nopix -omexml`: compression, scenes, pixel size, whether ZEN already wrote
     stitched positions.
   - Place tiles at stored positions with bioformats2raw/raw2ometiff and inspect seams at 100%.
     Compare against Levente's `aicspylibczi` output.
2. **Cheaper path on one TMA slide.** Does coarse whole-slide placement map the mIF core boxes
   onto the right H&E cores, with enough margin? If not, dearray the H&E too: Coreograph on an
   inverted hematoxylin channel, then match cores by position.
3. **Micro registration on and off** (VALIS #253), on one core with validation landmarks.

## Constraints

- No runtime network.
- Every image is pre-staged and in `tools/container_manifest.py`.
- The VALIS image must bundle `bioformats_package.jar`.
- Optional steps are schema booleans, default `false`.
- Stubs for every new module.
- Levente's scripts keep a header naming him and the source commit.
- Pixel convention as Levente documents it: VALIS µm at pixel centres; SpatialData pixel i on
  `[i, i+1)`.

## Test data

The user is finding a dataset (ideally one whole slide and one TMA, both with `.czi` H&E) and
will draw the QuPath validation landmarks. Until then, the non-rigid-effect claim and accuracy
are unchecked; stubs cover wiring only.

## Left to the builder

- Module boundaries and names.
- How Coreograph's outputs (`coremask`, `centroids`) become core boxes in slide pixels.
- Process labels and resources.
- How the samplesheet carries the H&E path and scene.
- Which existing image serves the warp step.
- Tests: pytest for the N rule, pixel convention (checkerboard: an N×N block mean equals the mIF
  pixel; pyramid level 1 equals the block mean) and point map; stub nf-tests with `use_he` on
  and off, TMA and whole slide.
