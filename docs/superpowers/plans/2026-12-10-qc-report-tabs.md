# QC report tabs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the per-store and slide QC reports as tabbed pages on a shared `bin/qc_html/`
library, drop clustering, and add BaSiC, dearray, background-subtraction, projection, overview
and H&E placement content.

**Architecture:** `bin/qc_html/` holds formatting, charts, page chrome, an image size budget and
one module per tab; each tab module exposes `core(ctx)` and `slide(ctx)` returning a `Tab` or
`None`. `qc_report.py` and `merge_report.py` become thin CLIs. New data is computed in
`qc_metrics.py` (numbers, JSON contract), `qc_images.py` (pictures) and `core_regions.py`
(neighbouring cores), and wired through the QC subworkflow and `workflows/histo.nf`.

**Tech Stack:** Python 3.12 (numpy, pandas, tifffile, zarr, geopandas, PIL, all in
`python_sopa`), inline SVG, Nextflow DSL2, nf-test, pytest via uv.

**Spec:** `docs/superpowers/specs/2026-12-10-qc-report-tabs-design.md`

## Global Constraints

- One branch `feat/qc-report-tabs`, one PR into `dev`. Never push; the user pushes.
- Each HTML stays self-contained: no network, no external files. Max 20 MB (`20_000_000` bytes); shrink images, never fail.
- No new containers; every QC process keeps `community.wave.seqera.io/library/python_sopa:54a97bc5a187152d`.
- No thresholds, verdicts or exit codes. Status rows are observations.
- Existing metrics JSON keys keep their meaning; add keys only. Exception, from the spec: `before.matched_by` becomes `"name"`.
- No new schema params; tuning goes in `ext.args`.
- Charts are inline SVG with the existing `data-tip` tooltip and a `details("Show as table", ...)` twin. No Plotly.
- Images embed as JPEG, quality 85.
- Every changed module's `stub:` mirrors its outputs in the same commit.
- Commit titles under ~60 characters; code comments one line of "why"; end each commit with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Test commands: `uv run --frozen --group dev pytest tests/unit -q`, `nf-test test --tag stub,validation`, `prek`, `nf-core pipelines lint`.

## Review Focus

- A minimal whole-slide run (no backsub, projection, H&E or dearray) renders with only Overview, Segmentation and Features tabs, and no empty tab. Test in Task 3.
- Stub inputs (`{"stub": true}` qc_images.json, empty image files) render without a KeyError. Test in Task 3.
- `coreograph_args` set: no sweep files; the Dearray tab shows regions only. Test in Task 7.
- `HE_REGISTER` did not finish: no `registration_qc/`, but placement and GrandQC still show in the slide H&E tab. Test in Task 9.
- An original sheet whose row count differs from the before image's channel count writes `before.error` and no `backsub_cells`, without crashing. Test in Task 5.

---

### Task 1: Remove clustering and cell snapshots

**Files:**

- Modify: `bin/qc_images.py` (delete `clustering_exclusions`, `cluster_tree`, `measured_sample`, `cluster_cells`, `representative_cells`, `render_cell_snapshots` and their CLI args `--cells-per-cluster --resolutions --resolution --arcsinh-cofactor --max-cells --stability-floor --skip-clustering`; docstring says crops only)
- Modify: `bin/qc_report.py` (delete `MIN_TREE_FLOW`, `cluster_heatmap`, `diverging_step`, `diverging_legend`, `cluster_tree_svg`, `sweep_table`, `clustering_section` and its call in `build`)
- Modify: `modules/local/qc_images/main.nf` (drop `scanpy`/`igraph` version lines in script and stub; output comment no longer mentions clusters)
- Modify: `conf/modules.config` (QC_IMAGES comment lists only `--window`, `--n-windows`)
- Test: `tests/unit/qc/test_qc_images.py` (delete `TestClusteringExclusions`, `TestMeasuredSample`), `tests/unit/qc/test_qc_report.py` (delete clustering cases, if any)

- [ ] **Step 1: Delete the code, args, version lines and tests listed above.** `grep -n "cluster\|snapshot\|leiden\|scanpy\|igraph" bin/qc_images.py bin/qc_report.py modules/local/qc_images/main.nf conf/modules.config` returns only unrelated hits.
- [ ] **Step 2: Run** `uv run --frozen --group dev pytest tests/unit/qc -q`. Expected: all pass.
- [ ] **Step 3: Run** `nf-test test tests/qc.nf.test`. Expected: PASS (snapshot unchanged; update with `--update-snapshot` only if the versions snapshot listed scanpy/igraph).
- [ ] **Step 4: Commit** `QC: drop clustering and cell snapshots`.

### Task 2: Move report code into `bin/qc_html/`, byte-identical output

**Files:**

