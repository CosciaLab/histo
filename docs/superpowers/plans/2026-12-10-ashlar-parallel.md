# Parallel Ashlar Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `ASHLAR` use the CPUs it is given, in one task per slide, with tile positions unchanged and pixels close to v1.22.1.

**Architecture:** A spawn-based process pool (`ashlar/parallel.py`) runs per-tile work (alignment loops, tile read/correct/transform) in workers that open their own readers; the parent keeps everything order-dependent (blend-paste, writing). The pipeline passes `--jobs ${task.cpus}` and a fixed UUID flag, and drops the whole-file `sed`.

**Tech Stack:** Python 3.10, numpy 1.26, scipy 1.15, scikit-image 0.25, tifffile 2025.5.10, pyjnius + Bio-Formats 8.5.0, `concurrent.futures` (spawn); Nextflow DSL2 module; Docker → Apptainer.

**Spec:** `docs/superpowers/specs/2026-12-10-ashlar-parallel-design.md`

## Global Constraints

- Fork repo `/Users/jnimoca/Jose_BI/1_Repositories/ashlar`, new branch `parallel` from `origin/master` (that is `v1.22.1+histo`, the released image). Not from `histo-qc`, which lacks the imagecodecs fix.
- Pipeline repo branch `feat/ashlar-parallel` (exists, spec committed).
- No new Python dependencies; pins stay in `docker/constraints.txt`.
- Workers start with `spawn` only (a JVM does not survive `fork`).
- `--jobs 1` (default) is the serial path. Pixel data, `tiles.csv` and `edges.csv` are identical for every `--jobs` value.
- Tile positions identical to v1.22.1. Per channel vs v1.22.1: r ≥ 0.999 after a σ = 1 px blur, and raw r ≥ 0.99.
- One `tifffile.TiffWriter`, same tile order; only `maxworkers` is added.
- Parallelism covers Bio-Formats readers (with barrel correction and flips), one well, pyramid OME-TIFF. `--plates` or non-pyramid output with `--jobs > 1`: warn and run serially.
- Image `docker.io/josenimo/ashlar:1.22.2`, git tag `v1.22.2+histo`.
- The agent never runs `git push`, `docker push`, `sbatch` or `srun`. The user pushes and submits.
- Commits: one concern each, title < 60 chars, body short, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Local data: `~/Jose_BI/00_datasets/public/mcmicro_exemplar00{1,2}`. Local outputs go in `~/Jose_BI/8_Troubleshooting/ashlar_parallel/` (refs/, runs/), not in either repo.

## Review Focus

1. A worker dies (OOM kill, segfault in the JVM): the run must exit non-zero with a clear message, not hang. Test in Task 2 (`test_worker_death_raises`).
2. One tile fails to read or register: the error names the item and keeps its exception type. Test in Task 2 (`test_error_names_item`).
3. SLURM kills the job or an exception escapes: no worker processes survive and the pool's temp files are removed. Test in Task 2 (`test_exit_terminates_workers_and_cleans`).
4. Tiles partly or fully outside the mosaic, negative positions, zero area after the sub-pixel crop: same result as today's `paste`. Test in Task 4 (`test_paste_equals_prepare_then_paste_prepared` grid).
5. Real Bio-Formats readers re-opened in spawned workers, including flips: identical output to `--jobs 1`. Test in Task 7 (exemplar runs).

---

### Task 0: Environments and v1.22.1 references

**Files:** none committed.

