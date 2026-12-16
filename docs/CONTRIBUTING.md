---
title: Contributing
---

# `CosciaLab/histo`: Contributing guidelines

A personal pipeline with one maintainer and no community contribution process. Report bugs as
a GitHub issue; contact the maintainer if you want to use it.

## Where the conventions live

- [`CLAUDE.md`](../CLAUDE.md): project context, priorities, module and container rules, testing,
  cluster rules for agents. Wins over generic nf-core defaults.
- [`AGENTS.md`](../AGENTS.md): nf-core agent guidelines, vendored verbatim.
- [`ROADMAP.md`](../ROADMAP.md): status and open work without an issue. Bugs and scheduled work are
  GitHub issues.

## Testing

Five tiers, cheapest first. CI runs unit tests and `--tag stub,validation`; neither needs a
container. `tests/nextflow.config` caps tasks at 2 CPUs and 6 GB to fit the GitHub runner. The docs site
build and link check also run in CI (see [Docs site](#docs-site)).

### Before committing

```bash
prek                                  # formatting, linting, custom guard hooks
nf-core pipelines lint                # nf-core conventions
pytest tests/unit                     # Python in bin/ and tools/
nf-test test --tag stub,validation    # what CI runs; exemplar tests are cluster-only
nextflow run . -profile test -stub --outdir results   # DAG and channel shapes, no containers
```

On an Apple Silicon laptop, `-stub` is the everyday loop; real runs work only for part of the
pipeline (see [On the Mac](#on-the-mac)). Update a module's `stub:` block in the same commit as its outputs; the `stub-drift` hook
checks this.

`nextflow_schema.json` may be edited directly or with `nf-core pipelines schema build`; the
`schema-lint` hook checks it against `nextflow.config`. Do not hand-edit nf-test snapshots
(regenerate them).

### Unit tests (seconds)

Python logic in `bin/` and `tools/`: marker sheets, core naming, table relinking, QC metrics
and reports, container cache filenames.

```bash
pytest tests/unit
```

The H&E registration test skips without VALIS; run the H&E tests in the VALIS image (digest in
`containers.tsv`), offline and read-only as Apptainer runs it:

```bash
docker run --rm --platform linux/amd64 --user 1000:1000 --network none --read-only --tmpfs /tmp \
    -e HOME=/tmp -v "$PWD:/w:ro" -w /w <valis image> python -m pytest -p no:cacheprovider tests/unit/test_he_*.py
```

### Validation tests (seconds)

The input-rejecting functions, as `nextflow_function` tests. Most assert both the rejection
and the message wording; a check never watched to fail is not known to work.

```bash
nf-test test --tag validation
```

### Stub tests (seconds)

Channel topology only: wrong cycle grouping, lost core identity, a marker sheet reaching the
wrong sample, an unconsumed emit. Nothing about image quality.

```bash
nf-test test --tag stub
```

- `tests/stub_data/` holds tiny placeholders; stub runs only need inputs to exist.
- No container is needed: the patched modules skip their version `eval()` under `-stub`
  (`workflow.stubRun`), so no tool has to be on `PATH`. `BFTOOLS_SHOWINF` is unguarded: its
  `sed` pipe hides the missing tool and records a blank version.
- `tests/default.nf.test` covers pre-stitched input (`-profile test`): `BASICPY`, `ASHLAR` and
  `SET_CHANNEL_NAMES` must not run, segmentation tiles into two patches, all three QC steps
  run. `nf-core pipelines lint` requires this file name.
- `tests/preprocessing_only.nf.test` runs the preprocessing half from a cycle samplesheet written
  at test time, and checks nothing after it runs.
- `tests/projection.nf.test` adds the channel projection before patching.
- `tests/instanseg.nf.test` runs InstanSeg and its parameter checks.
- `tests/two_methods.nf.test` and `tests/nuclei_and_cells.nf.test` run both methods, both
  targets, linking and the comparison, also on a TMA.
- `tests/tma.nf.test` runs a dearrayed slide end to end: cores merge into one store, and
  `MERGE_REPORT` runs with `use_qc` and not without.
- `tests/he.nf.test` runs the H&E track on a whole slide and a TMA, checks that no H&E process
  runs without `use_he`, and that a registration that does not finish falls back to the placement.

### Fake SLURM (seconds, by hand)

After changing executor or `errorStrategy` config:

```bash
tests/fake_slurm/run.sh SEGMENT_PATCHES
```

A `-stub` run through `tests/fake_slurm/bin`, which stands in for `sbatch`, `squeue` and `scancel`.
The first job whose name matches the regex starts, but its `sbatch` reports
`Socket timed out`, as on the cluster. The test passes if the run succeeds and that task ran
again under a new hash. Further arguments go to `nextflow run`; for `HE_REGISTER`, pass the
params of `tests/he.nf.test` (bare boolean flags, a samplesheet with absolute paths).

### Pre-release tests (cluster, by hand)

Real pixels through the whole chain. Not in CI: images are 8.8 GB (mIF) to 14.7 GB (with
Coreograph), against about 14 GB free on a GitHub runner.

|                | exemplar-001                        | exemplar-002                                                    |
| -------------- | ----------------------------------- | --------------------------------------------------------------- |
| covers         | mIF slide, whole-slide              | TMA, dearrayed                                                  |
| cycles         | 6, 7, 8: 12 channels                | 1, 2, 3: 12 acquired, 9 after subtraction                       |
| backsub        | no                                  | yes, real autofluorescence channels                             |
| also exercises | BaSiCPy, Ashlar, tiled segmentation | Coreograph, per-core subtraction, `remove`, merge, slide report |
| download       | 191 MB                              | 953 MB                                                          |

```bash
export HISTO_EXEMPLARS=/fast/AG_Coscia/$USER/HISTO/exemplars
bash tools/fetch_exemplars.sh

export TMPDIR=/fast/AG_Coscia/$USER/tmp && mkdir -p "$TMPDIR"
export NXF_TEMP="$TMPDIR" NXF_OPTS="-Djava.io.tmpdir=$TMPDIR" NXF_OFFLINE=true

nf-test test tests/exemplar001.nf.test --profile test_exemplar001,singularity,slurm
nf-test test tests/exemplar002.nf.test --profile test_exemplar002,singularity,slurm

uvx --from nf-core nf-core pipelines lint --release
```

If nf-test is blocked on the cluster, `nextflow run` with the same profiles and an `--outdir` is enough.

Gotchas:

- `--profile` replaces the test file's profile, so repeat it. Omitting it fails with
  `Missing required parameter(s): input`. `--profile=+...` appends instead.
- The temp variables are required: the login node's `/tmp` is small and shared, and overrunning
  it fails with `No space left on device`.

Data:

- `tools/fetch_exemplars.sh` pulls only the needed cycles from mcmicro's public S3 bucket and
  resumes interrupted downloads. Run it elsewhere and copy if the cluster has no internet.
- Marker sheets in `tests/exemplar_data/` are ours: mcmicro's lack `channel_role`, and
  exemplar-002's lacks `exposure` and `background`. Names, cycles and wavelengths match.
- Samplesheets are generated by the same script. nf-test gives each test a launch directory
  named by hash, so relative paths break and absolute ones are machine-specific.

Assertions are properties, not checksums: channel names, TMA core count, which processes ran
and how often, nuclear stain chosen by `channel_role`, subtraction blocks on every core,
background channels unchanged by subtraction, `versions.yml` complete. Cell counts must stay within ±2% of the
baselines in the test files.

### Figures for image-related PRs

A PR that changes what an image, mask, outline or overlay looks like carries captioned,
downsampled figures: where in the pipeline, the step's goal, and image plus
overlay. The criteria and publishing steps are in `.claude/skills/pr-figures/SKILL.md`; the helpers
are in `tools/pr_figures/`. Figures and the script are published as a PR artifact, not committed.

## Recalibrating resources

`conf/sizes.config` holds one row per process: a value per size tier (`tiny`, `small`, `medium`,
`huge`, `core`). After a large run, check the rows against its traces:

```bash
uv run python tools/resource_report.py \
    --trace run/outdir/pipeline_info/execution_trace_*.txt \
    --log run/.nextflow.log --out proposed.tsv
```

`--log` reads each sample's tier and input size from the `size tier` lines the pipeline logs. For
runs from 4.0.0 and earlier, give `--sample NAME=GB` per sample instead (raw input, decimal GB).

The TSV has one row per process and tier: `n` tasks, `max_peak_gb`, `p95_cpus`, `max_runtime_h`,
for `small` and `medium` also `peak_gb_per_input_gb` and `runtime_h_per_input_gb`, and the proposed
`proposed_cpus`, `proposed_memory_gb`, `proposed_time_h`. Only completed tasks count;
`PUBLISH_SPATIALDATA` and `SEGMENT_PATCHES_*` are left out. Tasks whose tag matches no sample are
dropped with a note on stderr.

The rules: memory is the peak x 1.25, scaled on `small` and `medium` to the tier's top (highest peak
per input GB x 50 or 200 GB); CPUs are the 95th percentile used x 1.25; time is twice the longest
runtime, scaled the same way, rounded up to 30 min, at least 1 h. `tiny` and `huge` get no proposal.

Edit `conf/sizes.config` by hand. A slide-tier value is not raised above the one it replaces
without a measurement at the tier's top half; keep thread counts tools are tuned for (Ashlar,
`HE_REGISTER`, `BIOFORMATS2RAW`); say in the row's comment which run each value came from.

## Containers

This pipeline never pulls an image at run time. Every image is fetched in advance, on a machine with
working internet, and placed in the shared Singularity cache before any job is submitted.

That is not a preference. The cluster's connectivity is intermittent, and a pull that fails three
hours into a run wastes the run and the queue slot. A launch-time network dependency — including
resolving images through Wave — is treated as a defect.

### What the pipeline needs

[`containers.tsv`](../containers.tsv) at the repository root lists every image, one row per image
rather than per module, because several modules share one. It records the Singularity URI, the Docker
URI, the conda specification the image was built from, and which modules use it.

It is generated, not written:

```bash
tools/container_manifest.py            # rewrite it
tools/container_manifest.py --check    # fail if stale; the container-manifest prek hook
```

Regenerate it after adding or removing a module, or bumping a container.

**Nine images are Docker-only.** `basicpy`, `coreograph` and `backsub` come from mcmicro and have no
BioContainers Singularity build. `ashlar` uses our own public `josenimo/ashlar` image, built from
the `Dockerfile` in [josenimo/ashlar](https://github.com/josenimo/ashlar) (tag `v1.22.2+histo`).
`josenimo/sopa:2.3.0-1` (Cellpose-SAM and InstanSeg, weights baked in, plus `cpsam_v2`), `josenimo/nimbus:0.0.5`
(Nimbus, `V1.pt` baked in), `josenimo/virtues` and `josenimo/grandqc` (built from `tools/containers/`)
and `ghcr.io/josenimo/valis` (built by [josenimo/valis](https://github.com/josenimo/valis)) are also ours. Their `singularity_uri` column is empty. They have to be converted from Docker rather than downloaded
directly, which is slower and subject to Docker Hub rate limiting. Budget for that.

### Building an image

Only when no suitable image exists. Start from a micromamba or conda-forge base, pin exact versions,
and build for the cluster's architecture rather than your laptop's:

```bash
docker buildx build --platform linux/amd64 -t ghcr.io/<user>/<tool>:<version> .
```

Building a SIF directly needs Linux with root or fakeroot, so it generally cannot be done on macOS.
Push to `ghcr.io` or `quay.io`, then fetch it back through the normal pre-staging route
([usage.md](usage.md#fetching-images)) so that
the cache holds exactly what the pipeline will ask for.

### On the Mac

The laptop is macOS on Apple Silicon. Docker Desktop runs the amd64 images under Rosetta, which
offers no AVX instructions. Checked on 2026-10-29:

- **Fail:** BaSiCPy (jaxlib refuses to start without AVX), and Coreograph.
- **Run:** Ashlar, backsub (which also has an arm64 build), sopa, Cellpose-SAM (40 to 55 min
  per 1600 px patch) and InstanSeg, under `-profile docker,emulate_amd64,laptop`.

So a real run on the Mac is possible only for the partial path: a stitched image, or tiles
with illumination profiles from a cluster run, then Cellpose or InstanSeg, without dearraying.
Expect small numerical differences (no AVX). The cluster is the reference.

## Docs site

The site in `site/` is built with MyST and deployed to GitHub Pages from `main`; CI builds it
and checks links on every PR.

```bash
uv run tools/site_reference.py && cd site && npm ci && BASE_URL=/histo npm run build && npm run check
npx myst start    # live preview, from site/
```

- Reference pages come from the schema, `meta.yml` and `containers.tsv`. Do not edit
  `site/_generated/`.
- Every factual paragraph has a `% source:` comment.
- Filenames are unique: MyST flattens URLs. Section landing pages are `<section>/<section>.md`.
- Paper figures only under CC BY, with the licence in the caption and a row in `site/FIGURES.md`.
- Each cited DOI needs an entry in `site/references.bib`; the build does not fetch from
  doi.org. Get it with `curl -LH 'Accept: application/x-bibtex' https://doi.org/<doi>`.
- Parameter rules (**Requires**, **Conflicts**, **Ignored unless**) go in the schema `help_text`;
  `tests/unit/test_schema_rules.py` checks coverage.
- At release, bump the `-r vX.Y.Z` strings in `site/` (`grep -rn -- '-r v' site`) and the
  `histo/vX.Y.Z` params-guide URL in `site/` and `README.md` (`grep -rn 'histo/v[0-9]' site README.md`);
  `tests/unit/test_version_strings.py` covers both and fails on a copy that differs from `manifest.version`.

## Metro map

`docs/images/pipeline_paths.svg` draws the whole-slide and TMA paths; grey stations are
optional steps. Variations are listed in
[output.md](output.md#what-runs).

The map is authored in [`pipeline_paths.mmd`](pipeline_paths.mmd) and rendered with
[nf-metro](https://github.com/seqeralabs/nf-metro):

```bash
pip install nf-metro==2.1.0   # 1.1.0 aborts on the turns between rows
nf-metro validate docs/pipeline_paths.mmd
nf-metro render docs/pipeline_paths.mmd -o docs/images/pipeline_paths.svg --animate --responsive \
    --font-scale 1.7 --stroke-scale 1.8 --x-spacing 111 --y-spacing 90 \
    --diamond-style symmetric --compact-offsets --validate
```

**Re-render this after any rewiring, and look at the result.** A change to the graph that leaves
the map stale is a change nobody has seen. The tests assert that processes ran and that their
outputs exist, which is not the same as checking what feeds what: sequencing `PUBLISH_SPATIALDATA`
behind `MERGE_SPATIALDATA` passed every test both before and after, and the map is where the
difference is visible. Reading it is a human step and deliberately not automated.

The station order was taken from `nextflow run . -stub -with-dag` exports of all three paths
rather than read off the source, so the map reflects the graph Nextflow actually built.
`nf-metro convert` turns such an export straight into a map, which is worth doing when the
pipeline changes shape. Stations then group related processes, as listed at the end of the
`.mmd`, so the map stays readable.

Read a converted export rather than trusting it. Nextflow's DAG draws an edge per channel
consumer, so a channel that two processes read from produces edges to both even when one of them
discards part of the tuple.

nf-metro renders light only, so the figure keeps its own light surface on a dark page.

### What the map leaves out

One edge is deliberately absent. The pre-subtraction image also reaches `QC_METRICS` and
`QC_IMAGES`, which is how the report compares channels before and after subtraction. It exists whenever
`use_backsub` is set, on both the WSI and the TMA line: `COREOGRAPH` runs before `BACKSUB`, so a
dearrayed core is subtracted individually and its own unsubtracted twin is what QC compares it
against. The map leaves it out to stay readable.

For the same reason the other QC inputs are absent. `ASHLAR`'s QC directory and `BASICPY`'s
profiles go to `QC_REPORT` and, per TMA slide, to `MERGE_REPORT`. The sweep (`COREOGRAPH`),
`CORE_REGIONS`, `HE_QC` and `HE_PLACE` pictures go to `MERGE_REPORT` (H&E ones to `QC_REPORT`
on a whole slide). Each core's region goes to `QC_METRICS`, and `PROJECT_CHANNELS`' preview
to `QC_IMAGES`.

That ordering is the reason the TMA column of [What runs](output.md#what-runs) lists `COREOGRAPH`
before `BACKSUB`. The two orders
produce the same pixels, since subtraction has no whole-slide term, but subtracting first leaves
only a slide-sized before-image that cannot be paired with a core-sized store, and the
comparison then silently does not happen.

`CORE_REGIONS` runs per slide beside `BACKSUB` and feeds `SET_CORE_REGION` directly. The map
draws it before `BACKSUB` as a schematic and omits its edge to `SET_CORE_REGION`.

## Use of AI and LLMs

Humans remain responsible for the code regardless of the tools used.

- Keep commits small, single-concern and briefly described.
- Avoid unrelated changes, including refactors.
- Review and understand all generated code before committing. An earlier version of this
  pipeline had an AI-written TMA step that silently fabricated data on failure, and nobody read it.

See the nf-core [statement on AI](https://nf-co.re/blog/2026/statement-on-ai).
