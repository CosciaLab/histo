# Automatic Size Tiers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The pipeline picks each slide's resource tier from its input size and gives TMA cores their own tier; users no longer pass `size_*`.

**Architecture:** Two Groovy functions in `modules/local/utils.nf` measure input bytes and map them to a tier; samplesheet parsing puts `size_tier` into each sample's meta and logs it; dearrayed cores become `size_tier: 'core'` with `slide_size_tier`. `conf/sizes.config` loses its `profiles` scope: one `withName` block per process, each directive a tier-keyed map. Values come from test19 traces through a new `tools/resource_report.py`.

**Tech Stack:** Nextflow 25.10 DSL2 (strict syntax), nf-test, Python 3 + pytest (uv), prek.

**Spec:** `docs/superpowers/specs/2026-12-11-automatic-size-tiers-design.md`

## Global Constraints

- Tiers: `tiny` < 1 GB <= `small` < 50 GB <= `medium` < 200 GB <= `huge`, decimal GB (1e9 bytes), on the sum of a sample's IF cycle files (`image_tiles`) or the pre-stitched `data_path` (a directory: the sum of its files).
- Cores: `size_tier: 'core'`, `slide_size_tier: <slide's tier>`.
- Lookup per directive: row value for `meta.size_tier`, else row value for `meta.slide_size_tier`, else `huge`; times `task.attempt`.
- Values (spec "Requests"): memory = peak x 1.25 (slide tiers: highest peak per input GB x tier top x 1.25), whole GB, >= 2 GB; CPUs = ceil(p95 used x 1.25), >= 1, except HE_REGISTER 8 and BIOFORMATS2RAW 12; time = 2 x max runtime (slide tiers: scaled to tier top first), rounded up to 30 min, >= 1 h. Slide-tier values never above today's. Unmeasured: today's value, comment "not measured". `tiny` keeps today's `size_tiny` values. `huge` keeps today's `size_huge` values.
- `maxRetries` stays 2 everywhere; `size_huge`'s 3 goes.
- `size_tiny|small|medium|huge` stay as empty profiles for one release (the histo-dropbox maps its `size:` key to them).
- Log line, exactly: `<sample>: inputs <GB with 1 decimal> GB -> size tier <tier>`.
- No new user parameter. Never `git push`, never `sbatch`: cluster steps are handed to the user.
- Commits: small, title < 60 chars, `git add` explicit paths, end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Starts from `dev` after 4.0.0 (#146 QC tabs, #149 parallel Ashlar, #148 H&E micro all merged). Line numbers below are pre-#146: find sites by content.
- QC and slide-report metas stay `[id:]` (spec "Carrying it"): #146's `dearray_qc` `subMap('id')`, H&E `slide_qc`, and the per-slide grouping before MERGE_REPORT. QC_REPORT, MERGE_REPORT, CORE_REGIONS get fixed values, no tier.
- `HE_REGISTER`'s `ext.args` in `conf/modules.config` (micro on whole slides, #148) stays on `meta.slide`.

## Review Focus

1. **A slide meta that gains `size_tier` no longer matches an `[id:]`-keyed join and the sample silently disappears.** Expected: every stub test's task counts unchanged (Task 3 runs all stub tests; counts are their assertions).
2. **A pre-stitched `data_path` that is a directory** (nf-test's `.`, a Zarr). Expected: summed, run proceeds (Task 1 test `a directory is the sum of its files`; Task 3 default stub test logs a tier).
3. **An input whose size cannot be read** (remote URL, permissions). Expected: tier `huge`, a warning, the run continues (Task 1 test `an unreadable size is null`, Task 3 maps null to `huge`).
4. **A process reached by a meta without `size_tier`** (an unforeseen rebuild site). Expected: `huge` values, no closure error (Task 4 test: every stub test still passes; one test asserts a missing tier resolves to `huge`).
5. **A launch still passing `-profile ...,size_medium`.** Expected: runs, warns once that the profile is ignored (Task 3 test).
6. **A slide's dearray and H&E report files split into two groups** because one side gained `size_tier` (#146's `groupTuple` in `workflows/histo.nf`). Expected: `tests/tma.nf.test` and `tests/he.nf.test` MERGE_REPORT counts unchanged.

---

### Task 1: Measure inputs and pick a tier

**Files:**

- Modify: `modules/local/utils.nf` (append after `instansegGpuMaxChannels()`)
- Test: `tests/size_tier.nf.test`

**Interfaces:**

- Produces: `sizeTierBounds() -> Map` (`[tiny: 1e9, small: 50e9, medium: 200e9]`, upper bounds in bytes); `sizeTier(Long bytes) -> String` (`'tiny'|'small'|'medium'|'huge'`); `inputBytes(List paths) -> Long` (sum of sizes; directories walked recursively; `error("Input not found: <path>")` if a path does not exist; `null` if a size cannot be read).

- [ ] **Step 1: Write the failing tests** in `tests/size_tier.nf.test` (style of `tests/patch_batches.nf.test`, tags `unit`, `validation`):
  - `sizeTier`: `999_999_999L -> 'tiny'`, `1_000_000_000L -> 'small'`, `49_999_999_999L -> 'small'`, `50_000_000_000L -> 'medium'`, `199_999_999_999L -> 'medium'`, `200_000_000_000L -> 'huge'`.
  - `inputBytes([file("${baseDir}/tests/samplesheet.csv")])` (interpolate nf-test's `baseDir` into the function block, as `tests/tma.nf.test` does for paths) equals `new File("$baseDir/tests/samplesheet.csv").length()`.
  - `a list is the sum`: two files, result is the sum of both `length()`s.
  - `a directory is the sum of its files`: `inputBytes([file("${baseDir}/tests/stub_data")])` equals the recursive sum of `length()` of files under it (compute in the `then` block with `Files.walk`).
  - `a missing path fails`: `function.failed`, stdout/stderr contains `Input not found`.
- [ ] **Step 2: Run** `nf-test test tests/size_tier.nf.test` — expected FAIL (functions not defined).
- [ ] **Step 3: Implement** the three functions in `modules/local/utils.nf`. One-line why-comment each. `inputBytes` catches only the size read (`IOException`, `UnsupportedOperationException`) and returns `null`; existence is checked first with `Path.exists()`.
- [ ] **Step 4: Run** `nf-test test tests/size_tier.nf.test` — expected PASS; `prek run --files modules/local/utils.nf tests/size_tier.nf.test` clean.
- [ ] **Step 5: Commit** `Add sizeTier and inputBytes`.

### Task 2: Calibration tool

**Files:**

- Create: `tools/resource_report.py` (start from `/Volumes/AG_Coscia/Jose/HISTO/test19_full_slides/runs/dev_f32f23d/20261210-102358_4142497/resource_report/scripts/resource_report.py`, which has the trace parsing)
- Test: `tests/unit/test_resource_report.py`

**Interfaces:**

- CLI: `tools/resource_report.py --trace PATH [--trace PATH ...] (--sample NAME=GB ... | --log PATH ...) [--out TSV]`. `--log` reads the Task 3 log line from `.nextflow.log` files.
- Functions: `parse_duration(s: str) -> float | None` (seconds; `"1h 2m 3s"`, `"45.3s"`, `"500ms"`, `"-"`); `parse_memory(s: str) -> float | None` (GiB, Nextflow's 1024 units); `sample_of(tag: str, samples: list[str]) -> str | None` (longest sample name that prefixes the tag); `tier_of(task_name: str, sample_tier: str) -> str` (`'core'` when the tag matches `_core\d{3}`); `tier_from_gb(gb: float) -> str` (same bounds as `sizeTierBounds`, comment pointing there); `propose(tasks: list[dict], tier: str, input_gb: dict[str, float]) -> dict`.
- Output TSV, one row per process x tier: `process, tier, n, max_peak_gb, peak_gb_per_input_gb, p95_cpus, max_runtime_h, runtime_h_per_input_gb, proposed_cpus, proposed_memory_gb, proposed_time_h`. `huge` rows have empty proposals.

- [ ] **Step 1: Write the failing tests** with a synthetic 4-row trace (tab-separated, Nextflow header) written to `tmp_path`:
  - `test_core_memory_is_peak_plus_quarter`: core task peak `"3.5 GB"` -> `proposed_memory_gb == 5`.
  - `test_slide_memory_scales_to_tier_top`: sample `S=10` GB (small), peak `"4 GB"` -> `ceil(4 / 10 * 50 * 1.25) == 25`.
  - `test_memory_floor_is_2_gb`: peak `"100 MB"` -> 2.
  - `test_time_is_twice_runtime_rounded_to_half_hour_min_1h`: core runtime `"2m 24s"` -> 1.0; core runtime `"50m"` -> 2.0.
  - `test_slide_time_scales_to_tier_top`: small, runtime `"23m"` on 11 GB -> `ceil(23/60/11*50*2 / 0.5) * 0.5` = 3.5.
  - `test_cpus_p95_plus_quarter_min_1`: `%cpu` `"130%"` -> 2; `"40%"` -> 1.
  - `test_sample_of_prefers_longest`: samples `["K10a", "K10a_Subset1"]`, tag `"K10a_Subset1_cycle2"` -> `"K10a_Subset1"`.
  - `test_huge_has_no_proposal`.
  - `test_log_line_parsed`: `"mDVP17_K10a: inputs 107.1 GB -> size tier medium"` -> `{"mDVP17_K10a": 107.1}`.
- [ ] **Step 2: Run** `uv run pytest tests/unit/test_resource_report.py -v` — expected FAIL.
- [ ] **Step 3: Implement** to the interfaces. Failed and aborted tasks are excluded from peaks and runtimes; `PUBLISH_SPATIALDATA` (no trace values) is skipped.
- [ ] **Step 4: Run** the tests — PASS; `prek run --files tools/resource_report.py tests/unit/test_resource_report.py` clean.
- [ ] **Step 5: Produce the proposal for test19** and save it beside the report (not in the repo):

```bash
R=/Volumes/AG_Coscia/Jose/HISTO/test19_full_slides/runs/dev_f32f23d/20261210-102358_4142497
uv run python tools/resource_report.py $(for t in $R/0*/outdir/pipeline_info/execution_trace_*.txt; do echo --trace $t; done) \
  --sample mDVP17_K6a=118.5 --sample mDVP17_K10a=107.1 --sample mDVP17_K79=80.6 --sample mDVP17_K89=120.2 \
  --sample TMA1=42.3 --sample K10a_Subset1=11.0 --out $R/resource_report/proposed_rows.tsv
# H&E as of #148 (cores and the whole subset with micro):
T20=/Volumes/AG_Coscia/Jose/HISTO/test20_he_micro/runs/pr148_34f6216/20261214-155350_4172843
uv run python tools/resource_report.py --trace $T20/01_tma_he/outdir/pipeline_info/execution_trace_*.txt \
  --trace $T20/02_wsi_he/outdir/pipeline_info/execution_trace_*.txt --sample K10a_Subset1=11.0 \
  --out $T20/proposed_rows.tsv
```

Do the same for test22 (`HISTO/test22_qc_tabs/runs/feat-qc-report-tabs_0f59637/20261215-074235_4174751`, QC) and test23 (`HISTO/test23_release/runs/dev_7685792/20261215-092513_4175339`, all steps on the release code; inputs: K10a*Subset1=11.0, TMA1=42.3, exemplars tiny). For ASHLAR, QC*\* and MERGE_REPORT use only test22-23 traces (code changed since test19). test21's ASHLAR benches are not Nextflow traces: take its times from `test21_ashlar_parallel/runs.tsv` by hand (subset 11 GB: 574 s at 4 CPUs; K79 80.6 GB: 8209 s at 8).

Expected: the spec's Values table (2026-12-15), e.g. `BACKSUB core` 2 / 5 / 1, `BASICPY medium` 78 GB, `COREOGRAPH_DETECT` 1 h. Report any row that differs.

- [ ] **Step 6: Commit** `Add tools/resource_report.py`.

### Task 3: Carry the tier

**Files:**

- Modify: `subworkflows/local/utils_nfcore_histo_pipeline/main.nf` (parsing ~105-151, marker sheets ~162-182, resume hint line 80)
- Modify: `subworkflows/local/preprocess_images/main.nf` (lines 41, 65, 83, 93, 95, 136, 142)
- Modify: `workflows/histo.nf` (the `[id: meta.slide, sample: meta.slide]` MERGE_SPATIALDATA meta)
- Test: `tests/default.nf.test`, `tests/tma.nf.test`, `tests/preprocess_images.nf.test` (assertions added); all stub tests rerun

**Interfaces:**

- Consumes: `inputBytes`, `sizeTier` (Task 1).
- Produces: `meta.size_tier` on every IF sample meta from parsing onward and on `ch_markersheet` metas (`[id:, size_tier:]`); cores: `size_tier: 'core'`, `slide_size_tier`; MERGE_SPATIALDATA meta: `[id:, sample:, size_tier: meta.slide_size_tier]`.

- [ ] **Step 1: Write the failing assertions:**
  - `tests/default.nf.test` (pre-stitched): `.nextflow.log` contains `-> size tier tiny`.
  - `tests/tma.nf.test` first test: log contains `testslide: inputs ` and `-> size tier tiny`.
  - New test in `tests/default.nf.test`, `a legacy size profile is ignored with a warning`: profile `"test,size_small"` (if nf-test cannot add a profile per test, put it in a new `tests/legacy_size_profile.nf.test` with `profile "test,size_small"`); `workflow.success` and log contains `size_small is ignored`.
- [ ] **Step 2: Run** `nf-test test tests/default.nf.test tests/tma.nf.test` — expected FAIL on the new assertions.
- [ ] **Step 3: Implement:**
  - Parsing, preprocessing branch: per sample id, `bytes = inputBytes(cycle image_tiles)`, `tier = bytes == null ? 'huge' : sizeTier(bytes)`; add `size_tier` to each cycle meta (after the `modality` filter); `log.info` the exact line (`null`: `"<sample>: input size unreadable -> size tier huge"` via `log.warn`). Marker-sheet metas get the same `size_tier`.
  - Parsing, pre-stitched branch: same from `[data_path]`.
  - `workflow.profile.tokenize(',')` entries matching `size_(tiny|small|medium|huge)`: one `log.warn "-profile <name> is ignored: resources are sized automatically from the input (docs/usage.md#profiles)."`
  - Resume hint (line 80): drop `size_small`.
  - `preprocess_images/main.nf`: every `meta.subMap('id')` on a slide meta becomes `subMap('id', 'size_tier')`; line 136 adds `size_tier: 'core', slide_size_tier: meta.size_tier`; line 142 key becomes `[id: meta.slide, size_tier: meta.slide_size_tier]`. Add `failOnMismatch: true` to the `join` at line 65.
  - `workflows/histo.nf`, MERGE_SPATIALDATA grouping: `[id: meta.slide, sample: meta.slide, size_tier: meta.slide_size_tier]`.
  - Leave #146's `[id:]` QC metas alone (Global Constraints); never add `size_tier` to `dearray_qc`'s `subMap('id')`.
  - Grep the rest (`he_registration`, `learned_features`, `qc`, `histo.nf`) for `[id:` keys joined against slide metas; carry `size_tier` where a join needs it.
- [ ] **Step 4: Run** `nf-test test tests/he_samplesheet.nf.test tests/validate_*.nf.test` and every stub test (`nf-test test --tag stub`) — all PASS, task counts unchanged.
- [ ] **Step 5: Commit** `Carry size tier from input to every task` (one commit; prek clean).

### Task 4: Tiered requests

**Files:**

- Modify: `conf/sizes.config` (rewrite), `conf/gpu.config` (Cellpose block), `conf/base.config` (comment only, if it mentions profiles)
- Test: `tests/tma.nf.test`, `tests/default.nf.test`

**Interfaces:**

- Consumes: `meta.size_tier`, `meta.slide_size_tier` (Task 3); `proposed_rows.tsv` (Task 2).

- [ ] **Step 1: Write the failing tests** (trace `time` column, as `tests/gpu.nf.test` reads it):
  - `tests/tma.nf.test`: every `RESOLVE` row's `time` is `1h` (core row: 2 x 19 s, floored to 1 h).
  - `tests/default.nf.test`: `RESOLVE` `time` is `30m` (tiny row, today's `size_tiny`).
- [ ] **Step 2: Run** both — expected FAIL (today both are size-profile or label values).
- [ ] **Step 3: Write `conf/sizes.config`:**
  - Header comment: tiers are automatic; bounds live in `sizeTierBounds()`; values from `tools/resource_report.py` on the named run; the spec's coverage table says which are measured.
  - Drop the `profiles` scope; keep `size_tiny|small|medium|huge` as empty profiles setting only `params.config_profile_description = 'Ignored: resources are sized automatically'`.
  - One `withName` block per process in the spec's "Processes covered" list. Every directive uses one lookup form:

```groovy
// values illustrative
memory = { def r = [tiny: 4.GB, small: 21.GB, medium: 96.GB, huge: 128.GB, core: 5.GB]
           (r[meta.size_tier] ?: r[meta.slide_size_tier] ?: r.huge) * task.attempt }
```

    If strict syntax rejects the statement form (`prek` Nextflow Lint, or a stub run), use `[...].with { r -> ... }`; same semantics.

- Values: the spec's Values table, confirmed by `proposed_rows.tsv` (Task 2); each block's comment names peaks and sources (`test19 cores`, `test19 05`, `test19 06`, `test19 02-04`) or `not measured`. Slide-tier values capped at today's `size_*` value. H&E slide steps: fixed values, no map. Processes on labels with no tier data keep the label value in non-core tiers.
- `ASHLAR`: CPUs 4/8/16; small 50 GB / 2.5 h from test23 (TMA1 25.7 GB, 63 min); medium time 11.5 h from test21 K79, memory today's, comment `1.22.2 memory not measured at medium`.
- `HE_REGISTER`: `core` from test20 01 and test23 03 (peak 4.6 GB, 1.6 min: 6 GB, 1 h), CPUs 8; `small` from test20 02 and test23 04 (15.7 GB, 16 min on 11 GB with micro: memory capped at today's 48 GB, time 2.5 h), comment that the uncapped estimate is 90 GB; `medium`, `huge` today's whole-slide values, `micro not measured`.
- `QC_METRICS`, `QC_IMAGES`: `core` and `small` from test22-23 (Values); drop the stale `graph over cells` comment (#146 removed clustering).
- `QC_REPORT`, `MERGE_REPORT`, `CORE_REGIONS`: one fixed value each (max measured peak x 1.25, time rule), no map.
- Remove `maxRetries = 3`.
- [ ] **Step 4: `conf/gpu.config`:** Cellpose `cpus = 2`, `memory = { 6.GB * task.attempt }` (test19: 1.0 CPU, 4.1 GB peak), no `workflow.profile` test.
- [ ] **Step 5: Show the user** a table of old vs new values per process and tier (from the config diff) before committing. Wait for their OK.
- [ ] **Step 6: Run** `nf-test test --tag stub` — all PASS including Step 1; add one assertion in `tests/default.nf.test`: no task failed (`workflow.trace.failed().size() == 0`), which covers a missing-tier closure error.
- [ ] **Step 7: Run** `nf-core pipelines lint` and `prek run --all-files` — clean.
- [ ] **Step 8: Commit** `Tiered resource requests` (config + tests).

### Task 5: Docs

**Files:** `docs/usage.md` (Profiles, lines ~240-255, 318, 397), `site/getting-started/usage-guide.md` (11, 46, 52-60, 97), `site/getting-started/step-by-step.md:140`, `site/mdc.md` (10-11, 42), `docs/CONTRIBUTING.md:127-128` + a "Recalibrating resources" paragraph, `tests/exemplar00{1,2}.nf.test:6`, `tools/fetch_exemplars.sh:105-106`, `docs/decisions.md` (replace "Size profiles are one file" with an automatic-tiers entry: why not formulas, why not the static split), `ROADMAP.md` (drop "Resource profiles are estimates"; add the spec's six benchmarks; tier bounds fitted from traces; histo-dropbox: drop its `size:` key), `CHANGELOG.md`.

- [ ] **Step 1:** Edit each. Usage text: size is automatic, the tier table with bounds and `core`, the log line, and that `size_*` profiles are ignored and will be removed. Plain language on `site/` (bench scientists).
- [ ] **Step 2: Verify** `grep -rnE "size_(tiny|small|medium|huge)" docs site/*.md site/getting-started tests tools subworkflows` shows only the deprecation notes and `conf/sizes.config`. `prek run --all-files` clean.
- [ ] **Step 3: Commit** `Docs: automatic size tiers`.

### Task 6: Cluster check (user submits)

Runs on `dev` after this branch merges; it gates the size-tiers release, not the merge.

**Files:** outside the repo: `/fast/AG_Coscia/Jose/HISTO/test24_size_tiers/` (`run_test24.sh`, `params/`, `retry.config`, `check_test24.py`, `README.md`), patterned on test23 (test20-23 are taken). Runner uses `-with-tower` and the `mdc` profile.

- [ ] **Step 1: Write the sets:**
  - `01_retry`: exemplar-002 (`test_exemplar002` profile) with `retry.config`: `BACKSUB` `memory = { task.attempt == 1 ? 500.MB : 8.GB }`, `beforeScript = { task.attempt == 1 ? 'head -c 2G /dev/zero | tail > /dev/null' : '' }`; `TO_SPATIALDATA` `time = { task.attempt == 1 ? 1.min : 1.h }`, `beforeScript = { task.attempt == 1 ? 'sleep 180' : '' }`.
  - `02_tma1`: test23 05 params (small slide + cores).
  - `03_subset_wsi`: test23 04 params (small WSI with H&E).
  - Profiles `singularity,slurm,mdc`, no `size_*`.
- [ ] **Step 2: Checker** `check_test24.py`: 01: BACKSUB and TO_SPATIALDATA each have a failed attempt 1 (exit in 130-145 or 104/175-177) and a COMPLETED attempt 2; 02-03: no failed task; each task's requested memory, CPUs and time equal its tier row (core tasks by `_coreNNN` tag); the log line present per sample. Runs `tools/resource_report.py --log` on each set into `resource_report.tsv`.
- [ ] **Step 3: Hand to the user:** the `sbatch` command and expected runtime (~3 h). Do not submit.
- [ ] **Step 4: Read the results.** If 01's out-of-memory attempt has no exit status (trace `exit` `-`) and the run stopped: change `base.config` `errorStrategy` to also retry when `task.exitStatus == Integer.MAX_VALUE`, add a stub test with an `ext.stub_exit`-style config (as `tests/he_killed.config`) if feasible, commit `Retry tasks killed without an exit code`, and ask the user to rerun 01.
- [ ] **Step 5:** Report to the user: per process and tier, requested vs used for 02-03, and the retry outcome. Update `ROADMAP.md` if a benchmark item was covered.