- Create: `bin/qc_html/__init__.py` (docstring only), `fmt.py`, `charts.py`, `page.py`, `preprocessing.py`, `he.py`, `features.py`, `segmentation.py`, `background.py`, `overview.py`
- Modify: `bin/qc_report.py`, `bin/merge_report.py`, `bin/qc_metrics.py` (imports `load_he` from `qc_html.he`)
- Test: update imports in `tests/unit/qc/*.py`

**Interfaces (produces; moved verbatim, names unchanged):**

- `qc_html.fmt`: `esc, compact, thousands, nice_ticks, or_dash, method_of`
- `qc_html.charts`: `bar_path, column_path, sparkline, hbar_chart, column_chart, dumbbell_chart, two_key_legend, heat_class, patch_heatmap, heat_legend`
- `qc_html.page`: `LIGHT, DARK, STATUS, GLYPH, css, JS, status_row, tile, table, details, figure, inline_png`
- `qc_html.preprocessing`: `ASHLAR_QC_SCHEMA, load_registration, tile_map_svg, tiles_n, registration_section`
- `qc_html.he`: `load_he, he_stage, he_status, he_landmarks, landmarks_found, he_section, he_cores_section`
- `qc_html.features`: `channel_section, cycle_ratio_section, linking_section, nimbus_section, virtues_section, channel_sets, channel_comparison_section, cycle_section`
- `qc_html.segmentation`: `crops_section, cores_section`
- `qc_html.background`: `backsub_section`
- `qc_html.overview`: `core_label, read_cores, slide_totals, rollup, integrity_section`
- `qc_report.build` and `merge_report.build` keep their signatures and output.
- Each script and `qc_metrics.py` adds its own directory to `sys.path` before `from qc_html... import`, as `merge_report.py` does today.

- [ ] **Step 1: Capture golden pages before moving anything.** Write `$SCRATCH/golden.py` (scratchpad, not committed) that imports `minimal_metrics` (test_qc_report), `core`/`exemplar_cores` (test_merge_report), `he_dir` (test_he_section), `write_qc` (test_registration_report) and writes four pages to `$SCRATCH/before/`: core minimal, core with H&E + registration, slide exemplar, slide with registration. Run it with `uv run --frozen --group dev python`.
- [ ] **Step 2: Move the functions** to the modules above. No edits to bodies beyond imports.
- [ ] **Step 3: Write the same four pages to `$SCRATCH/after/`** and run `cmp -s` on each pair. Expected: all identical.
- [ ] **Step 4: Run** `uv run --frozen --group dev pytest tests/unit -q` and `ruff check bin tests`. Expected: pass.
- [ ] **Step 5: Commit** `QC: move report code into qc_html`.

### Task 3: Tabbed page, image budget, cross-links

**Files:**

- Create: `bin/qc_html/images.py`
- Modify: `bin/qc_html/page.py`, `bin/qc_html/overview.py` and every tab module, `bin/qc_report.py`, `bin/merge_report.py`
- Modify: `modules/local/qc_report/main.nf` (comment no longer says standard library only), `conf/modules.config` (QC_REPORT `ext.args`), `subworkflows/local/qc/main.nf` (new `take: comparison`), `workflows/histo.nf` (pass it)
- Test: `tests/unit/qc/test_page.py`, `tests/unit/qc/test_images_budget.py`, existing build tests

**Interfaces:**

- Produces in `qc_html.page`:

  ```python
  @dataclass
  class Tab:
      key: str            # "overview", "preprocessing", "dearray", "background", "segmentation", "he", "features"
      title: str          # "Overview", "Preprocessing", "Dearray", "Background", "Segmentation", "H&E", "Features"
      body: str           # HTML of the panel
      checks: list[str] = field(default_factory=list)   # status_row HTML, shown in Overview's integrity list

  def render_page(title: str, header: str, tabs: list[Tab], footer: str, budget: ImageBudget) -> str
  ```

  Tabs are hidden radio inputs plus labels, the first checked; CSS shows the checked panel. JS (added to `JS`): on load and `hashchange`, check `#tab-<hash>` if it exists; clicking a label sets the hash with `history.replaceState`. `render_page` calls `budget.resolve` last.

- Produces in `qc_html.images`:
  ```python
  class ImageBudget:
      def __init__(self, limit_bytes: int = 20_000_000, quality: int = 85): ...
      def add(self, src: Path | "np.ndarray" | "PIL.Image.Image", max_side: int | None = None) -> str  # returns a token "@@img{n}@@"
      def resolve(self, html: str) -> str   # replaces tokens with JPEG data URIs within the limit
      shrunk: float | None                 # final scale if shrinking happened, else None
  ```
  Fit loop: encode every image at `quality`; while `len(html) + sum(len(uri))` > limit, scale all images by 0.75 (longest side floor 128 px) and drop quality to 75, at most 8 rounds. If shrunk, `resolve` inserts `<p class="note">Images were shrunk to {pct}% to keep this report under 20 MB.</p>` at the `@@budget-note@@` marker that `render_page` places under the header.