- [ ] **Step 1:** In the fork, `git fetch origin && git checkout -b parallel origin/master`. Expected: `git describe --tags` prints `v1.22.1+histo`.
- [ ] **Step 2:** Create the dev env: `export JAVA_HOME=$(/usr/libexec/java_home)`; `uv venv --python 3.10 .venv`; `PIP_CONSTRAINT=docker/constraints.txt uv pip install -e . pytest` (setup.py downloads the Bio-Formats jar). Run `.venv/bin/python -m pytest tests -q`. Expected: all pass.
- [ ] **Step 3:** Create the reference env from the tag: `git worktree add ../ashlar-ref v1.22.1+histo`, then a separate venv there with the same install. Expected: `../ashlar-ref/.venv/bin/ashlar --version` contains `1.22.1`.
- [ ] **Step 4:** Make the v1.22.1 references in `~/Jose_BI/8_Troubleshooting/ashlar_parallel/refs/`, each with `--qc-output <name>_qc`, and note the wall time of each run:
  - `ex001`: the three `mcmicro_exemplar001/raw` files, `-m 30` plus their dfp/ffp from `illumination/`.
  - `ex002`: `mcmicro_exemplar002/raw/exemplar-002-cycle-0{1,2,3}.ome.tiff`, `-m 30` plus the matching cycle dfp/ffp.

  Expected: two `.ome.tif` files plus QC dirs with `tiles.csv`.

### Task 1: Phase timings in the log

**Files:**

- Modify: `ashlar/reg.py` (`PyramidWriter.base_tiles`, `PyramidWriter.run`)
- Test: `tests/test_writer.py` (new)

**Interfaces:**

