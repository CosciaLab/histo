# Robust submission and batched segmentation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An sbatch timeout no longer kills a run. Segmentation runs one task per image, method
and target (up to 32 patches) instead of one per patch.

**Architecture:** Nextflow stops resubmitting in place (`executor.retry.maxAttempts = 1`). A
failed submission fails the attempt, and `errorStrategy` retries it in a fresh work dir. The
segmentation fan-out splits each store's patch indices into batches of `patches_per_task`. One
`SEGMENT_PATCHES_*` task loads the model once, loops over its batch, and writes one parquet per
patch. Everything from `RESOLVE` on is unchanged.

**Tech Stack:** Nextflow ≥ 25.10.4 (DSL2, strict config), nf-test, Python 3 (sopa 2.3.0), pytest, bash.

**Spec:** this file's Design section. The decisions come from test17 (2026-12-09) and the user's
answers that day. Evidence: three runs (01, 03, 04) died when an sbatch "Socket timed out" made
Nextflow resubmit into the same work dir, and bash `-C` failed the twin job. Per-patch GPU jobs
measured ~18.5 s of fixed overhead against 8–20 s of compute. K6a needed ~7,500 patch jobs, which
took ~12.5 h at 10 submissions/min.

## Design (decided 2026-12-09)

- **Resubmission vs retry.** Resubmission re-runs `sbatch` in the same work dir and the same
  attempt. Retry is a new attempt with a new hash, a fresh work dir and scaled resources. Only
  retry is safe when sbatch may have accepted the job despite an error.
- Turn resubmission off: `executor.retry.maxAttempts = 1` (`conf/slurm.config`).
- **Submission failures retry**, with resources scaled up as on any retry. The test is on
  `task.previousException?.message?.startsWith('Error submitting process')`. bash `-C` stays.
- `maxRetries` 1 → 2 (`conf/base.config`). `size_huge` keeps its extra retry: 2 → 3.
- `submitRateLimit` `'10/1min'` → `'50/1min'`. queueSize stays 50 and GPU maxForks stays 16.
- **New param `patches_per_task`**, integer, default 32, minimum 1. It applies to CPU and GPU
  alike, and 1 reproduces one task per patch. A TMA core (≤ 28 patches) gets one task per
  core × spec; a whole slide gets ⌈patches / 32⌉.
- **Rename** `SEGMENT_PATCH_*` → `SEGMENT_PATCHES_*`, `modules/local/segment_patch` →
  `modules/local/segment_patches` and `bin/segment_patch.py` → `bin/segment_patches.py`.
- **Time per task** scales with the batch: `(1.h + n × (GPU ? 2.min : 15.min)) × attempt`.
  The GPU rate is ~3× the measured 39 s. The CPU rate is a guess until the cluster validation
  (Task 6) measures it.
- **Memory per task** stays the per-patch request, because one patch is in memory at a time.
  Task 6 checks this on the cluster.

## Global Constraints

- `nextflowVersion = '!>=25.10.4'`; config must parse under strict syntax.
- Edit `nextflow_schema.json` by hand, then lint. Never hand-edit `assets/params_template*.yml`;
  prek regenerates them.
- A module that creates a file needs a stub, and the stub changes in the same commit as its outputs.
- Every image is in `tools/container_manifest.py`; no new images in this plan.
- Small single-concern commits, titles under 60 chars, ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never `git push`.
- Keep `CHANGELOG.md` (Unreleased), `docs/decisions.md` and `conf/slurm.config` current.
  Code comments: one line of "why".
- After rewiring, render the metro map (docs/CONTRIBUTING.md#metro-map) and ask the user to look.
- Run before each commit: `uv run pytest tests/unit -q`, `nf-test test --tag validation` and the
  stub nf-tests touched, and `prek run`. Use `SKIP=schema-lint prek run` only after linting the
  schema standalone.

## Review Focus

- **A batch with a sliver patch** skipped by `min_patch_size`: the batch must still emit that
  index's parquet (sopa writes an empty one today). Pinned in Task 4 (`write_patches` names a
  missing index).