- Produces contexts in `qc_html.page`:
  ```python
  @dataclass
  class CoreContext:
      metrics: dict; images: dict | None; asset_dir: Path | None
      registration: dict | None; he: dict | None
      basic: list[tuple[Path, Path]]        # (dfp, ffp) per cycle, cycle order; [] if none
      slide_report: str | None              # href to the slide report, cores only
      comparison: str | None                # href to {sample}_comparison.html
      budget: ImageBudget
  @dataclass
  class SlideContext:
      slide: str; cores: list[dict]; registration: dict | None
      basic: list[tuple[Path, Path]]; files: "SlideFiles | None"   # SlideFiles from Task 7
      budget: ImageBudget
  ```
- Each tab module: `def core(ctx: CoreContext) -> Tab | None` and `def slide(ctx: SlideContext) -> Tab | None`. `overview.core(ctx, checks: list[str]) -> Tab` and `overview.slide(ctx, checks: list[str]) -> Tab` take the other tabs' checks; build order is: other tabs, then overview, then `render_page([overview, *others])`.
- `qc_report.build(metrics, images=None, asset_dir=None, registration=None, he=None, basic=(), slide_report=None, comparison=None, max_bytes=20_000_000) -> str`; new CLI flags `--basic PATH...`, `--slide-report HREF`, `--comparison HREF`, `--max-bytes INT`.
- `merge_report.build(slide, cores, registration=None, basic=(), files=None, max_bytes=20_000_000) -> str`; new CLI flags `--basic PATH...`, `--slide-dir DIR`, `--max-bytes INT`. Task 7 adds the loader for `--slide-dir`.
- `--basic` takes paths in order `dfp1 ffp1 dfp2 ffp2 ...`. Create `bin/qc_html/slide_files.py` with `pair_profiles(paths: list[Path]) -> list[tuple[Path, Path]]` (consecutive pairs; `ValueError` on an odd count); both CLIs use it. Task 7 adds the rest of that module.
- Existing content placed per the spec's table: core Overview = hero, tiles, integrity, "Part of slide" link when `slide_report`; Preprocessing = `registration_section`; Segmentation = cell area, `linking_section`, cells per patch, `crops_section`, a comparison link when `comparison`; H&E = `he_section`, which draws GrandQC only when `slide_report is None`; Features = `channel_section`, `cycle_ratio_section`, `nimbus_section`, `virtues_section`. Slide Overview = hero, tiles, integrity roll-up, a table of cores linking `{core}_{method}_qc_report.html`; Segmentation = `cores_section`; Background = `backsub_section`; Preprocessing = `registration_section`; H&E = `he_cores_section`; Features = `channel_comparison_section`, `cycle_section`.
- `ext.args` in `conf/modules.config` for QC*REPORT: `[meta.slide ? "--slide-report ${meta.slide}*${meta.method}\_slide_report.html" : "", meta.comparison ? "--comparison ${meta.sample}\_comparison.html" : ""].findAll{ it }.join(' ')`. The QC subworkflow adds `comparison: comparison`to meta in its per-method fan-out;`histo.nf`passes`cell_methods == ['cellpose', 'instanseg'] as Set`, computed before `QC(...)`.

- [ ] **Step 1: Write failing tests** in `tests/unit/qc/test_page.py`:
  ```python
  def test_minimal_core_has_only_three_tabs():
      html = build(minimal_metrics())
      assert re.findall(r'id="tab-(\w+)"', html) == ["overview", "segmentation", "features"]
  def test_first_tab_checked_and_panels_match_tabs(): ...   # one 'checked', one panel per tab
  def test_stub_images_render():
      html = build(minimal_metrics(), images={"stub": True, "crops": []}, asset_dir=tmp_path)
      assert "<html" in html
  def test_core_links_back_to_slide():
      html = build(minimal_metrics(), slide_report="S_cellpose_slide_report.html")
      assert 'href="S_cellpose_slide_report.html"' in html
  def test_slide_links_each_core():
      html = build_slide("S", exemplar_cores())
      for c in exemplar_cores(): assert f'href="{core_label(c)}_' in html
  def test_tab_checks_reach_overview(): ...   # a tab's checks list appears inside the overview panel
  def test_comparison_link_only_when_given(): ...
  def test_pair_profiles_odd_count_raises(): ...
  ```
  And in `tests/unit/qc/test_images_budget.py`:
  ```python
  def test_tokens_resolve_to_jpeg_data_uris(): ...   # no "@@img" left, "data:image/jpeg;base64," present
  def test_budget_shrinks_under_limit():
      b = ImageBudget(limit_bytes=300_000)
      tokens = [b.add(np.random.default_rng(i).integers(0, 255, (1500, 1500, 3), dtype=np.uint8)) for i in range(4)]
      html = b.resolve("@@budget-note@@" + "".join(tokens))
      assert len(html.encode()) <= 300_000 and b.shrunk is not None and "shrunk" in html
  def test_no_note_when_under_limit(): ...
  ```