- Produces: `tests/synthetic.py` (moved out of `tests/test_qc.py`: `ArrayMetadata`, `ArrayReader`, `texture`, `make_cycle`, plus `make_aligners() -> list` running the fixture's three-cycle alignment). Spawned workers must import these by module name, so they cannot live in a test module. `test_qc.py` imports from it unchanged in behaviour.

- [ ] **Step 1: Write the failing test.** `test_writer_logs_phase_timings(tmp_path, capsys)` builds `Mosaic`s from `make_aligners()` (synthetic tiles, 2 channels), runs `PyramidWriter(..., tile_size=128, verbose=True).run()`, and asserts the output matches `r"Channel 0: assembled in \d+\.\d s"`, `r"Base level written in \d+\.\d s"` and `r"Level 1 \(.*\) written in \d+\.\d s"`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_writer.py -q`. Expected: FAIL (no match).
- [ ] **Step 3:** Time `assemble_channel` in `base_tiles` and each `tiff.write` in `run` with `time.perf_counter()`. Print only when `verbose`.
- [ ] **Step 4:** Run the full suite. Expected: PASS.
- [ ] **Step 5:** Commit twice: "Move synthetic test data into tests/synthetic.py", then "Log assembly, write and pyramid timings".

### Task 2: `TilePool`

**Files:**

- Create: `ashlar/parallel.py`
- Test: `tests/test_parallel.py`

**Interfaces:**

- Produces:
  - `class TilePool(jobs: int = 1, max_in_flight: int | None = None)`, used as a context manager. `pool.jobs: int`.
  - `pool.imap(fn: Callable[[C, T], R], context: C, items: Iterable[T]) -> Iterator[R]`. Results come in item order. At most `max_in_flight` (default `4 * jobs`) items are pending.
  - `jobs <= 1`: calls `fn(context, item)` inline, with no pickling.
  - `jobs > 1`: pickles `context` once per `imap` call to a file in a `tempfile.mkdtemp(prefix="ashlar-pool-", dir=os.getcwd())` dir. Each task sends only that path. Workers unpickle once and cache by path, keeping the last 4.
  - Pickling a `TilePool` yields `TilePool(1)`, so objects carrying a pool reach workers with a serial one.
  - `__exit__`: cancel pending futures, terminate and join workers, delete the temp dir.

- [ ] **Step 1: Write the failing tests** (module-level helper functions in `tests/synthetic.py` so workers can import them):
  - `test_inline_and_parallel_agree`: `list(TilePool(1).imap(square_plus, 3, range(50))) == list(TilePool(3).imap(...)) == [i*i + 3 for i in range(50)]`.
  - `test_context_unpickled_once_per_worker`: the context's `__setstate__` records the PID to a file in `tmp_path`. After `imap` over 100 items with `jobs=2`, there are at most 2 distinct lines.
  - `test_bounded_in_flight`: a generator records how many items were pulled; when the first result is received, at most `max_in_flight + 1` have been pulled (`max_in_flight=4`).
  - `test_error_names_item`: `fn` raises `ValueError` for item 3. `pytest.raises(ValueError)`, and `capsys` stderr contains `"item 3"`.
  - `test_worker_death_raises`: `fn` calls `os._exit(1)` on item 2. Raises `concurrent.futures.process.BrokenProcessPool` within 60 s.
  - `test_exit_terminates_workers_and_cleans`: raise inside `with TilePool(2) as p:` after one `imap`. Afterwards every worker `.is_alive()` is False and the temp dir no longer exists.
  - `test_pool_pickles_as_serial`: `pickle.loads(pickle.dumps(TilePool(4))).jobs == 1`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_parallel.py -q`. Expected: FAIL (import error).
- [ ] **Step 3:** Implement `ashlar/parallel.py`: `ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("spawn"))`, a deque of futures for ordering and the bound, and a module-level worker entry `_run(ctx_path, fn, item)`. On a task exception, print `f"ashlar: parallel task failed on item {item!r}"` to stderr in the parent, then re-raise.
- [ ] **Step 4:** Run the suite. Expected: PASS.
- [ ] **Step 5:** Commit "Add TilePool for ordered spawn-based work".

### Task 3: `--jobs` and parallel alignment

**Files:**

- Modify: `ashlar/reg.py` (`EdgeAligner`, `LayerAligner`), `ashlar/thumbnail.py` (`make_thumbnail`), `ashlar/scripts/ashlar.py` (flag, `process_single`, `process_plates`), `README.md` (one short "Parallel processing" paragraph)
- Test: `tests/test_parallel_align.py`

**Interfaces:**

- Consumes: `TilePool`, `tests/synthetic.make_aligners`.
- Produces:
  - `EdgeAligner(..., pool: TilePool | None = None)` and `LayerAligner(..., pool: TilePool | None = None)`; `None` means `TilePool(1)`. Same for `make_thumbnail(reader, channel=0, scale=0.05, pool=None)`.
  - Module-level worker functions in `reg.py`:
    - `_ea_energy(aligner, i) -> float`
    - `_ea_null_error(aligner, job) -> float`, where `job = (t1, t2, o1, o2, w)`
    - `_ea_register_edge(aligner, key) -> tuple[np.ndarray, float]`
    - `_la_angle(aligner, i) -> float`
    - `_la_register(aligner, i) -> tuple[tuple, float]`
  - In `thumbnail.py`: `_thumb_tile(ctx, i) -> np.ndarray`, where `ctx = (reader, channel, scale)`.
  - CLI: `--jobs N` (int ≥ 1, default 1).

- [ ] **Step 1: Write the failing test.** `test_alignment_identical_across_jobs`: run the synthetic three-cycle alignment with `TilePool(1)` and with `TilePool(3)`. Assert `np.array_equal` for:
  - `EdgeAligner`: `positions`, `foreground`, `max_error`, `all_errors`, `_cache`;
  - each `LayerAligner`: `shifts`, `errors`, `angles` (`equal_nan=True`), `positions`;
  - the reader thumbnails.
- [ ] **Step 2:** Run it. Expected: FAIL (`pool` is not a parameter).
- [ ] **Step 3:** Swap each per-tile loop for `self.pool.imap` (`identify_foreground`, the error loop of `compute_threshold`, `register_all` in both aligners, `refine_cycle_angle`, the thumbnail read-and-rescale). Random pairs stay generated in the parent with the same RNG. `EdgeAligner.register_all` maps over sorted keys and fills `self._cache` in the parent. Thumbnail blend-paste stays in the parent, in order.
- [ ] **Step 4:** Add `test_cli_jobs_plates_falls_back` (calls `main([... "--plates", "--jobs", "2"])` on a monkeypatched `process_plates`, and asserts a warning containing "serially" with `jobs` forced to 1). In `process_single`, open `with TilePool(args.jobs) as pool:` around alignment and writing, and pass `pool` on.
- [ ] **Step 5:** Run the full suite. Expected: PASS.
- [ ] **Step 6:** Commit "Parallelise alignment loops with --jobs".

### Task 4: Parallel tile assembly and writer threads

**Files:**

- Modify: `ashlar/utils.py` (`paste`), `ashlar/reg.py` (`Mosaic`, `PyramidWriter`)
- Test: `tests/test_paste.py`, `tests/test_parallel_mosaic.py`

**Interfaces:**

- Produces:
  - `utils.PreparedTile = namedtuple("PreparedTile", "img yi xi")`. `img` is already rotated, shifted, cropped to the target bounds and converted to the target dtype. `(yi, xi)` is its top-left in the target.
  - `utils.prepare_tile(img, pos, angle, target_shape, target_dtype) -> PreparedTile | None`
  - `utils.paste_prepared(target, tile: PreparedTile, func=None) -> None`
  - `utils.paste(target, img, pos, angle, func=None)` keeps its signature and becomes `prepare_tile` + `paste_prepared`.
  - `Mosaic(..., pool=None)`; `reg._mosaic_tile(mosaic, (channel, si)) -> PreparedTile | None`.
  - `PyramidWriter` passes `maxworkers=self.ref_mosaic.pool.jobs` to every `tiff.write`.

- [ ] **Step 1: Write the failing tests.**
  - `test_paste_equals_prepare_then_paste_prepared`: copy today's `paste` body into the test as `_paste_v1221`. Parametrise:
    - angle ∈ {0, 0.8};
    - pos ∈ {(10, 10), (10.4, 7.6), (-5.3, 3.2), (290.5, 10), (400, 400)} on a (300, 300) uint16 target pre-filled on its top half;
    - func ∈ {None, `utils.pastefunc_blend`, `np.maximum`}.

    Assert `np.array_equal` with `_paste_v1221`.

  - `test_mosaic_identical_across_jobs`: `Mosaic.assemble_channel(c)` for each synthetic cycle and channel, with pools of 1 and 3, gives equal arrays.

- [ ] **Step 2:** Run them. Expected: FAIL (`prepare_tile` missing).
- [ ] **Step 3:** Split `paste`. Make `assemble_channel` consume `self.pool.imap(_mosaic_tile, self, ((channel, si) for si in ...))` and call `paste_prepared` with `self.pastefunc` in order. Add `maxworkers` to the writer.
- [ ] **Step 4:** Run the full suite. Expected: PASS.
- [ ] **Step 5:** Commit "Assemble tiles in parallel; parent blends in order", then "Use the task's CPUs for tile compression".

### Task 5: One interpolation per tile, float32

**Files:**

- Modify: `ashlar/utils.py` (`prepare_tile`), `ashlar/reg.py` (`Mosaic.correct_illumination` and the profile loading, to float32)
- Test: `tests/test_paste.py`

- [ ] **Step 1: Write the failing test.** `test_single_interpolation_close_to_two_step`: on `synthetic.texture((400, 400))` scaled to [0, 1], compare `prepare_tile` with angle 0.8 and pos (10.4, 7.6) against `_paste_v1221` into empty targets. Assert:
  - Pearson r ≥ 0.999 on pixels both outputs cover, ignoring a 3-px border;
  - `skimage.registration.phase_cross_correlation(a, b, upsample_factor=20)` shift magnitude < 0.05 px;
  - the dtype of `prepare_tile`'s intermediate is float32 (expose `utils._transform_tile(img, angle, frac) -> np.ndarray` and assert its `.dtype`).
- [ ] **Step 2:** Run it. Expected: FAIL (`_transform_tile` missing).
- [ ] **Step 3:** Implement `_transform_tile` as one `scipy.ndimage.affine_transform` (spline order 3, as today) whose output shape matches `ndimage.rotate(reshape=True)`, with the fractional shift folded into the offset. Keep today's losing-side row/column crop.
- [ ] **Step 4:** Update `test_paste_equals_prepare_then_paste_prepared`: exact equality only where angle == 0 and pos is whole; otherwise r ≥ 0.999 and largest difference ≤ 1 % of the uint16 range. Run the full suite. Expected: PASS. `test_mosaic_identical_across_jobs` must still pass exactly.
- [ ] **Step 5:** Commit "Rotate and shift tiles in one float32 pass".

### Task 6: `--fixed-uuid`

**Files:**

- Modify: `ashlar/reg.py` (`PyramidWriter(..., uuid=None)`), `ashlar/scripts/ashlar.py`
- Test: `tests/test_writer.py`

- [ ] **Step 1: Write the failing test.** `test_fixed_uuid_is_stable`: write the synthetic pyramid twice to the same filename in two dirs with `uuid=reg.fixed_uuid("x.ome.tif")`. Assert:
  - the files are byte-identical;
  - `tifffile.TiffFile(p).pages[0].description` contains `UUID="urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, "x.ome.tif"))`.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Add `reg.fixed_uuid(filename: str) -> str`, set `metadata["UUID"]` in `PyramidWriter.run` when given, and add a CLI flag `--fixed-uuid` (UUID derived from the output filename).
- [ ] **Step 4:** Run the suite. Expected: PASS.
- [ ] **Step 5:** Commit "Add --fixed-uuid for reproducible output".

### Task 7: Local end-to-end checks

**Files:**

- Create: `tools/compare_mosaics.py` (fork; not packaged)

**Interfaces:**

- Produces: `python tools/compare_mosaics.py A.ome.tif B.ome.tif [--level N] [--tiles A_qc/tiles.csv B_qc/tiles.csv]`. It prints one TSV row per channel (`channel r r_blur max_abs_diff`, r over pixels non-zero in both, `r_blur` after a σ = 1 px Gaussian blur of each tile read) and `positions_identical true|false`. It exits 1 if any r_blur < 0.999, any r < 0.99, or positions differ. Reads by zarr tile, never the whole image.

- [ ] **Step 1:** Write the script. Self-check: comparing a reference with itself prints r = 1.0 for every channel and exits 0.
- [ ] **Step 2:** Run the new code on ex001 and ex002 with `--jobs 1` and `--jobs 4`, plus `--fixed-uuid` and `--qc-output`, into `runs/`. Note the wall times.
- [ ] **Step 3:** Determinism. `compare_mosaics.py jobs1 jobs4 --tiles ...` gives r = 1.0, max diff 0 and positions identical for both exemplars; `cmp` on the two `edges.csv` reports no difference.
- [ ] **Step 4:** Against v1.22.1. `compare_mosaics.py refs/exXXX runs/exXXX_jobs4 --tiles ...` exits 0 for both. Record each channel's r and max diff in the Task 8 tag message.
- [ ] **Step 5:** Readable. `java -cp <venv site-packages>/ashlar/jars/bioformats_package.jar loci.formats.tools.ImageInfo -nopix runs/ex002_jobs4.ome.tif` exits 0 and lists every series. tifffile opens every pyramid level.
- [ ] **Step 6:** Commit "Add compare_mosaics.py for release checks".

### Task 8: Image

**Files:**

- Modify: `README.md` (fork: version note), `.github/workflows/ci.yml` (add `--jobs 2 --fixed-uuid` to the container test run)

- [ ] **Step 1:** Ask the user to start Docker Desktop. Build with `docker build --platform linux/amd64 -t docker.io/josenimo/ashlar:1.22.2 .`. Expected: `ashlar --version` in the image prints `1.22.2`, after Step 3's tag.
- [ ] **Step 2:** In the container, run ex001 with `--jobs 2 --fixed-uuid --qc-output qc` (as in CI). Expected: exit 0. `compare_mosaics.py --exact` against `refs/ex001` exits 0.
- [ ] **Step 3:** Commit the CI change. Tag `v1.22.2+histo` with a message holding the Task 7 numbers, then rebuild so versioneer reads the tag.
- [ ] **Step 4:** Hand over to the user: push branch `parallel` and the tag, push the image, open the fork PR into `master`. Record the pushed digest in the pipeline's `docs/decisions.md` (Task 9).

### Task 9: Pipeline module

**Files:**

- Modify: `modules/nf-core/ashlar/main.nf`, `modules/nf-core/ashlar/ashlar.diff` (regenerated), `containers.tsv` (regenerated), `CHANGELOG.md`, `docs/decisions.md` (Ashlar container entry)

- [ ] **Step 1:** In `main.nf`, set the container to `docker.io/josenimo/ashlar:1.22.2`. Add `--jobs ${task.cpus} --fixed-uuid` to the command, before `${args}`, so a user's `ashlar_args` can still override. Delete the `sed -i` line. Update the PATCH comment to mention `--jobs`. The stub is unchanged (same outputs).
- [ ] **Step 2:** `nf-core modules patch ashlar`. Expected: `ashlar.diff` updated, `modules.json` unchanged except the patch.
- [ ] **Step 3:** `tools/container_manifest.py`, then `tools/container_manifest.py --check`. Expected: exit 0, one changed row.
- [ ] **Step 4:** Add a CHANGELOG line ("Ashlar uses all task CPUs; 1.22.2"), and in `docs/decisions.md` one line on the parallel fork and `--fixed-uuid` replacing `sed`, with the image digest.
- [ ] **Step 5:** Run `prek run --all-files`, `nf-core pipelines lint`, and `nf-test test --tag stub,validation`. Expected: all pass. A stub run on the Mac (`-profile test,docker -stub`) completes.
- [ ] **Step 6:** Commit "Ashlar 1.22.2: --jobs and fixed UUID, no sed".

### Task 10: Cluster benchmark (user submits)

**Files:**

- Create: `/Volumes/AG_Coscia/Jose/HISTO/test20_ashlar_parallel/{README.md,bench_ashlar.sh,compare.sh,run_subset_pipeline.sh}`

- [ ] **Step 1:** Read the real input paths (czi plus BaSiCPy dfp/ffp) and the Ashlar args from the `.command.sh` of the ASHLAR task in test18 `01_subset_default` and test17 `03_K79`. Get their work dirs from the execution traces' `hash` column.
- [ ] **Step 2:** Write `bench_ashlar.sh`: sbatch header with `--cpus-per-task` from `$1` and `--mem=100G` (subset) or `150G` (K79). It runs `apptainer exec $NXF_SINGULARITY_CACHEDIR/<1.22.2 sif> ashlar <args> --jobs $SLURM_CPUS_PER_TASK --fixed-uuid --qc-output ...` and prints `sacct -j $SLURM_JOB_ID -o JobID,MaxRSS,Elapsed` at the end (`/usr/bin/time -v` reports one process only, not parent plus workers). `compare.sh` runs `compare_mosaics.py --exact` from the same image against the old outputs, at `--level 1` for K79.
- [ ] **Step 3:** Write `run_subset_pipeline.sh`: test18 `01_subset_default` params on branch `feat/ashlar-parallel`, then compare cell counts with test18's using the existing `check_test18.py`.
- [ ] **Step 4:** Give the user the commands in submission order, and wait:
  1. stage the `.sif` (~2 h);
  2. subset at 4, 8 and 16 CPUs;
  3. the subset pipeline run;
  4. K79 at the knee.

  Before K79, state the cost: the K79 output is about 80 GB under the test dir, deleted after `compare.sh`.

### Task 11: Settle resources from the results

**Files:**

- Modify: `conf/sizes.config` (ASHLAR CPUs per tier), `ROADMAP.md`, `docs/decisions.md`, `CHANGELOG.md`

- [ ] **Step 1:** From the logs, tabulate wall time and phase timings per CPU count. Pick the knee: the smallest CPU count within 15 % of the best time.
- [ ] **Step 2:** Set ASHLAR `cpus` in `size_medium`, `size_large` and `size_huge` to the knee (never below today's). Keep memory unless the `sacct` MaxRSS says otherwise. Put one comment per tier citing the measured run.
- [ ] **Step 3:** If K79 takes longer than 1 h 57 m (3× its 5 h 50 m baseline), add a ROADMAP item. It names the measured serial floor (parent blend, pyramid) and two next levers: blend weights from tile geometry instead of from the painted mosaic (upstream's FIXME), or approach B for very large images.
- [ ] **Step 4:** Run `prek run --all-files`. Commit "Ashlar CPUs per tier from test20".
