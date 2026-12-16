# PR figures: captioned image panels for image-related PRs

## Intent

Jose reviews image changes by eye far better than by code. Any PR that changes what an image,
mask, outline or overlay looks like carries captioned figures. Each figure answers three
questions: where in the pipeline this is, what the step is for, and how the image and overlay
show that.

## Goals

- Each figure has four parts: a **where** strip (pipeline stations, this one highlighted), a
  **goal** line, image panels with overlays, and a **caption**. The caption says what to look at
  and what "wrong" would look like.
- Panels show **dev vs this PR** on the same data and region when the PR changes behaviour, and
  only the PR's output for new features.
- Downsampled. Enough to see what is going on, never full resolution.
- Shown inline in the PR description, where the review happens.

## Non-goals

- Not a pipeline output or QC report, and not generated in CI.
- No interactive viewer, no full-resolution crops.

## Anti-goals

- Figures that look fine but do not show the change. The caption must name the difference.

## Constraints

- No new dependencies: the script runs inside the existing sopa image, which already has
  spatialdata, matplotlib and tifffile.
- PNGs carry no metadata beyond the image itself (Jose: public WSI/TMA data as PNG is fine).
- Runs on the VM. Cluster outputs on `/fast` are read-only inputs.

## Approaches

- **A. Agent harness: a skill with the criteria, shared helpers, free layout; the per-PR figure
  script is kept next to the PNGs on a `pr-figures` branch (chosen).** Changes differ too much
  for one layout (registration wants a blend, segmentation wants outlines, QC may want a
  histogram); the helpers keep the look consistent and the saved script keeps each figure
  reproducible.
- B. One fixed figure script with CLI flags. Rejected: too rigid for the range of changes.
- C. A private page per PR, or screenshots of the QC report. Rejected: off GitHub, or covers
  segmentation only.

## Design

- **Skill** `.claude/skills/pr-figures/SKILL.md`, versioned with the repo so every agent on histo
  picks it up. It holds:
  - **When:** any PR that changes what an image, mask, outline or overlay looks like.
  - **Criteria per figure:** where in the pipeline (step strip), the goal of the step, image plus
    overlay showing it, downsampled, and a caption that names the difference and what "wrong"
    would look like. Dev vs PR on the same data and region when behaviour changes.
  - **How many:** as few as tell the story.
  - **How to publish:** commit the PNGs and the figure script to the `pr-figures` branch, embed
    the PNGs in the PR description by `raw` URL, and give the command under each figure.
  - **Data:** exemplars on the VM; WSI/TMA outputs read from `/fast` (read-only). Jose submits
    cluster runs.
- **Helpers** `tools/pr_figures/` (Python module), run inside the sopa image with
  `apptainer exec`, so there are no new dependencies:
  - load a downsampled image or region from a Zarr store or OME-TIFF (pick the pyramid level,
    never read full resolution);
  - draw shapes (outlines) and labels (masks) over it, in the image's coordinate frame;
  - draw the step strip from the station order in `docs/pipeline_paths.mmd`, with the current
    step highlighted;
  - lay out title, goal and caption around any matplotlib panels;
  - save a PNG (about 1600 px wide, under about 500 KB) with no metadata.
- **Hosting:** a GitHub PR artifact (`gh pr-artifact publish`): `report.md` with the captions, run commands
  and `make_figures.py`, and the PNGs attached.
- **Rule:** one line in `docs/CONTRIBUTING.md` (PR section) and in the subagent rules, pointing
  at the skill.
- **First use: PR #167 (projection tissue ROI).**
  - dev vs PR on exemplar-001, showing the DNA image with the tissue outline.
  - Then, per Jose's #167 comment, sopa tissue segmentation on exemplar-001, exemplar-002 (after
    AVX2), one TMA and one WSI. Cluster runs are submitted by Jose.

## Left to the builder

- Helper function names and signatures, and panel styling defaults.
- How the helpers are tested: pytest on a tiny fixture store, or a smoke test inside the sopa
  image.
- Contrast stretch for display (percentile clip is the expected default).