- [ ] **Step 2: Run** `uv run --frozen --group dev pytest tests/unit/qc -q`. Expected: the new tests fail.
- [ ] **Step 3: Implement** `ImageBudget`, `Tab`, contexts, `render_page`, the tab functions for existing content, the new `build` signatures and CLI flags, the module comment, `ext.args` and the `comparison` take. `figure()` takes the token returned by `budget.add` instead of `inline_png`.
- [ ] **Step 4: Run** pytest. Expected: all pass. Update existing build tests that matched old headings only where a heading moved; their assertions on content stay.
- [ ] **Step 5: Look at it.** Render the four Task 2 pages and screenshot each tab with headless Chrome (memory: launch backgrounded, `sleep 30`, `pkill -f "Google Chrome.*headless"`; append `#<key>` to the URL per tab). Check the tabs switch, there are no empty panels, and the theme toggle and lightbox still work.
- [ ] **Step 6: Run** `nf-test test tests/qc.nf.test tests/tma.nf.test`. Update the QC nf-test calls for the new `comparison` input (pass `false`). Expected: PASS.
- [ ] **Step 7: Commit** `QC: tabbed reports with image size budget`.

### Task 4: Neighbouring cores in each crop

**Files:**

- Modify: `bin/core_regions.py` (in `main`, per core)
- Test: `tests/unit/test_core_regions.py`

**Interfaces:**

- Produces `other_cores_in_cropbox(centroids: np.ndarray, origins: list[list[int]], crop_hws: list[list[int]]) -> list[list[int]]`: for core i (1-based), the 1-based numbers of other cores whose `(y, x)` centroid lies in `[origin, origin + crop_hw)`.
- Each `{core}_region.json` gains `"other_cores_in_crop": [int, ...]`; `{slide}_core_regions.json` gains `"with_other_cores": [core numbers whose list is non-empty]`.

- [ ] **Step 1: Write failing tests**:
  ```python
  def test_neighbour_centre_inside_crop_is_listed():
      c = np.array([[100, 100], [100, 160], [400, 400]], float)
      origins = [[50, 50], [50, 110], [350, 350]]; hws = [[100, 100]] * 3
      assert other_cores_in_cropbox(c, origins, hws) == [[2], [1], []]
  def test_edge_is_exclusive():   # centroid exactly at origin + crop_hw is outside
  ```
- [ ] **Step 2: Run** `uv run --frozen --group dev pytest tests/unit/test_core_regions.py -q`. Expected: FAIL (name not defined).
- [ ] **Step 3: Implement** and write both JSON keys. Stub in `modules/local/core_regions/main.nf`: if it writes JSON content, add `"other_cores_in_crop": []` and `"with_other_cores": []`.
- [ ] **Step 4: Run** the test file. Expected: PASS.
- [ ] **Step 5: Commit** `core_regions: list other cores inside each crop`.

### Task 5: Metrics: name pairing, core region, per-cell background subtraction

**Files:**

- Modify: `bin/qc_metrics.py` (`collect`, `main`)
- Modify: `modules/local/qc_metrics/main.nf` (input tuple gains `path(original_markers), path(region)` after `markers`; script flags `--original-markers`, `--region` when non-empty; stub unchanged in shape)
- Test: `tests/unit/qc/test_qc_metrics.py`, `tests/unit/qc/test_qc_metrics_store.py`

**Interfaces:**

- `collect(..., original_rows: list[dict] | None = None, region: dict | None = None, backsub_cells: int = 10_000, backsub_window: int = 1024, backsub_windows: int = 25)`.
- With `before_image` and `original_rows`: before channel i is `original_rows[i]["marker_name"]` (rows in `channel_number` order). `before.matched_by = "name"`; `before.removed` = original names absent from the store; `per_channel[name]["before"]` filled for names in both. If `len(original_rows) != n_before_channels`, write `before.error` naming both counts and skip `backsub_cells`. Without `original_rows`, keep today's position pairing (`matched_by: "position"`).
- `out["backsub_cells"]`, for channels whose original row has a non-empty `background`:
  ```
  {"n_cells": int, "n_windows": int, "window": 1024, "bins": 32,
   "per_channel": {name: {"median_before": float, "median_after": float,
                          "fraction_zero_after": float, "log1p_upper": float,
                          "hist2d": [[int]*32]*32}}}      # rows = after bin, cols = before bin
  ```
