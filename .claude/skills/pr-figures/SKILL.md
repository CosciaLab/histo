---
name: pr-figures
description: "Use when a histo PR changes what an image, mask, outline or overlay looks like, or changes the workflow wiring: make captioned, downsampled figures and publish them as a PR artifact"
---

# PR figures

Jose reviews image changes by eye. Show the change; do not describe it.

## When

Whenever it is possible to show the change:

- **Image-related:** the PR changes what an image, mask, outline or overlay looks like.
- **Workflow or wiring:** the PR changes which steps run, their order, or what flows between
  them. Show the metro map (dev vs PR) rendered as in CONTRIBUTING, with the changed stations
  and edges marked, plus image figures for any step whose output changes.

## Criteria per figure

Look at every PNG yourself (Read the file) before publishing. Each figure has:

- **Where:** the pipeline strip, this step highlighted.
- **Goal:** one line on what the step is for.
- **Image plus overlay** that shows the change.
- **Downsampled:** enough to see, never full resolution.
- **Caption** that names the difference and what "wrong" would look like.
- **Dev vs PR** on the same data and region when behaviour changes; only the PR's output for new features.

## How many

As few as tell the story.

## Data

- Run exemplars on the VM GPU (`use_gpu: true`, precomputed dfp/ffp in the samplesheet while the VM
  lacks AVX2); see issue #160 for the runbook.
- WSI and TMA outputs are read from `/fast`, read-only. Jose submits cluster runs.
- The repo is public. PNGs are fine, but filenames, paths shown and captions must not contain
  patient or sample identifiers beyond the public exemplar names. Use neutral names such as
  "WSI 1" or "TMA core 3".

## Helpers

`tools/pr_figures/`, imported as `pr_figures`. Views read a coarse pyramid level only.

- `from_store(store, element, channels, *, colors, box, max_side=1600)`: View of a SpatialData image.
  Channels by name or index; `box` is (x0, y0, x1, y1) in full-resolution pixels, clipped to the image.
- `from_tiff(path, channels, *, colors, box, max_side=1600)`: the same for an OME-TIFF (channel indexes).
- `bounds=[(lo, hi), ...]` on `from_store`/`from_tiff`: one display range per channel, shared across
  panels, so dev and PR are drawn on the same contrast (default: each view's own p1 to p99.5).
- `add_shapes(view, store, shapes, image, *, color, width, as_stored=False)`: outline a shapes element in
  place. `as_stored=True` draws raw coordinates as image pixels, to show code that skips the transformation.
- `add_labels(view, store, labels, *, color)`: draw label boundaries in place.
- `figure(process, goal, caption, *, nrows=1, ncols=2)`: framed figure and axes. `process` is a
  Nextflow process name (qualified is fine); an unknown one lists the known stations.
- `show(ax, view, title)`: draw a View on an axis.
- `save(fig, path)`: PNG about 1600 px wide, no metadata; over 2 MB it re-saves as a 256-colour palette,
  and warns if still over.
- `draw_strip`, `sections`, `station_of`: the strip pieces, for custom layouts.

## Example `make_figures.py`

Store path follows `docs/output.md`: `<outdir>/{sample}.zarr`.

```python
from pathlib import Path

import pr_figures as pf

DEV = Path("/fast/<lab>/<user>/dev/exemplar-001.zarr")
PR = Path("/fast/<lab>/<user>/pr/exemplar-001.zarr")
BOUNDS = [(0, 65535)]  # shared by both panels, so the contrast matches

fig, axes = pf.figure(
    "PROJECT_CHANNELS",
    "Sample percentiles on tissue only",
    "Yellow is the sampled area. PR: it follows the tissue. dev: coordinates are read as full-resolution "
    "pixels and shrink into the corner. Wrong: a small shape on glass.",
)
for ax, store, as_stored, title in ((axes[0][0], DEV, True, "dev"), (axes[0][1], PR, False, "this PR")):
    view = pf.from_store(store, "exemplar-001", ["DNA_6"], bounds=BOUNDS)
    pf.add_shapes(view, store, "region_of_interest", "exemplar-001", as_stored=as_stored)
    pf.show(ax, view, title)
pf.save(fig, Path("01-tissue-outline.png"))
```

## Run

```bash
PYTHONPATH=<repo>/tools apptainer exec -B /fast <sopa image> python make_figures.py
```

## Publish

Figures go on the PR as a GitHub PR artifact (`gh pr-artifact`, preview), not in the repo.
Publish only if your instructions allow it; otherwise give Jose the publish command.

1. Next to the PNGs, write `report.md`. Put one heading per figure, then `![<short caption>](./NN-<what>.png)` and
   the full caption. Add any failing run's error line, the exact run commands, and `make_figures.py` as a code block.
2. From that directory:
   `gh pr-artifact publish <PR URL> --name "Figures" --body-file report.md --attach NN-a.png --attach NN-b.png`.
   Republishing under the same name adds a version. Each version is tied to the PR head commit, so republish
   after new commits; `--commit <oid>` pins it.
3. Check it with `gh pr-artifact list <n>` and `gh pr-artifact view <n> <number>` (add `-R CosciaLab/histo` outside a checkout). The image links should now be
   `user-attachments` URLs.
4. Leave the PR body alone, unless asked to add a pointer to the artifact.