- **A patch count not divisible by `patches_per_task`** (33 → 32 + 1) must not lose or repeat an
  index. Pinned in Task 5 (`patchBatches`).
- **A submission failure in a process with its own errorStrategy** (`HE_REGISTER` ignores
  failures after one retry) must retry, not ignore. Pinned in Task 1 (second fake-SLURM run).
- **Cell ids stay stable**: parquets reach RESOLVE sorted by patch index across batches, or cell
  numbering changes between runs. Pinned in Task 5 (stub test with `patches_per_task = 1`).
- **A batch on CPU outlives its time request**: pinned in Task 5 (trace `time` assertion);
  calibrated in Task 6.

---

### Task 1: Retry failed submissions in a fresh work dir

**Files:**

- Create: `tests/fake_slurm/bin/sbatch`, `tests/fake_slurm/bin/squeue`, `tests/fake_slurm/bin/scancel`, `tests/fake_slurm/fast.config`, `tests/fake_slurm/run.sh`
- Modify: `conf/slurm.config` (executor scope), `conf/base.config:16-17`, `conf/sizes.config:105`, `modules/local/he_register/main.nf:6`, `docs/decisions.md`, `docs/CONTRIBUTING.md` (testing tiers), `CHANGELOG.md`

**Interfaces:**

- Produces: `tests/fake_slurm/run.sh <job-name-regex> [extra nextflow args…]`, which exits 0
  only if the run succeeds after the first sbatch of the first matching job "timed out".

- [ ] **Step 1: Write the fake SLURM and its runner**

`sbatch` (bash), called by Nextflow as `sbatch .command.run` in the task's work dir:

1. Read the job name from the `#SBATCH -J` line.
2. Start `bash .command.run` detached (`nohup … &`) in every case.
3. On the first call for a name matching `$FAKE_SBATCH_FAIL` (no state file for it under
   `$FAKE_SLURM_STATE` yet), create the state file, print
   `sbatch: error: Batch job submission failed: Socket timed out on send/recv operation` to
   stderr and exit 1. This is exactly test17's case: the job was accepted, the reply lost.
4. Otherwise print `Submitted batch job <n>` and exit 0.

`squeue` prints nothing and exits 0; Nextflow then follows each job through `.command.begin` and
`.exitcode`. `scancel` exits 0.

`fast.config` sets `executor { queueStatInterval = '2s'; pollInterval = '2s'; submitRateLimit = '100/1s' }`.

`run.sh`:

- prepends `tests/fake_slurm/bin` to `PATH`;
- exports `FAKE_SBATCH_FAIL=$1` and a fresh `FAKE_SLURM_STATE`;
- runs `nextflow run . -stub -profile test,slurm -c tests/fake_slurm/fast.config --outdir <tmp> "${@:2}"`;
- asserts success, at least one `Failed to submit` in `.nextflow.log`, and two trace rows for
  the matching task with different hashes.

- [ ] **Step 2: Run it on the current config to reproduce test17**

Run: `tests/fake_slurm/run.sh 'SEGMENT_PATCH'`
Expected: FAIL. Nextflow resubmits in place, so `.nextflow.log` contains
`spec.json: cannot overwrite existing file`. If it does not, the fake is wrong; fix it before going on.

- [ ] **Step 3: Implement the config**

- `conf/slurm.config` executor scope:
  `retry.maxAttempts = 1  // sbatch may accept a job yet report an error; never resubmit in place`
- `conf/base.config`: errorStrategy returns `'retry'` when
  `task.previousException?.message?.startsWith('Error submitting process')`, or when the exit
  status is in today's list; otherwise `'finish'`. Set `maxRetries = 2`.
- `conf/sizes.config` size_huge: `maxRetries = 3`.
- `modules/local/he_register/main.nf`: a submission failure retries (≤ 2 attempts) before its
  exit-status rule applies. Keep the one-line comment pointing at `conf/base.config` (config
  files cannot share a function).

- [ ] **Step 4: Run the fake SLURM on both processes**