- `out["region"]` = the region JSON without `polygons`.
- New helpers: `sample_windows(centroids, shape_yx, window, n, seed=0) -> list[tuple[int, int]]` (random non-empty windows, `np.random.default_rng(seed)`), and `cell_means(image, polygons, x0, y0, h, w, channels) -> np.ndarray` (n_cells × n_channels).
- Algorithm (speed: reads only the sampled windows, not the whole image): pick up to `backsub_windows` random windows that contain cell centroids; take every cell whose centroid is in them, capped at `backsub_cells` (seed 0). Per window: read the window grown to cover those cells' polygon bounds from the before TIFF (`tifffile` series level 0 via `aszarr`) and from the store's `s0`; rasterise the polygons into one label image with `PIL.ImageDraw.polygon` (label = row + 1); per-channel means with `np.bincount(labels.ravel(), weights=plane.ravel())` divided by the label counts. Before and after use the same label image. Histogram over `log1p` of both means, 32 bins on `[0, log1p_upper]`, where `log1p_upper` is the larger p99.9 of the two.

- [ ] **Step 1: Write failing tests:**
  ```python
  def test_pairs_by_name_when_backsub_removed_a_channel(tmp_path):
      # before TIFF has 3 channels A, AF, B; store has A, B; original rows A, AF(remove), B with background "AF" on A and B
      m = collect(..., before_image=tif, original_rows=rows)
      assert m["before"]["matched_by"] == "name" and m["before"]["removed"] == ["AF"]
      assert "before" in m["channels"]["per_channel"]["B"]
  def test_count_mismatch_records_error_not_crash(tmp_path):
      m = collect(..., before_image=tif_with_3, original_rows=rows_with_4)
      assert "error" in m["before"] and "backsub_cells" not in m
  def test_cell_means_same_polygon_both_images():
      # square polygon over a 10x10 plane of 5s, rest 0 -> mean 5.0
  def test_backsub_cells_fraction_zero(tmp_path):
      # after image zero inside half the cells -> fraction_zero_after == 0.5; hist2d sums to n_cells
  def test_region_copied_without_polygons(tmp_path): ...
  def test_sample_windows_deterministic(): ...   # same seed, same windows; only non-empty windows
  ```
  Build the store fixtures with the helpers already in `test_qc_metrics_store.py`.
- [ ] **Step 2: Run** `uv run --frozen --group dev pytest tests/unit/qc/test_qc_metrics.py tests/unit/qc/test_qc_metrics_store.py -q`. Expected: the new tests fail.
- [ ] **Step 3: Implement** the helpers, `collect` changes and CLI flags `--original-markers`, `--region`, `--backsub-cells`, `--backsub-window`, `--backsub-windows`; one stdout line `backsub    : {n} cells in {w} windows`.
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `qc_metrics: pair by name, per-cell backsub, region`.

### Task 6: Images: overview, background subtraction, projection

**Files:**

- Modify: `bin/qc_images.py`
- Modify: `modules/local/qc_images/main.nf` (input `tuple val(meta), path(sdata_path), path(markers), path(unsubtracted), path(original_markers), path(projection, stageAs: "projection/*")`; flags only when non-empty; stub JSON unchanged)
- Test: `tests/unit/qc/test_qc_images.py`

**Interfaces (new `qc_images.json` keys; files are JPEG, quality 85, in the out dir):**

- `overview`: `{"file": "overview.jpg", "scale": int, "region_area_px": float | None, "region_shapes": "region_of_interest" | None}`. The nuclear channel at the coarsest store level with longest side ≥ 1024, with `region_of_interest` (if present) outlined in yellow `TARGET_MASK_RGB`, width 2.
- `backsub`: `{"channels": [{"name", "before": "bs_{i}_before.jpg", "after": "bs_{i}_after.jpg", "display_min", "display_max", "zooms": [{"before", "after", "x0", "y0", "size": 400}]}]}` for channels with a non-empty `background` in the original sheet and present in both images. Thumbnails: longest side 512 from the coarsest level ≥ 512 of each image. Zooms: the central 400 × 400 px of the first and the middle crop window, at full resolution. Display bounds: p1 and p99.5 of the _before_ zoom pixels, shared by before and after.
- `projection`: `{"preview": "projection_preview.jpg", "summary": <the projection JSON>, "crops": [{"file": "proj_{band}_{gx}_{gy}.jpg", "x0", "y0", "width", "height"}]}`. Crops rebuild the projection only inside the segmentation crop windows: for each `OUTPUT_CHANNELS` channel, `rescale` each marker with its `lo`/`hi`, `gaussian_filter` if `sigma > 0`, `combine` by `method`; then `preview_rgb(nuclear, cell)` with the cell outlines in `CROP_MASK_RGBA`. Import these from `project_channels`.
- New functions: `render_overview(sdata_path, element, channel_index, out_dir) -> dict`, `render_backsub(before_tif, sdata_path, element, pairs: list[tuple[str, int, int]], windows: list[dict], out_dir) -> dict`, `render_projection(sdata_path, element, summary: dict, channel_names: list[str], windows: list[dict], boundaries, out_dir) -> dict`.
- Crops are written as JPEG from now on; the crop dict keys stay.

