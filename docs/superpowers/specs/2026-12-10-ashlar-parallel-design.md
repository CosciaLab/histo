# Parallel Ashlar: design

## Intent

`ASHLAR` is the slowest preprocessing step: 5 h 50 m to 8 h 40 m per mDVP17 slide (test17,
1,000–1,500 tiles × 5 cycles, 21 channels, 130 GB output). It gets 8 CPUs and 150 GB but uses
one CPU (95–108 % in every trace since test15) and 12–14 GB. Goal: use what we already request.
Per-core Ashlar (ROADMAP, separate track) stays out of scope.

Where the time goes (K6a, from `qc.json` timings and file mtimes):

| Phase            | Time      | Cost                                                                                                                                                                                             |
| ---------------- | --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Alignment        | ~2 h 40 m | Thumbnails ~5.5 min per cycle; per-cycle `register_all` (angle refinement + tile registration) ~25 min each for cycles 2–5                                                                       |
| Assembly + write | ~5 h 45 m | 21 × 1,477 tile reads; per tile, illumination correction in float64, `ndimage.rotate` then `ndimage.shift` (two cubic splines); deflate; pyramid; then the module's `sed -i` rewrites all 130 GB |

The split inside "assembly + write" is unmeasured; step 1 below measures it.

## Goals, non-goals, anti-goals

- **Goal:** full slides much faster in one task per slide, same inputs, outputs and QC files.
  3× (K6a ≤ ~2.5 h) is the aim, not a gate: any clear speed-up that passes Verification ships
  (user, 2026-12-10). A shortfall goes in ROADMAP.
- **Non-goals:** per-core Ashlar; splitting `ASHLAR` into several Nextflow processes; changing
  alignment parameters or the algorithm; GPU.
- **Anti-goals:** changed registration (tile positions must not move); an OME-TIFF that tifffile or
  Bio-Formats reads differently; output that depends on the worker count; memory growth that
  triggers OOM retries on 150 GB.

## Constraints

- Output need not be identical to v1.22.1, only "close enough": built from the original tiles,
  no change in tile positions. User decision, 2026-12-10.
- Writing stays conservative: one `tifffile.TiffWriter`, same tile order, no custom parallel write
  (user: tifffile is finicky). Only its own `maxworkers` is set.
- Bio-Formats runs in a JVM through pyjnius; a JVM does not survive `fork`. Workers must start
  with `spawn` and open their own readers from file paths. The reader classes already pickle
  without the Java object (`__getstate__`), so upstream anticipated this.
- Containers pre-staged; `.sif` conversion takes ~2 h, so never block on the cluster image.
- Local checks run on exemplar-001/002 (`~/Jose_BI/00_datasets/public`); K10a subset raw data
  is on `/ceph`, cluster only.

## Approaches

- **A. Parallelise inside the fork (chosen).** One process pool working tile by tile for both
  alignment and assembly, one interpolation per tile, tifffile `maxworkers`. Pipeline graph unchanged; failures
  look as today. Ceiling: one node's I/O and the serial writer.
- B. Split into align → per-channel assembly jobs → merge. More nodes, but three processes,
  ~160 GB intermediates per slide, queue waits, and a serial merge. Not now: one task per slide
  is preferred. Still a viable later step for very large images (user, 2026-12-10); A's
  align/assemble split is what it would build on.
- C. Per-tile tweaks only. Simple, ~2× at best. Folded into A as one commit.

## Design

All fork work on a branch off `histo-qc` in `josenimo/ashlar`
(`/Users/jnimoca/Jose_BI/1_Repositories/ashlar`); one commit per item.

1. **Phase timings.** Log the wall time of assembly per channel, base-level write and each pyramid
   level to stdout (the module tees it to `ashlar.log`). Measures what alignment timings in
   `qc.json` do not cover.
2. **`--jobs N`** (default 1 = today's serial path). The module passes `--jobs ${task.cpus}`.
   Parallelism covers the pipeline's path only: Bio-Formats readers (with optional barrel
   correction and flips), one well, pyramid OME-TIFF. `--plates` and non-pyramid output fall
   back to serial with a warning. Not aimed upstream now, but kept upstream-friendly.
