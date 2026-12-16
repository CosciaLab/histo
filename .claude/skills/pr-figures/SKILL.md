---
name: pr-figures
description: "Use when a histo PR changes what an image, mask, outline or overlay looks like: make captioned, downsampled figures and embed them in the PR"
---

# PR figures

Jose reviews image changes by eye. Show the change; do not describe it.

## When

Any PR that changes what an image, mask, outline or overlay looks like.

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
- `save(fig, path)`: PNG about 1600 px wide, no metadata; over 500 KB it re-saves as a 256-colour palette,
  and warns if still over.
- `draw_strip`, `sections`, `station_of`: the strip pieces, for custom layouts.

## Example `make_figures.py`

Store path follows `docs/output.md`: `<outdir>/{sample}.zarr`.

```python
from pathlib import Path

import pr_figures as pf

DEV = Path("/fast/AG_Coscia/<user>/HISTO/dev/exemplar-001.zarr")
PR = Path("/fast/AG_Coscia/<user>/HISTO/pr/exemplar-001.zarr")
BOX = (0, 0, 8000, 6000)  # same region in both panels

fig, axes = pf.figure(
    "PROJECT_CHANNELS",
    "Project only the tissue region, so cells are segmented on tissue",
    "Yellow is the tissue outline. PR: it follows the tissue edge. Wrong: it cuts through tissue or covers empty glass.",
)
for ax, store, title in zip(axes[0], (DEV, PR), ("dev", "this PR")):
    view = pf.from_store(store, "exemplar-001", ["DNA_6"], box=BOX)
    pf.add_shapes(view, store, "region_of_interest", "exemplar-001")
    pf.show(ax, view, title)
pf.save(fig, Path("01-tissue-outline.png"))
```

## Run

```bash
PYTHONPATH=<repo>/tools apptainer exec <sopa image> python make_figures.py
```

## Publish

PNGs and scripts live on the orphan `pr-figures` branch, under `<branch-name>/`.

1. `git fetch origin pr-figures && git worktree add ../histo-pr-figures pr-figures`.
   If `origin/pr-figures` does not exist yet, create it:
   `git worktree add --detach ../histo-pr-figures && cd ../histo-pr-figures && git switch --orphan pr-figures`,
   add a one-line README, commit, and `git push -u origin pr-figures`.
2. Copy `make_figures.py` and the PNGs into `../histo-pr-figures/<branch-name>/`.
3. Commit and push `pr-figures`. Push only `pr-figures` (and your PR branch); never dev or main.
4. `<sha>` is `git -C ../histo-pr-figures rev-parse HEAD`, after the push. Embed in the PR
   description, with the run command under each figure:
   `![caption](https://raw.githubusercontent.com/CosciaLab/histo/<sha>/<branch-name>/NN-<what>.png)`
5. `-f body=` replaces the whole body: first fetch it with
   `gh api repos/CosciaLab/histo/pulls/<n> --jq .body`, append the Figures section, then
   `gh api -X PATCH repos/CosciaLab/histo/pulls/<n> -f body=...`. `gh pr edit` fails on this repo.
