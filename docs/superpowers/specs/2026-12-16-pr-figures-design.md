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

- **A. Figure script in the repo; PNGs on a `pr-figures` branch, embedded in the PR body (chosen).**
- B. A private page per PR, linked from the PR. Rejected: one click away from the review, and
  the data is fine to show publicly.
- C. Screenshots of the pipeline's QC report. Rejected: it covers segmentation only.

## Design

- `tools/pr_figures.py`, run with `apptainer exec <sopa image> python tools/pr_figures.py`:
  - **Inputs:** one or two stores (Zarr) or OME-TIFFs, the image element and channel(s), and
    optional overlays (shapes or labels element).
  - **Text:** a stage name, the goal text and the caption.
  - **Region:** an optional crop box.
  - **Output:** one PNG of about 1600 px wide, under about 500 KB.
- **Where strip:** drawn with matplotlib from the station order in `docs/pipeline_paths.mmd`,
  highlighting the current station. No SVG rasteriser needed.
- **Hosting:** an orphan branch `pr-figures`, path `<branch-name>/<NN>-<stage>.png`, embedded in
  the PR description by its `raw` URL.
- **Rule:**
  - One line in `docs/CONTRIBUTING.md` (PR section): image-related PRs carry figures, made with
    `tools/pr_figures.py`.
  - The same rule in the subagent rules, so every image-related agent PR gets them.
- **First use: PR #167 (projection tissue ROI).**
  - dev vs PR on exemplar-001, showing the DNA image with the tissue outline.
  - Then, per Jose's #167 comment, sopa tissue segmentation on exemplar-001, exemplar-002 (after
    AVX2), one TMA and one WSI. Cluster runs are submitted by Jose.

## Left to the builder

- Exact CLI flags and the internal layout of the panels.
- How the script is tested: a smoke test on a tiny fixture inside the sopa image, or pytest.
- Contrast stretch for display (percentile clip is the expected default).