- [ ] **Step 1: Write failing tests** on small synthetic arrays:
  ```python
  def test_projection_crop_matches_full_projection():
      # 2 markers per output channel; rebuilt crop == project_channels' full result sliced to the window (atol 1/255)
  def test_backsub_pairs_only_subtracted_channels(): ...   # a channel without background is not listed
  def test_backsub_shared_display_bounds(): ...            # before and after use the same min/max
  def test_overview_without_region(): ...                  # region_area_px is None, file written
  ```
- [ ] **Step 2: Run** `uv run --frozen --group dev pytest tests/unit/qc/test_qc_images.py -q`. Expected: the new tests fail.
- [ ] **Step 3: Implement** the functions and CLI flags `--before-image`, `--original-markers`, `--projection-json`, `--projection-png`.
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `qc_images: overview, backsub and projection images`.

### Task 7: Preprocessing and Dearray tabs

**Files:**

- Modify: `bin/qc_html/preprocessing.py`
- Create: `bin/qc_html/dearray.py`
- Modify: `bin/qc_html/slide_files.py` (add `SlideFiles`, `load_slide_files`)
- Modify: `bin/merge_report.py` (`--slide-dir` loads `SlideFiles`)
- Test: `tests/unit/qc/test_dearray_tab.py`, `tests/unit/qc/test_preprocessing_tab.py`

**Interfaces:**

- `qc_html.slide_files`:
  ```python
  @dataclass
  class SlideFiles:
      sweep: list[dict] | None          # rows of *_sweep.tsv
      sweep_png: Path | None            # *_sweep_overlays.png
      selection: dict | None            # *_selection.json
      regions_png: Path | None          # *_core_regions.png
      regions: dict | None              # *_core_regions.json
      placement_jpg: Path | None        # placement.jpg
      grandqc_overlay: Path | None      # he_qc/overlay.jpg
      grandqc: dict | None              # he_qc/he_qc.json
  def load_slide_files(d: Path | None) -> SlideFiles | None   # None for None; globs by the patterns above; missing files are None
  ```
- BaSiC block in `preprocessing.core` (only when `ctx.basic` is non-empty) and `preprocessing.slide`: per cycle, one composite image of the dfp row above the ffp row, one 128 px panel per channel, each auto-contrasted (`tifffile.imread`; a 2-D profile is one channel). A table per cycle: channel, ffp min, ffp max, dfp max. Note: "The flatfield shows the vignetting BaSiC corrected; a strong gradient or a non-smooth pattern means the profile was fitted to tissue, not illumination."
- `dearray.slide(ctx)`: returns `None` unless `ctx.files` has `regions` or `sweep`. Contents: the sweep table (all `COLUMNS` except `warning`; the selected row bold), a status row from `selection.warning` (warn) or "chosen k=…, buffer …" (ok), the sweep overlays figure, the core regions figure, and a per-core table (core with a link to `#dearray` in its report, crop h × w, clipped, other cores in the crop) built from each core's `metrics["region"]`. Checks: "No core clipped by its crop" and "No crop holds another core's centre" (warn). Note: "`tma_map` in `preprocessing/dearray/` is Coreograph's per-core refinement, not the sweep's detection; outlines differ."
- `dearray.core(ctx)`: `None` unless `ctx.metrics.get("region")`. Contents: that core's row, and the `overview` image from `ctx.images` when present.
- `segmentation.core` shows the overview only when `ctx.metrics.get("region")` is absent (on a core it lives in Dearray).

