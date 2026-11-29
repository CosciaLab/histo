# Params guide Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One `SKILL.md` that any AI assistant reads by URL to interview a user and write, or
check, their `params.yml`, samplesheet and marker sheet.

**Architecture:** The guide holds questions and rules only; every fact (names, defaults,
Requires/Conflicts, sheet columns) is fetched from the repo at the same ref. A pytest guards the
guide against parameter renames. Pointers on the site and README carry the one-sentence prompt.

**Tech Stack:** Markdown (Agent Skills `SKILL.md` format), pytest, MyST site.

**Spec:** `docs/superpowers/specs/2026-11-29-params-guide-design.md`

## Global Constraints

- Branch `feat/params-guide`. Commit; never push. Small single-concern commits, titles < 60 chars,
  ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Sources the guide may point at: `site/inputs/parameters.md`, `nextflow_schema.json`, `site/inputs/samplesheet.md`,
  `site/inputs/markers.md`, `assets/schema_input.json`, `assets/schema_input_cycle.json`,
  `assets/schema_marker.json`, `site/getting-started/usage-guide.md`. **Never `docs/usage.md`**,
  nor `site/inputs/parameters-full.md` (its raw file is only an include of a generated page).
- URL form in the guide: `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/<path>`, with the
  literal `<ref>` placeholder. Never a version number inside the guide.
- No parameter default copied into the guide.
- Keep text short (CLAUDE.md §8). The guide under ~200 lines.
- Run `prek run --all-files` (or let the commit hook run) before each commit.

## Review Focus

- Guide installed locally as a Claude Code skill (no URL, so no ref): it must ask for the version
  and default to the latest release tag. Test: Task 3 scenario C.
- User has stitched images (`use_preprocessing: false`): the stitched sheet shape and
  `instanseg_channels` requirement must come up. Test: Task 3 scenario A.
- Booleans written as strings (`"false"`) or passed on the command line. Test: planted error in
  Task 3 scenario B.
- A parameter renamed in the schema after the guide is written. Test: Task 2 pytest.
- Assistant cannot reach the image files (no OME-XML to read): it asks instead of guessing pixel
  size. Test: Task 3 scenario A gives no image files.

---

### Task 1: Audit the samplesheet and marker sheet pages

**Files:**

- Modify (if needed): `site/inputs/samplesheet.md`, `site/inputs/markers.md`

**Interfaces:**

- Produces: pages that match `assets/schema_input.json`, `assets/schema_input_cycle.json`,
  `assets/schema_marker.json` and the sheet checks in
  `subworkflows/local/utils_nfcore_histo_pipeline/main.nf`. Task 2 links to both pages.

- [ ] **Step 1: List mismatches.** For each schema property: column name, required or optional,
      allowed values or pattern, and the meaning, against both pages. Then every check `main.nf`
      runs on the sheets (grep `samplesheetToList`, `error(`, `channel_role`, `cycle_number`,
      `background`, `remove`) against what the pages say. Write the list in the task report, each
      with file:line on both sides.
- [ ] **Step 2: Show the list to the user** before editing; the pages are user-facing.
- [ ] **Step 3: Fix the pages** to match the code (the code wins). Keep the `% source:` comments
      current.
- [ ] **Step 4: Build the site.**
      Run: `uv run tools/site_reference.py && cd site && BASE_URL=/histo npm run build && npm run check`
      Expected: build succeeds, no unresolved cross-references, link check passes.
- [ ] **Step 5: Commit** `Site: sheet pages match the schemas`. Skip if Step 1 found nothing, and
      say so.

### Task 2: The guide and its staleness test

**Files:**

- Create: `skills/histo-params/SKILL.md`
- Test: `tests/unit/test_params_guide.py`

**Interfaces:**