3. **One worker pool, work items are tiles.** `jobs` spawn workers start once; each opens its own
   readers for every cycle file and keeps no tile cache. The parent sends tile indices and the
   pickled aligner state (readers re-open from paths); workers return small results. Memory per
   worker is a few tiles plus a JVM, so the worker count is limited by CPUs and I/O, not by
   channel size or `/dev/shm`, and the larger size tiers need no special case.
   - **Alignment:** pool the per-tile and per-edge loops: thumbnails, `compute_threshold`,
     `EdgeAligner.register_all`, `LayerAligner.refine_cycle_angle` and `register_all`. Cycles run
     one after another, each using the whole pool. Shifts, angles and positions must equal the
     serial run exactly.
   - **Assembly:** for each channel, workers read, correct and transform tiles and return them as
     uint16 with their integer positions; the parent pastes them into the one channel array in
     today's order (results consumed in order), then hands it to the writer. A bounded queue
     lets workers start the next channel while the writer compresses this one. Peak memory stays
     near today's (one channel plus a bounded tile buffer).
4. **One interpolation per tile: deferred.** Tried and reverted (2026-12-10). It also changed the
   alignment thumbnails and left a hard 1-2 px ring at mosaic edges (ex001 ch11 r_blur 0.998),
   for ~12 % local speed. Output stays identical to v1.22.1. Revisit only if cluster timings show
   the worker-side tile transform, not the parent blend, bounds assembly.
5. **Writer threads.** Pass `maxworkers=jobs` to every `tiff.write`. tifffile's default counts the
   node's CPUs, not the task's.
6. **Stable UUID instead of `sed`.** The fork writes a UUID derived from the output filename
   (`--fixed-uuid`; tifffile accepts `metadata["UUID"]`), so the module drops its `sed -i` pass
   over the whole file. Same purpose: reproducible output.
7. **Image.** Tag `v1.22.2+histo`, push `docker.io/josenimo/ashlar:1.22.2`; record the digest.

Pipeline (`feat/ashlar-parallel`): module container bump and `--jobs ${task.cpus}`, drop the `sed`,
`tools/container_manifest.py`, CHANGELOG, `docs/decisions.md` (Ashlar entry), ROADMAP if anything
is deferred. `conf/sizes.config` unchanged unless step 1 numbers say otherwise.

## Verification

- **Determinism (local, exemplar-002):** `--jobs 1` vs `--jobs 4` give identical pixel data and
  identical `tiles.csv` / `edges.csv`.
- **Registration unchanged:** tile positions in `tiles.csv` equal v1.22.1's for exemplar-001/002.
- **Close enough:** per channel vs v1.22.1, Pearson r ≥ 0.999 after a σ = 1 px Gaussian blur of
  both images and raw r ≥ 0.99, both reported with the largest absolute difference, on exemplars
  locally and on the K10a subset (cluster). The blur keeps the gate on structure: one
  interpolation smooths pixel noise less than two, so near-empty channels drop to raw r ≈ 0.995
  (ruling 2026-12-10, Task 5).
- **Readable:** tifffile opens every pyramid level; Bio-Formats `showinf -nopix` parses the
  OME-XML; sopa's `TO_SPATIALDATA` stub-free run on exemplar-002 succeeds.
- **Speed (cluster, user submits):** K10a subset vs 22–23 min baseline at 4, 8 and 16 CPUs to
  find the knee, then one full slide (K79, 5 h 50 m baseline). `conf/sizes.config` CPUs and
  memory follow the knee. Caps: the serial parts (parent pasting, writer, pyramid) and shared
  storage reads; the 32-CPU `resourceLimits` cap is unlikely to matter.
- **Downstream unchanged enough (cluster):** the K10a subset pipeline run, same params as
  test18 `01_subset_default`, gives cell counts within ±2 % of that run. (Exemplar nf-test
  baselines are still null, so they cannot gate this.)
- **References:** v1.22.1 outputs already exist: test18 `01_subset_default` (K10a subset) and
  test17 `03_K79` (`registration/*.ome.tif` + `*_ashlar_qc/tiles.csv`). Exemplars: run v1.22.1
  locally in Docker for a fresh reference.

## Left to the builder

Exactly which aligner state is pickled to workers; queue bounds; whether a later cycle whose
angle is 0 skips the transform; exact log format.
