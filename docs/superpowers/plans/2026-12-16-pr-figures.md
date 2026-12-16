# PR figures Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An agent skill plus a small helper package so every image-related or wiring PR carries captioned, downsampled figures showing where in the pipeline, the step's goal, and image plus overlay.

**Architecture:** `tools/pr_figures/` is a Python package of helpers (load a downsampled view, draw overlays, draw the pipeline-step strip, frame and save a figure). It reuses the existing `bin/` functions instead of copying them. `.claude/skills/pr-figures/SKILL.md` holds Jose's criteria and the publish steps. Each PR's own `make_figures.py` and PNGs are published as a GitHub PR artifact (`gh pr-artifact`).

**Tech Stack:** Python 3, numpy, zarr, spatialdata, shapely, Pillow, matplotlib, scikit-image, tifffile. All are in the uv dev group and in the `docker.io/josenimo/sopa:2.3.0-1` image. Tests use pytest via `uv run`.

**Spec:** `docs/superpowers/specs/2026-12-16-pr-figures-design.md`

## Global Constraints

- No new dependencies. Everything must run inside the sopa image (`apptainer exec <sopa image> python ...`) and in `uv run`.
- Never read full resolution when a coarser pyramid level suffices. Default view long side is 1600 px.
- PNG output is about 1600 px wide, under 2 MB, with no metadata (no `Software` text chunk).
- Do not duplicate `bin/` logic (#163 is removing duplicates). Import the existing functions:
  - `qc_images.store_levels`, `stretch`, `display_bounds`, `composite`, `draw_outlines`
  - `project_channels.coarse_level`
  - `virtues_stats.to_image_pixels`
- Style: one-line "why" comments; commit titles under 60 chars ending with the `Co-Authored-By` line; ruff clean.
- Run commits with `SKIP=shellcheck`. Never hand-edit `assets/params_template*.yml`.
- Data rules: `/fast` is read-only; Jose submits cluster runs; never push to dev/main; Draft PR into dev only.

## Review Focus

1. **ROI stored at a coarse scale** (sopa's `region_of_interest` has `Scale(16)` to global): the outline must land on the tissue in the view, not as a tiny shape in the top-left. Tested in Task 2.
2. **A crop box at the image edge, or partly outside it:** clip to the image and do not crash. Tested in Task 1.
3. **A process name given fully qualified** (`HISTO_PIPELINE:HISTO:SEGMENTATION:RESOLVE`) **or one grouped under another station** (`SET_CHANNEL_NAMES` → SpatialData): the strip resolves it. An unknown name raises an error listing the known stations. Tested in Task 3.
4. **Channels given by name not present in the image:** raise an error naming the image's channels. Tested in Task 1.
5. **Many overlay shapes (tens of thousands of cells) on a large view:** draw only the shapes intersecting the view, through the spatial index. Tested in Task 2 by drawing count.

---

### Task 1: Downsampled views from a store or an OME-TIFF

**Files:**

- Create: `tools/pr_figures/__init__.py`, `tools/pr_figures/views.py`
- Test: `tests/unit/figures/test_pr_figures_views.py`
- Check: if `tests/unit/qc/` has an `__init__.py`, mirror it here.

**Interfaces:**

- Produces:
  - `View`: a dataclass with these fields:
    - `rgb: np.ndarray`, shape (h, w, 3), dtype uint8
    - `scale: float`, full-resolution pixels per view pixel
    - `origin: tuple[int, int]`, the view's (x0, y0) in full-resolution pixels
    - `label: str`
  - `from_store(store: Path, element: str, channels: list[str | int], *, colors: list[tuple[float, float, float]] | None = None, box: tuple[int, int, int, int] | None = None, max_side: int = 1600, bounds: list[tuple[float, float]] | None = None) -> View`
  - `from_tiff(path: Path, channels: list[int], *, colors=None, box=None, max_side: int = 1600, bounds=None) -> View`
  - `bounds`: per-channel display range, shared between dev and PR views (added in Task 6).
  - `box` is `(x0, y0, x1, y1)` in full-resolution pixels.
  - `__init__.py` re-exports `View`, `from_store`, `from_tiff` and, as later tasks add them, the overlay, strip and layout functions.

- [x] **Step 1: Write the failing tests.**
  - Build a store with `Image2DModel.parse(..., scale_factors=[2, 2, 2])`, 2 channels (`DNA_1`, `CD45`), 512×768. Follow the `write_store` helpers in `tests/unit/qc/test_qc_images.py`.
  - `test_view_reads_a_coarse_level`: `from_store(store, "img", ["DNA_1"], max_side=200)`.
    - `view.rgb.shape[2] == 3`
    - `max(view.rgb.shape[:2]) <= 200`
    - `view.scale >= 768 / 200`
    - Patch `zarr.open_array` or record the levels read, and assert `s0` was not read.
  - `test_view_box_is_in_full_resolution`: `box=(100, 50, 300, 250)`, then `view.origin == (100, 50)`. The view also covers 200 full-res px: `round(view.rgb.shape[1] * view.scale) == 200` (±1 view px).
  - `test_box_clips_at_edge`: `box=(700, 400, 900, 600)`. No error, and the view covers x 700–768 and y 400–512.
  - `test_unknown_channel_names_the_channels`: `pytest.raises(ValueError, match="DNA_1.*CD45")` for `["DAPI"]`.
  - `test_two_channels_composite`: `["DNA_1", "CD45"]` with colors `[(0, 0, 1), (1, 0, 0)]` gives an RGB view in which both the blue and the red channel are nonzero.
  - `test_from_tiff_reads_a_level`: write a 2-level pyramidal OME-TIFF with `tifffile` (`subifds`). `from_tiff(path, [0], max_side=200)` returns a view of at most 200 px.
- [x] **Step 2: Run them and check they fail.** `uv run pytest tests/unit/figures/test_pr_figures_views.py -q -p no:cacheprovider` fails with an ImportError.
- [x] **Step 3: Implement `views.py`.**
  - Import the `bin/` helpers with the `_sibling` pattern from `bin/qc_images.py` (add `REPO/bin` to `sys.path` once).
  - Level choice: the coarsest level whose crop long side is still `>= max_side`, else `s0`. Slice only the crop from that level, then resize down to `max_side` with Pillow.
  - Contrast: `display_bounds` per channel, then `stretch`. Several channels go through `composite`.
  - Channel names come from the image element's `c` coordinate. Read it through `spatialdata`, or from the zarr `omero` metadata.
  - `label` is `"<element> · <channels joined by '+'>"`.
- [x] **Step 4: Run the tests and check they pass.** Same command: all pass.
- [x] **Step 5: Commit:** `git add tools/pr_figures tests/unit/figures` with the title `PR figures: downsampled views from store or TIFF`.

### Task 2: Overlays (shapes outlines, label boundaries)

**Files:**

- Create: `tools/pr_figures/overlays.py`
- Test: `tests/unit/figures/test_pr_figures_overlays.py`

**Interfaces:**

- Consumes: `View` (Task 1).
- Produces:
  - `add_shapes(view: View, store: Path, shapes: str, image: str, *, color: tuple[int, int, int] = (255, 214, 0), width: int = 2, as_stored: bool = False) -> int`: draws in place on `view.rgb` and returns the number of geometries drawn. `as_stored` skips the transform, to show what transform-blind code sees (added in Task 6).
  - `add_labels(view: View, store: Path, labels: str, *, color: tuple[int, int, int] = (208, 59, 59)) -> int`: draws the label boundaries in place and returns the number of labels with a visible boundary.

- [x] **Step 1: Write the failing tests.**
  - `test_coarse_roi_lands_on_tissue`:
    - Build an image of 512×512 that is bright only in x, y 256–384.
    - Add a `region_of_interest` square (16, 16)–(24, 24) with `Scale([16, 16])` to global, as sopa writes it (see `write_store` in `tests/unit/test_virtues_stats.py`).
    - Make a view with `max_side=128`, then call `add_shapes(view, store, "region_of_interest", "img")`.
    - Assert it returns 1. The yellow pixels (`rgb == (255, 214, 0)`) lie within view px 62–98 on both axes, and none lie in the top-left 16×16.
  - `test_only_shapes_in_view_are_drawn`:
    - Add 1000 small squares spread over the image, with identity transform.
    - With `box=(0, 0, 128, 128)`, the return value equals the number of squares intersecting that box, computed in the test with shapely.
  - `test_labels_boundaries`: a labels element with two touching squares (ids 1, 2). `add_labels` returns 2, and its red pixels sit on the boundaries, not the interiors.
- [x] **Step 2: Run them and check they fail.** `uv run pytest tests/unit/figures/test_pr_figures_overlays.py -q -p no:cacheprovider` fails.
- [x] **Step 3: Implement `overlays.py`.**
  - **Shapes:**
    - Get geometries in image pixels with `virtues_stats.to_image_pixels`.
    - Query the `sindex` with the view's full-resolution box.
    - Map the hits to view px with `x' = (x - x0) / scale` and `y' = (y - y0) / scale` (`shapely.affinity`).
    - Draw with `qc_images.draw_outlines` on a PIL image of `view.rgb`, then copy back.
  - **Labels:**
    - Pick the label pyramid level whose downscale is closest to `view.scale`.
    - Crop it to the view box and resize with nearest neighbour to the view shape.
    - Get the boundaries with `skimage.segmentation.find_boundaries(mode="inner")`.
- [x] **Step 4: Run the tests and check they pass.**
- [x] **Step 5: Commit** with the title `PR figures: shapes and label overlays`.

### Task 3: Pipeline-step strip

**Files:**

- Create: `tools/pr_figures/strip.py`
- Test: `tests/unit/figures/test_pr_figures_strip.py`

**Interfaces:**

- Produces:
  - `MMD: Path`, which is `REPO/docs/pipeline_paths.mmd`.
  - `station_of(process: str, mmd: Path = MMD) -> tuple[str, str]` returns `(section_label, station_label)`. Examples:
    - `"PROJECT_CHANNELS"` gives `("Segmentation", "Channel projection")`.
    - `"HISTO_PIPELINE:HISTO:SEGMENTATION:RESOLVE"` gives `("Cell features", "Quantify per cell")`.
    - `"SET_CHANNEL_NAMES"` gives `("SpatialData", "SpatialData")`.
  - `sections(mmd: Path = MMD) -> list[str]`: the section labels in file order.
  - `draw_strip(ax, process: str, mmd: Path = MMD) -> None`.

- [x] **Step 1: Write the failing tests.**
  - The three `station_of` examples above.
  - `sections()[:3] == ["Preprocessing", "SpatialData", "Segmentation"]`.
  - `pytest.raises(ValueError, match="PROJECT_CHANNELS")` for `station_of("NOT_A_PROCESS")`. The message lists the known stations.
  - `test_draw_strip_highlights_current`: run `draw_strip` on a fresh Agg axes for `"PROJECT_CHANNELS"`. Exactly one patch has the highlight facecolor, and its text is `"Segmentation"`. The station label `"Channel projection"` appears among the axes texts.
- [x] **Step 2: Run them and check they fail.**
- [x] **Step 3: Implement `strip.py`.**
  - Parse `subgraph <id> [<Label>]`, nodes `<ID>([<Label>])`, and the group comments `%%   <STATION>  <A>, <B>, ...`. Group members map to their station.
  - Strip qualified names to their last `:` segment before lookup.
  - `draw_strip`: one rounded box per section in file order, the current one filled (highlight `#0072B2`, others light grey), with the station label under the highlighted box. Axis off.
- [x] **Step 4: Run the tests and check they pass.**
- [x] **Step 5: Commit** with the title `PR figures: pipeline-step strip from metro map`.

### Task 4: Figure frame and save

**Files:**

- Create: `tools/pr_figures/layout.py`
- Test: `tests/unit/figures/test_pr_figures_layout.py`

**Interfaces:**

- Consumes: `View` (Task 1), `draw_strip` and `station_of` (Task 3).
- Produces:
  - `figure(process: str, goal: str, caption: str, *, nrows: int = 1, ncols: int = 2, panel_inches: float = 4.0) -> tuple[matplotlib.figure.Figure, np.ndarray]`. The array holds the panel Axes, shape (nrows, ncols). The figure has:
    - the strip on top;
    - the title `"<station> · <section>"`;
    - the line `"Goal: <goal>"`;
    - the caption wrapped at about 110 characters at the bottom.
  - `show(ax, view: View, title: str) -> None`: imshow with no ticks, the title, and a small `"1:<scale>"` note in the corner.
  - `save(fig, path: Path, *, width_px: int = 1600, max_bytes: int = 2_000_000) -> Path`: writes a PNG with no metadata and closes the figure.

- [x] **Step 1: Write the failing tests.**
  - `test_figure_has_where_goal_caption`: all figure texts joined contain `"Channel projection"`, `"Goal: keep only tissue"` and the caption string.
  - `test_save_png_without_metadata`: after `save`, with `PIL.Image.open(p)`:
    - `"Software" not in img.info`;
    - `abs(img.width - 1600) <= 2`;
    - `p.stat().st_size < 2_000_000` for two 1600 px random-noise-free views (gradients).
  - `test_show_notes_scale`: after `show(ax, view_with_scale_4, "dev")`, the axes texts include `"1:4"`.
- [x] **Step 2: Run them and check they fail.**
- [x] **Step 3: Implement `layout.py`.**
  - Use the Agg backend (`matplotlib.use("Agg")` at import).
  - Use `fig.savefig(path, dpi=width_px / fig.get_figwidth(), metadata={"Software": None})`.
  - If the file is over `max_bytes`, re-save as a 256-colour palette PNG; if still over, print a warning that names the size. Do not fail.
- [x] **Step 4: Run the tests and check they pass,** together with the whole new folder: `uv run pytest tests/unit/figures -q -p no:cacheprovider`.
- [x] **Step 5: Smoke-check inside the sopa image.** Import the package and render a figure from the test store:
      `apptainer exec $NXF_SINGULARITY_LIBRARYDIR/docker.io-josenimo-sopa-2.3.0-1.img python -c "import sys; sys.path.insert(0,'tools'); import pr_figures"`. Expected: no error.
- [x] **Step 6: Commit** with the title `PR figures: figure frame and metadata-free PNG`.

### Task 5: Skill, docs and rule

**Files:**

- Create: `.claude/skills/pr-figures/SKILL.md`
- Modify: `docs/CONTRIBUTING.md` (add a short `### Figures for image-related PRs` under `## Testing`, after "Pre-release tests"), `CHANGELOG.md` (Unreleased: "PR figures skill and helpers")
- Outside the repo (orchestrator does it, not the implementer): one line in `/home/jnimoca/Jose_BI/histo-agent/agent-rules.md`.

**Interfaces:**

- Consumes: the public functions of Tasks 1 to 4, through `import pr_figures`.

- [x] **Step 1: Write `SKILL.md`.**
  - Frontmatter: `name: pr-figures`. `description`: "Use when a histo PR changes what an image, mask, outline or overlay looks like, or changes the workflow wiring: make captioned, downsampled figures and publish them as a PR artifact".
  - Sections, in this order:
    1. **When**: copied from the spec (image-related, and workflow or wiring).
    2. **Criteria per figure**: copied from the spec Goals: where, goal, image plus overlay, downsampled, a caption that names the difference and what wrong looks like, dev vs PR on the same data and region.
    3. **How many**: as few as tell the story.
    4. **Data**:
       - exemplars on the VM, with the GPU runbook link once it exists;
       - WSI/TMA outputs read from `/fast`, read-only;
       - Jose submits cluster runs.
    5. **Helpers**: the API from Tasks 1 to 4, one line each.
    6. **A 20-line `make_figures.py` example.** It makes two `from_store` views (dev, PR), runs `add_shapes` on each, then `figure`, `show` and `save`.
    7. **Run**: `apptainer exec <sopa image> python make_figures.py` with `PYTHONPATH=<repo>/tools`.
    8. **Publish**: only if the agent's instructions allow it, otherwise hand Jose the command.
       - write `report.md` next to the PNGs: one heading per figure, the image, the caption, the run commands and `make_figures.py` in a code block;
       - `gh pr-artifact publish <PR URL> --name "Figures" --body-file report.md --attach NN-a.png ...`; republish after new commits;
       - check with `gh pr-artifact list/view` (`-R CosciaLab/histo` outside a checkout); leave the PR body alone.
- [x] **Step 2: Add the CONTRIBUTING section** (3 to 5 lines pointing at the skill and the helpers) **and the CHANGELOG line.**
- [x] **Step 3: Verify.** `SKIP=shellcheck prek run --all-files`, `uv run pytest tests/unit -q -p no:cacheprovider` and `nf-core pipelines lint` all pass, with no new lint warnings versus dev.
- [x] **Step 4: Commit** with the title `PR figures: skill, CONTRIBUTING, CHANGELOG`.

### Task 6: First use on PR #167, then open this PR

**Files:**

- PR #167's "Figures" artifact: `report.md`, `01-percentile-area.png`, `02-projection.png`.
- Run dirs and `make_figures.py` under `/home/jnimoca/Jose_BI/histo-agent/pr167-figures/` (not in the repo).

- [x] **Step 1: Run exemplar-001 on GPU twice,** at origin/dev and at `fix/projection-tissue-scale`.
  - Reuse `/home/jnimoca/Jose_BI/histo-agent/spike160/{env.sh,local.config,samplesheet_exemplar001.csv}`, with `use_gpu: true`, `use_instanseg: false`, `use_tissue_segmentation: true` and `use_projection: true`.
  - Use the GPU runbook settings if they are available by then.
  - Expected: both runs succeed, and both stores have `region_of_interest` and a `*_projected` image.
- [x] **Step 2: Write `make_figures.py`.**
  - It shows the DNA channel with `region_of_interest` (dev | PR), plus the projected image (dev | PR).
  - The captions say where the outline should sit, and that on dev it sits shrunk in the top-left.
  - Run it in the sopa image. Expected: PNGs under 2 MB. Look at them before publishing.
  - Outcome: the dev run fails at RESOLVE (no cells) because of the very bug #167 fixes, so the dev panels come from the store it left behind, with the outline drawn `as_stored`.
- [x] **Step 3: Publish** with the skill's publish steps as PR #167's "Figures" artifact.
- [x] **Step 4: Push `feat/pr-figures` and open the PR:**
      `gh pr create --draft --base dev --title "PR figures: agent skill and helpers"`. The body is short and ends with the Claude Code line. Do not merge.