- [ ] **Step 1: Write failing tests:**
  ```python
  def test_sweep_selected_row_marked(tmp_path): ...       # write a TSV with 2 rows, one selected="true"
  def test_pinned_coreograph_regions_only(tmp_path):
      files = load_slide_files(dir_with_only_core_regions)
      tab = dearray.slide(ctx(files=files))
      assert "sweep" not in tab.body.lower() and "core regions" in tab.body.lower()
  def test_other_cores_check_warns(): ...                 # a core with other_cores_in_crop [3] -> warning row naming it
  def test_basic_block_renders_per_cycle(tmp_path): ...   # two cycles of (2, 64, 64) float32 profiles -> two tables
  ```
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --frozen --group dev pytest tests/unit/qc -q`. Expected: PASS.
- [ ] **Step 5: Commit** `QC: Preprocessing and Dearray tabs`.

### Task 8: Background tab

**Files:**

- Modify: `bin/qc_html/background.py`, `bin/qc_html/charts.py`
- Test: `tests/unit/qc/test_background_tab.py`

**Interfaces:**

- `charts.density_heatmap(hist2d: list[list[int]], upper: float, x_label: str, y_label: str) -> str`: a 32 × 32 SVG grid on the sequential `--heat-*` ramp, log-scaled counts, the y = x diagonal drawn, a `data-tip` per non-empty cell giving the before range, the after range and the count (bin edges as `expm1`).
- `charts.matrix_heatmap(rows: list[str], cols: list[str], values: list[list[float | None]], fmt, row_hrefs: list[str] | None = None) -> str`: a cell per value with a `data-tip`; `None` is drawn as an empty outline.
- `background.core(ctx)`: `None` unless `metrics.get("before")` or `images.get("backsub")`. Contents: per channel, a block with the before/after thumbnails, the two zoom pairs, the density heatmap and a line "median {before} → {after}; {pct} of cells pushed to zero"; `before.error` as a critical status row; removed channels listed. Checks: "Background subtraction compared by channel name" (critical when `before.error`).
- `background.slide(ctx)`: `matrix_heatmap` of cores × channels with `fraction_zero_after`, rows linking `{core}_{method}_qc_report.html#background`; the existing `backsub_section` inside `details("Zero pixels per channel and core", ...)`.

- [ ] **Step 1: Write failing tests:**
  ```python
  def test_density_heatmap_marks_stay_in_plot(): ...   # every rect x+width <= viewBox width (as TestNoMarkEscapesItsPlot)
  def test_core_tab_absent_without_backsub(): assert background.core(ctx(minimal_metrics())) is None
  def test_core_tab_shows_error_and_removed(): ...
  def test_slide_heatmap_links_cores(): ...
  ```
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --frozen --group dev pytest tests/unit/qc -q`. Expected: PASS.
- [ ] **Step 5: Commit** `QC: Background tab with per-cell comparison`.

### Task 9: Segmentation and H&E additions

**Files:**

- Modify: `bin/qc_html/segmentation.py`, `bin/qc_html/he.py`
- Test: `tests/unit/qc/test_he_section.py`, `tests/unit/qc/test_segmentation_tab.py`

**Interfaces:**

- `segmentation.core`: adds the overview figure (WSI only) with "Region segmented: {area} px² ({pct} of the image)" when `region_area_px` is set; and, when `images.get("projection")`, a "Projection for Cellpose" block: the preview figure, the projection crops gallery, and a table per output channel (marker, lo, hi, `win_share`) with a warning status row for each `summary["dominant"]` entry (text from `project_channels.py`'s warning).
- `he.slide(ctx)`: the placement figure (`files.placement_jpg`) with the gap from any core's `metrics["he"]["placement"]`, the GrandQC table and overlay from `files`, then `he_cores_section`. `None` when no core has `he` and `files` has neither placement nor GrandQC.
- `he.core(ctx)`: unchanged content; on a whole-slide image (no `slide_report`) it also shows `placement.jpg` from the `he/` dir when present (`load_he` gains `images["placement"]`).

- [ ] **Step 1: Write failing tests:**
  ```python
  def test_slide_he_without_registration_shows_placement(tmp_path): ...   # files with placement and grandqc, cores without registration_qc
  def test_projection_dominant_warns(tmp_path): ...
  def test_overview_area_note(tmp_path): ...
  ```
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run --frozen --group dev pytest tests/unit/qc -q`. Expected: PASS.
- [ ] **Step 5: Commit** `QC: projection, overview and H&E placement`.

### Task 10: Wire the new inputs

**Files:**

- Modify: `subworkflows/local/preprocess_images/main.nf`, `subworkflows/local/he_registration/main.nf`, `subworkflows/local/qc/main.nf`, `workflows/histo.nf`
- Modify: `modules/local/qc_report/main.nf`, `modules/local/merge_report/main.nf` (inputs, flags, stubs)
- Test: `tests/qc.nf.test`, `tests/tma.nf.test`, `tests/he.nf.test`, `tests/projection.nf.test`, `tests/preprocess_images.nf.test`

**Interfaces:**

- `PREPROCESS_IMAGES` new emits:
  - `sheets = ch_dearrayed_markers`: the sheet as written, keyed like `images`.
  - `illumination`: `[ [id], [dfp1, ffp1, dfp2, ffp2, ...] ]` in cycle order, from the cycle-sorted `groupTuple` before `multiMap`, as `[dfps, ffps].transpose().flatten()`.
  - `dearray_qc`: `[ [id: slide], [core_regions.png, core_regions.json] + (sweep ? [sweep.tsv, sweep_overlays.png, selection.json] : []) ]`, keyed by `meta.subMap('id')`; empty without dearray.
