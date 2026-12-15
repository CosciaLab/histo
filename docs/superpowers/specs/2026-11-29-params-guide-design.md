# Params guide for AI assistants: design

## Why

Colleagues write `params.yml` on their own computer, next to their project files, without the
pipeline cloned. They should be able to ask their AI assistant for help and get a params file
that fits their dataset.

## Goals, non-goals

- Goal: an assistant that reads one URL can interview the user and write a valid `params.yml`.
- Goal: easy to keep current. The guide holds questions, not parameter facts.
- Goal, opt-in: write the samplesheet and marker sheet, or check existing ones and `params.yml`
  against the schemas.
- Non-goal: a Claude Code plugin, a docs-site page for the guide itself.
- Anti-goal: an invented or stale parameter name, or a default copied into the guide.

## Approaches

- **A. One `SKILL.md` in the repo, fetched by URL (chosen).** Works with any assistant that can
  fetch a URL; version-pinned by the tag in the URL; also installable as a Claude Code skill.
- B. Claude Code plugin with `/histo-params`. Claude Code only, extra packaging. Can wrap A later.
- C. Docs-site page. Wrong audience for `site/`.

## Design

- File: `skills/histo-params/SKILL.md`, frontmatter `name` and `description`, then Markdown.
- Sources of truth, fetched by the assistant at the **same ref it fetched the guide from**:
  `site/inputs/parameters.md` (what to change and why) and `nextflow_schema.json` (names,
  defaults, Requires/Conflicts). Links are written with a `<ref>` placeholder, so the guide needs
  no edit at release. Not `docs/usage.md`.
- Rules for the assistant: every key must exist in the schema at that ref; look in the user's
  files before asking (pixel size from OME-XML, channel names from the marker sheet, image size);
  one question at a time; write only values that differ from the default, each with a one-line
  `#` comment; booleans in the file, never on the command line.
- Interview, in pipeline order: version; raw cycles or stitched; stitching only; TMA; background
  subtraction; pixel size; segmentation target, method and channels; image size → patches;
  GPU on the cluster; Nimbus, VirTues; QC.
- Ends with the `params.yml` and the run command, linking the site's usage guide for profiles.
- Opt-in, offered once at the start and again at the end:
  - **Write the sheets.** Cycle sheet or stitched sheet (by `use_preprocessing`) and marker sheet,
    from the user's file listing and OME-XML channel names. Sources: `site/inputs/samplesheet.md`,
    `site/inputs/markers.md`, `assets/schema_input*.json`, `assets/schema_marker.json`.
  - **Check existing files.** Every column, value and required field against those schemas;
    `params.yml` keys and Requires/Conflicts against `nextflow_schema.json`; cross-file rules from
    the site pages (channels named in params exist in the marker sheet, cycles have no gaps,
    `background` names an existing marker). Report problems as a list; edit only when asked.
  - Paths in the sheets: the assistant checks they exist when it can reach them (it runs where
    the files live); otherwise it says it could not check rather than guessing.
- Pointers: an "Ask your AI assistant" box with the one-sentence prompt on
  `site/inputs/parameters.md` and in `README.md`. CONTRIBUTING's release step also bumps that URL.

## First step: audit our own pages

Before writing the guide, check `site/inputs/samplesheet.md` and `site/inputs/markers.md` against
`assets/schema_input*.json`, `assets/schema_marker.json` and the checks in
`subworkflows/local/utils_nfcore_histo_pipeline/main.nf`. Fix mismatches in a separate commit, since
the guide relies on these pages.

## Verification

A fresh subagent, given only the guide (local paths in place of URLs) and the exemplar-001 and a
TMA scenario, writes a `params.yml`; check every key against the schema and the combination rules.
A second run hands it a samplesheet and marker sheet with planted errors; it must find them all.

## Left to the builder

Exact wording and question phrasing; how much file inspection to suggest (e.g. `tifffile` when
available, otherwise ask).