Run: `tests/fake_slurm/run.sh 'SEGMENT_PATCH'` → PASS.
Run: `tests/fake_slurm/run.sh 'HE_REGISTER' <the H&E stub params of tests/he.nf.test>` → PASS,
with `HE_REGISTER` retried rather than ignored.
Run: `nf-test test --tag validation` and `nf-test test tests/default.nf.test tests/he.nf.test` → PASS.

- [ ] **Step 5: Document and commit**

- `docs/decisions.md`: one paragraph on resubmission vs retry and why bash `-C` stays.
- `docs/CONTRIBUTING.md`: `tests/fake_slurm/run.sh` as a manual test after changes to
  executor or errorStrategy config.
- `CHANGELOG.md` Fixed: an sbatch timeout no longer stops the run.

```bash
git commit -m "Retry failed sbatch in a fresh work dir"
```

### Task 2: Raise the submit rate to 50 per minute

**Files:** Modify `conf/slurm.config` (submitRateLimit and its comment), `CHANGELOG.md` (Changed).

- [ ] **Step 1:** Set `submitRateLimit = '50/1min'`. Comment: a single run's burst; queueSize
      and GPU maxForks still cap concurrency.
- [ ] **Step 2:** Run `nextflow config -profile slurm . | grep -A3 executor` and expect `submitRateLimit = '50/1min'`.
- [ ] **Step 3:** Commit: `Raise SLURM submit rate to 50 per minute`.

### Task 3: Rename SEGMENT_PATCH to SEGMENT_PATCHES (no behaviour change)

**Files:**

- Move: `modules/local/segment_patch/` → `modules/local/segment_patches/`, `bin/segment_patch.py` → `bin/segment_patches.py`, `tests/unit/test_segment_patch.py` → `tests/unit/test_segment_patches.py`
- Modify: `subworkflows/local/segmentation/main.nf:4-7,81-84`, `conf/base.config:62,72`, `conf/gpu.config:14,27`, `conf/sizes.config:8`, every `tests/*.nf.test` hit by `grep -rl SEGMENT_PATCH tests`, `docs/output.md:27-28`, `docs/decisions.md`, `site/getting-started/usage-guide.md:178`, `modules/local/resolve/meta.yml:33`, `bin/project_channels.py:5`, `tests/unit/test_project_channels.py:228`, `docs/pipeline_paths.mmd`, `docs/images/pipeline_paths.svg`, `CHANGELOG.md`

**Interfaces:**

- Produces: processes `SEGMENT_PATCHES_CELLPOSE` and `SEGMENT_PATCHES_INSTANSEG` (one module
  `SEGMENT_PATCHES`) and script `segment_patches.py`, both still taking one `--patch-index`.

- [ ] **Step 1:** `git mv` the three paths, then replace `SEGMENT_PATCH` → `SEGMENT_PATCHES` and
      `segment_patch` → `segment_patches` in the files above. Leave `docs/superpowers/` history alone.
- [ ] **Step 2:** Run `grep -rn "SEGMENT_PATCH\b\|SEGMENT_PATCH_\|segment_patch\b\|segment_patch\.py" --exclude-dir=.git --exclude-dir=superpowers .`. Expected: no hits.
- [ ] **Step 3:** Run `uv run pytest tests/unit -q`, `nf-test test --tag validation` and the
      stub nf-tests in `tests/` → PASS. Re-render the metro map.
- [ ] **Step 4:** Commit: `Rename SEGMENT_PATCH to SEGMENT_PATCHES`.

### Task 4: segment_patches.py segments a list of patches

**Files:**

- Modify: `bin/segment_patches.py`, `tests/unit/test_segment_patches.py`

**Interfaces:**

- Produces:
  - `write_patches(segmentation, indices: list[int], out_dir: Path) -> list[Path]`. It calls
    `segmentation.write_patch_cells(tmp, i)` for each index in order and moves each `{i}.parquet`
    into `out_dir`.
  - It prints one line per patch:
    `[segment_patches] {name} patch {i} ({k}/{n}) {seconds:.1f} s[, peak GPU {GB:.1f} GB]`.
  - It raises `ValueError` naming the index if sopa wrote no parquet for it.
  - CLI: `--patch-indices INT [INT …]` replaces `--patch-index`; `--output` becomes `--out-dir`.