- Consumes: Task 1 pages.
- Produces: `skills/histo-params/SKILL.md`, frontmatter `name: histo-params`. Its public URL is
  `https://raw.githubusercontent.com/CosciaLab/histo/<tag>/skills/histo-params/SKILL.md`.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_params_guide.py`, reading the repo
      root as `Path(__file__).parents[2]`:
  - `test_frontmatter`: file starts with `---`; YAML has `name == "histo-params"` (matches the
    directory) and a non-empty `description` of at most 1024 characters.
  - `test_linked_paths_exist`: every path after `CosciaLab/histo/<ref>/` in a URL (up to
    whitespace, `)`, `>` or a backtick) exists in the repo; at least one match; the string
    `docs/usage.md` never appears.
  - `test_no_pinned_version`: no `v\d+\.\d+\.\d+` in the file.
  - `test_named_parameters_exist`: every backticked token matching `^[a-z][a-z0-9]*(_[a-z0-9]+)+$`
    is a property of `nextflow_schema.json` (all `$defs` groups) or of one of the three
    `assets/schema_*.json` sheets. Test the test: a deliberately misspelled `use_cellposee` fails.
- [ ] **Step 2: Run** `uv run pytest tests/unit/test_params_guide.py -v`. Expected: FAIL, file
      missing.
- [ ] **Step 3: Write `skills/histo-params/SKILL.md`.** Frontmatter `description`: when to use it
      (writing or checking params.yml, samplesheet or marker sheet for CosciaLab/histo). Body:
  1. **Setup.** Take `<ref>` from the URL you were given; if none, ask the version and default to
     the latest tag from `https://github.com/CosciaLab/histo/releases/latest`. Fetch
     `parameters.md` and `nextflow_schema.json` at that ref before the first question.
  2. **Rules** (from the spec's Design section): every key exists in the schema at that ref; look
     in the user's files first (pixel size and image size from OME-XML, e.g. with `tifffile`;
     channel names from the marker sheet), ask when you cannot read them; one question at a time;
     write only non-default values, each with a one-line `#` comment; booleans as YAML `true`/
     `false` in the file, never on the command line.
  3. **Offer** the opt-in sheet help (write or check) once at the start.
  4. **Interview**, in the spec's order, each item one line: the question, what to check in the
     user's files, and which section of `parameters.md` decides it.
  5. **Finish**: show `params.yml`, check it against Requires/Conflicts, give the run command with
     a link to `usage-guide.md` for profiles; offer sheet help again.
  6. **Writing sheets** and **Checking files**: as in the spec's opt-in bullets, including the
     cross-file rules from Task 1's pages and the path-existence rule.
- [ ] **Step 4: Run** `uv run pytest tests/unit/test_params_guide.py -v`. Expected: PASS.
- [ ] **Step 5: Lint.** `uvx --from nf-core nf-core pipelines lint`: no new warning about
      `skills/`.
- [ ] **Step 6: Commit** `Add histo-params guide for AI assistants`.

### Task 3: Dry-run the guide with fresh assistants

**Files:** none committed; scenario files in the session scratchpad.

**Interfaces:**

- Consumes: Task 2 guide. Local paths stand in for URLs: tell each subagent that
  `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/` means the repo root on disk.

- [ ] **Step 1: Scenario A, params.** A fresh subagent gets only the guide and a user persona
      answering from `site/tutorials/tma.md` (raw cycles, TMA). A second one uses
      `site/tutorials/prestitched.md`. No image files are available. Pass: every key exists in
      the schema, no Requires/Conflicts violation, the tutorial's non-default values are all
      present, and it asked for pixel size rather than inventing it.
- [ ] **Step 2: Scenario B, checking.** Write a cycle samplesheet, marker sheet and `params.yml`
      with these planted errors: a space in `sample`; cycles 1, 3 (gap); `channel_role: DNA`
      (wrong case); `background` naming a missing marker; `cellpose_channels` naming a marker not
      in the sheet; `use_projection: true` with `cellpose_channels`; `use_backsub: "false"` as a
      string; missing `marker_sheet` column. Pass: all eight reported, no false errors, no edits.
- [ ] **Step 3: Scenario C, no URL.** Give the guide as a local skill file with no ref. Pass: it
      asks which version and proposes the latest tag.
- [ ] **Step 4: Fix the guide** for each failure, re-run that scenario, then
      `uv run pytest tests/unit/test_params_guide.py`. Commit fixes as
      `histo-params: <what changed>`.

### Task 4: Pointers, release step, changelog

**Files:**

- Modify: `site/inputs/parameters.md` (a `{tip}` admonition near the top), `README.md` (a short
  "Ask your AI assistant" section), `docs/CONTRIBUTING.md:209`, `CHANGELOG.md`

- [ ] **Step 1: Add the prompt** in both places, verbatim:
      `Read https://raw.githubusercontent.com/CosciaLab/histo/v3.2.0/skills/histo-params/SKILL.md and use it to help me write params.yml for my data.`
      The version is bumped at release like the `-r v` strings; until then the link 404s, which the
      external link job (`continue-on-error`) tolerates. Tell the user.
- [ ] **Step 2: CONTRIBUTING release step:** extend line 209 to also bump this URL
      (`grep -rn 'histo/v[0-9]' site README.md`).
- [ ] **Step 3: CHANGELOG:** new `## Unreleased` / `### Added` entry, one line.
- [ ] **Step 4: Build the site** (command in Task 1 Step 4). Expected: passes.
- [ ] **Step 5: Commit** `Point to the params guide from site and README`.