- `HE_REGISTRATION`: `qc` gains `placement.jpg` after `placement.json`; new emit `slide_qc = [ [id: slide], [he_qc dir, placement.jpg] ]`, from `HE_QC.out.qc` joined with `HE_PLACE.out.placement`.
- `QC` takes, in order: `ch_sdata, ch_markers, ch_unsubtracted, ch_registration, ch_he, ch_sheets, ch_regions, ch_projection, ch_basic, methods, comparison`. `ch_sheets`, `ch_regions` and `ch_projection` are joined on `meta.id` with `remainder: true` before the method fan-out, like `ch_he` (missing → `[]`). `ch_basic` is joined on `meta.id` like `ch_registration` (only a whole-slide sample matches). `QC_METRICS` gets `[meta, sdata, unsubtracted, markers, sheet, region, he]`; `QC_IMAGES` gets `[meta, sdata, markers, unsubtracted, sheet, projection]`; `QC_REPORT` gets `[meta, metrics, images, registration, he, basic]`.
- `QC_REPORT` input: `tuple val(meta), path(metrics), path(image_dir), path(registration_dir), path(he, stageAs: "he/*"), path(basic, stageAs: "basic/*")`; script adds `--basic ${basic}` when non-empty (keeps list order).
- `MERGE_REPORT` input: `tuple val(meta), path(core_metrics), path(registration_dir), path(basic, stageAs: "basic/*"), path(slide_files, stageAs: "slide/*")`; flags `--basic`, `--slide-dir slide` when non-empty.
- `histo.nf`: pass `PREPROCESS_IMAGES.out.sheets` and `.regions` with `addSampleKeys`, `PROJECT_CHANNELS.out.preview` (or empty), `PREPROCESS_IMAGES.out.illumination`, and `comparison`. For `MERGE_REPORT`, join `illumination` and the slide files (`dearray_qc` mixed with `HE_REGISTRATION.out.slide_qc`, then `groupTuple()` and flatten) on the slide id before the `flatMap` per method, `remainder: true`, missing → `[]`.
- All `use_preprocessing: false` paths pass empty channels.

- [ ] **Step 1: Write failing nf-test assertions:**
  - `qc.nf.test`: a case with all new inputs supplied, and one with all of them empty. Both succeed, and both give one report per method.
  - `tma.nf.test`: `MERGE_REPORT` gets the `slide/` and `basic/` staging. Check this via `workflow.trace` or the task's `.command.sh` containing `--slide-dir slide`.
  - `projection.nf.test`: `QC_IMAGES` runs with `--projection-json`.
- [ ] **Step 2: Run** `nf-test test --tag stub`. Expected: the new assertions fail.
- [ ] **Step 3: Implement the wiring and the stubs.** Put a one-line "why" comment on each new join.
- [ ] **Step 4: Run** `nf-test test --tag stub,validation`, then `nextflow run . -profile test -stub --outdir $SCRATCH/stub_out`. Expected: all pass.
- [ ] **Step 5: Run** `prek` and `nf-core pipelines lint`. Expected: no new failures.
- [ ] **Step 6: Re-render the metro map** with the CONTRIBUTING commands, only if the drawn graph changed. Ask the user to look at it.
- [ ] **Step 7: Commit** `QC: wire dearray, BaSiC, projection, sheet inputs`.

### Task 11: Docs and final check

**Files:**

- Modify: `docs/output.md` (QC section: tabs; new metrics keys `backsub_cells`, `region`, `before.matched_by`, `before.removed`; new `qc_images.json` keys; `tma_map` note), `site/outputs/reports.md` (one subsection per tab, plain language; the clusters subsection removed), `site/outputs/qc.md`, `CHANGELOG.md` (Unreleased: Added, Changed, Removed), `ROADMAP.md` (run-settings panel; comparison merged into the report)
- Test: none new

- [ ] **Step 1: Write the docs.** Bench-scientist language on `site/`, and no stub or maintainer topics there.
- [ ] **Step 2: Run** the full suite: `uv run --frozen --group dev pytest tests/unit -q`, `nf-test test --tag stub,validation`, `prek`, `nf-core pipelines lint`. Expected: all pass.
- [ ] **Step 3: Look at the full reports.** Render a core page and a slide page built from fixtures with every tab filled. Screenshot each tab with headless Chrome. Fix any layout defect in the task that owns it.
- [ ] **Step 4: Commit** `Docs: tabbed QC report`.
- [ ] **Step 5: Write the cluster runs for the user to submit,** without running them: one TMA (test17 set 01) and one whole-slide sample, with `-resume`. Record in ROADMAP that the 20 MB cap still needs checking on a real 68-core slide.