- [ ] **Step 1: Write the failing tests**

```python
class FakeSegmentation:
    def __init__(self, skip=()):
        self.calls, self.skip = [], set(skip)
    def write_patch_cells(self, tmp, i):
        self.calls.append(i)
        if i not in self.skip:
            (Path(tmp) / f"{i}.parquet").write_bytes(b"x")

def test_write_patches_writes_each_index_in_order(tmp_path):
    seg = FakeSegmentation()
    out = write_patches(seg, [4, 5, 6], tmp_path)
    assert seg.calls == [4, 5, 6]
    assert [p.name for p in out] == ["4.parquet", "5.parquet", "6.parquet"]
    assert all(p.parent == tmp_path for p in out)

def test_write_patches_names_a_missing_patch(tmp_path):
    with pytest.raises(ValueError, match="patch 5"):
        write_patches(FakeSegmentation(skip={5}), [4, 5, 6], tmp_path)
```

- [ ] **Step 2:** Run `uv run pytest tests/unit/test_segment_patches.py -q`. Expected: FAIL (`write_patches` undefined).
- [ ] **Step 3:** Implement `write_patches`. Report GPU peak with
      `torch.cuda.max_memory_allocated()`, reset per patch, and only when the device is cuda.
      Then change `main()`: build the method and `StainingSegmentation` once and call
      `write_patches`. Update the module script to
      `--patch-indices ${index}`, `--out-dir .` (still one index; Task 5 passes the batch).
- [ ] **Step 4:** Run `uv run pytest tests/unit -q` and `nf-test test tests/default.nf.test` → PASS.
- [ ] **Step 5:** Commit: `segment_patches.py: segment a list of patches`.

### Task 5: One task per batch of patches_per_task

**Files:**

- Modify: `modules/local/utils.nf` (new function), `nextflow.config` (param), `nextflow_schema.json` (`patches` group: `patches_per_task`, and the `patch_width_pixel` help_text that counts tasks), `modules/local/segment_patches/main.nf`, `modules/local/segment_patches/meta.yml`, `subworkflows/local/segmentation/main.nf:71-95`, `conf/base.config` (time closure), `docs/decisions.md`, `docs/output.md`, `docs/usage.md` (if it explains patch tasks), `CHANGELOG.md`
- Create: `tests/patch_batches.nf.test`
- Test: `tests/default.nf.test`, `tests/gpu.nf.test`, `tests/instanseg.nf.test`, `tests/nuclei_and_cells.nf.test`, `tests/two_methods.nf.test`, `tests/projection.nf.test`, `tests/he.nf.test`, `tests/exemplar001.nf.test`, `tests/exemplar002.nf.test`

**Interfaces:**

- Consumes: `segment_patches.py --patch-indices … --out-dir .` (Task 4).
- Produces:
  - `patchBatches(int n_patches, int per_task) -> List<List<Integer>>`: consecutive indices
    0..n-1, each list at most `per_task` long.
  - Module input `tuple val(meta), path(sdata_path), val(spec), val(indices), val(n_batches)`.
  - Module output `tuple val(meta), val(spec), path("*.parquet"), val(n_batches)`.
  - Tag `"${meta.sample}:${spec.name}:${indices.first()}-${indices.last()}"`.

- [ ] **Step 1: Write the failing tests**

`tests/patch_batches.nf.test` (function tests, tags `unit`, `validation`):

- `patchBatches(2, 32) == [[0, 1]]`
- `patchBatches(64, 32)*.size() == [32, 32]`
- `patchBatches(33, 32) == [(0..31).toList(), [32]]`
- `patchBatches(2, 1) == [[0], [1]]`
- `patchBatches(0, 32)` and `patchBatches(5, 0)` fail with a message naming the argument.

Pipeline stubs (the stub `MAKE_IMAGE_PATCHES` writes 2 patches):

- In every listed `.nf.test`, a count of `2` per method becomes `1` (`4` → `2` in
  `nuclei_and_cells`).
- `tests/two_methods.nf.test` gets one test with `patches_per_task = 1` asserting 2 tasks per
  method, and that `RESOLVE`'s staged inputs are `0.parquet` and `1.parquet` (cell-id order).
- `tests/instanseg.nf.test` (CPU): memory stays `['4 GB']` (one task now), and the trace `time`
  column reads `1h 30m` (1 h + 2 × 15 min). `tests/gpu.nf.test` (InstanSeg test): `1h 4m`
  (1 h + 2 × 2 min). `tests/nextflow.config` caps time at 1 h, so both tests add a test-level
  `config` file raising `resourceLimits.time` to `10.h`. If nf-test formats the time
  differently, adjust the string, not the rule.
- `tests/exemplar001.nf.test`, `tests/exemplar002.nf.test`: `size() > 1` → `size() >= 1`.

- [ ] **Step 2:** Run `nf-test test tests/patch_batches.nf.test tests/default.nf.test`. Expected: FAIL.

- [ ] **Step 3: Implement**

- `patchBatches` in `utils.nf`: `(0..<n).collate(per_task)`, with `error()` for n < 1 or per_task < 1.
- Param `patches_per_task = 32` in `nextflow.config`. Schema entry: type integer, minimum 1,
  default 32. Description: "Patches segmented by one task. A TMA core's patches fit in one task;
  1 gives one task per patch." Lint the schema.
- Subworkflow: replace the per-index `flatMap` with
  `patchBatches(n_patches, params.patches_per_task)`, carrying `n_batches = batches.size()`.
  Group with `groupKey(…, n_batches)`, flatten each batch's parquets, and keep today's sort by
  `baseName.toInteger()`. A single output file arrives as a `Path`, so wrap it with `[it].flatten()`.
- Module: pass `--patch-indices ${indices.join(' ')}`. The stub touches `${i}.parquet` for each index.
- `conf/base.config` `withName: 'SEGMENT_PATCHES_(CELLPOSE|INSTANSEG)'`:
  `time = { (1.h + (task.accelerator ? 2.min : 15.min) * indices.size()) * task.attempt }`
  with the comment "per-patch rates: GPU 3× test17's 39 s; CPU unmeasured (Task 6)".
- Docs:
  - `docs/decisions.md`: why batches (overhead numbers above) and why per-patch parquets stay.
  - `docs/output.md`: table rows become "per batch".
  - `CHANGELOG.md` Changed: segmentation runs `patches_per_task` patches per task, and
    `SEGMENT_PATCH_*` is renamed.

- [ ] **Step 4:** Run `nf-test test --tag validation`, every stub nf-test listed, and
      `uv run pytest tests/unit -q` → PASS. Render the metro map and ask the user to look.
- [ ] **Step 5:** Commit: `Segment patches in batches of patches_per_task`.

### Task 6: Cluster validation (user submits)

**Files:** Create `/Volumes/AG_Coscia/Jose/HISTO/test18_batches/` with params, `run_test18.sh`
and `check_test18.py`, modelled on test17. This is outside the repo; the user reviews it before
`sbatch`.

- [ ] **Step 1: Write the sets**
  - **(a) P06E05_TMA1, GPU.** test17 set 10 unchanged. Expect 1,051,435 cells and per-core
    counts equal to test17's (`tma1_qc/per_core.csv`). The patch grid is unchanged, so cells
    should match. Explain any difference before accepting it.
  - **(b) K10a subset, everything on.** test17 set 05. It needs the core-regions fix
    (`fix/core-regions-crop-size`, 3fcc5a5) merged into dev first.
  - **(c) K10a subset, CPU.** This measures the CPU per-patch rate: trace `realtime` ÷ patches
    per task.
  - **(d) The fake-SLURM check is not repeated**; Task 1 covers it.
- [ ] **Step 2: Checks**
  - Patch-task count = Σ ⌈patches / 32⌉.
  - No retries other than submission failures.
  - `peak_rss` ≤ request for every batch.
  - The GPU log lines show per-patch time and GPU peak.
  - Segmentation wall time per slide, against test17's.
- [ ] **Step 3:** Hand the user the `sbatch` command. Once results are in, set the CPU rate in
      `conf/base.config` from (c) and commit: `Set CPU segmentation time from test18`.
