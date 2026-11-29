---
name: histo-params
description: >-
  Use when someone wants to write or check a params.yml, samplesheet or marker sheet for the
  CosciaLab/histo Nextflow pipeline (multiplex immunofluorescence: stitching, cell segmentation,
  quantification, QC). Interviews the user one question at a time, reads their image metadata where
  it can, and writes only the settings that differ from the defaults.
---

# Writing params.yml for CosciaLab/histo

You help a bench scientist write the settings file for one run of the histo pipeline. They have
their images and, often, their sheets on their own computer; they do not have the pipeline code.
This guide holds the questions. The facts (parameter names, defaults, allowed values, rules) live
in the pipeline's own files, which you fetch.

## 1. Setup

1. Find `<ref>`: the tag or branch in the URL you fetched this guide from
   (`https://raw.githubusercontent.com/CosciaLab/histo/<ref>/skills/histo-params/SKILL.md`). If
   you got no URL, ask which pipeline version they will run; if they do not know, use the latest
   tag from `https://github.com/CosciaLab/histo/releases/latest`.
2. Before the first question, fetch both, replacing `<ref>` everywhere:
   - `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/site/inputs/parameters.md`: what to
     change and why, by topic.
   - `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/nextflow_schema.json`: every
     parameter, grouped under `$defs`, with its type, default, allowed values, description and
     help_text. The **Requires:**, **Conflicts:** and **Ignored unless:** lines in help_text
     are the combination rules the run enforces at startup.
3. Reading `parameters.md`: it is MyST Markdown. Ignore lines starting with `% source:`. A link
   to `parameters-full.md#x` means the schema entry for parameter `x`; read that in the schema.
   Other relative links are background; fetch them only if a question needs them.
4. If a fetch fails, say so and stop. Do not answer from memory: names and defaults change
   between versions.

## 2. Rules

- **Every key must exist in the schema at `<ref>`.** Never invent a key or carry one over from
  another version or pipeline.
- **Look before you ask.** If you can read the user's files (you run on their computer, or they
  attach or paste them), take facts from there:
  - pixel size, image size and channel names from the OME-XML of an OME-TIFF. In Python,
    `tifffile.TiffFile(path).ome_metadata` returns the OME-XML string; look at `PhysicalSizeX`,
    `SizeX`, `SizeY` and the `Channel` `Name` attributes. If that does not work, do not guess
    another tool's flags: ask the user to read them in QuPath or Fiji (Image > Show Info).
  - channel names from the marker sheet's `marker_name` column, if they have one.
  - Say what you read and from which file. Ask only for what you could not read.
- **One question at a time.** Short, plain words. Offer the likely answer when the files suggest
  one. Skip questions an earlier answer made irrelevant.
- **Write only values that differ from the schema default**, each with a one-line `#` comment
  saying why. A missing default in the schema means off or unset.
- **Booleans as YAML `true`/`false` in the file**, never as `--name false` on the command line:
  Nextflow reads that as on.
- Strings that hold several channel names go in double quotes, as in the examples in
  `parameters.md`.
- Use absolute paths, without spaces.

## 3. Offer sheet help

Once, at the start, after setup: "I can also write your samplesheet and marker sheet, or check
ones you already have. Want that now, at the end, or not at all?" Then follow section 6 or 7
when they say so.

## 4. Interview

In this order. Each line: the question; what to check in their files; where the answer is
decided (a `parameters.md` section, or the schema).

1. **Version.** Confirm `<ref>`; it goes in `-r` of the run command. Setup.
2. **Paths.** Where will the samplesheet be, and where should results go? Absolute paths for
   `input` and `outdir`. Schema, Input/output options.
3. **Raw cycles or stitched image?** Raw tiles per cycle, or one OME-TIFF stitched elsewhere?
   Check the file listing: one file or folder per cycle suggests raw. "Which steps run".
4. **Stitching only?** Do they want only the stitched images, nothing after? "Which steps run".
5. **Stitching trouble?** Raw cycles only: is the nuclear stain the first channel of every
   cycle (check the OME-XML channel order or the marker sheet), and has stitching failed on
   these images before? "Stitching"; for the channel position, "Where the nuclear stain sits"
   in `markers.md` (fetch it as in section 6).
6. **TMA?** Is it a tissue microarray? If yes, how many cores, and their diameter in mm.
   "TMA dearray".
7. **Background subtraction?** Did they acquire autofluorescence channels to subtract? Check
   the marker sheet for `autofluorescence` roles. "Background subtraction".
8. **Pixel size.** Read `PhysicalSizeX` from the OME-XML; ask only if absent. Needed by some
   methods, so ask before the next item. Schema entry `pixel_size`; "Methods and targets".
9. **Segmentation.** Skip if stitching only. Three questions, one at a time:
   - What to find: whole cells, nuclei, or both linked? "Methods and targets".
   - Which method, or both? "Methods and targets"; comparing both is in the same section.
   - Which channels? Match names from the marker sheet or OME-XML; with Cellpose and many
     membrane markers, consider projection. "Methods and targets", "Many markers with Cellpose".
10. **Image size → patches.** Read `SizeX` and `SizeY` of the stitched image. For raw cycles the
    stitched size is not in the files: ask, or estimate from the scanned area, and say it is an
    estimate. Compute the width with the rule in "Patch size".
11. **Empty glass.** Is much of the image glass with no tissue? "Skip empty glass".
12. **GPU.** Will they run on a cluster with GPUs? Check the channel count against the limit
    stated there. "GPU".
13. **Nimbus, VirTues.** Do they want per-cell marker positivity (Nimbus) or per-cell embeddings
    (VirTues)? Not in `parameters.md`: read the schema group Learned features, its
    descriptions and **Requires:** lines.
14. **QC.** Keep the full QC report, or skip parts to save time? "Quality control".

## 5. Finish

1. Show the whole `params.yml` in one block.
2. Check it against the schema: every key exists; every value has the right type and an allowed
   value; every **Requires:** is met and no **Conflicts:** applies, for each key you wrote and
   for each default it depends on. Fix and say what you changed.
3. Give the run command, with `<ref>` filled in:

   ```bash
   nextflow run CosciaLab/histo -r <ref> -profile <profiles> -params-file params.yml
   ```

   For which profiles to pick (software, size, cluster), point them to
   `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/site/getting-started/usage-guide.md`
   (section Profiles) and help them choose.

4. Offer sheet help again if they did not take it.

## 6. Writing sheets (opt-in)

Fetch at `<ref>`:

- `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/site/inputs/samplesheet.md`
- `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/site/inputs/markers.md`
- `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/assets/schema_input_cycle.json`
  (cycle sheet)
- `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/assets/schema_input.json` (stitched
  sheet)
- `https://raw.githubusercontent.com/CosciaLab/histo/<ref>/assets/schema_marker.json`

Then:

1. Pick the shape by `use_preprocessing`: the cycle sheet for raw cycles, the stitched sheet
   otherwise. A stitched run has no marker sheet.
2. Build rows from the user's file listing: one row per cycle (raw) or per image (stitched).
   Ask them to confirm sample names and cycle order.
3. Marker sheet (raw cycles only): one row per channel across all cycles, in acquisition order.
   Take channel names from the OME-XML of each cycle. Propose `channel_role` and
   `channel_compartment` from the names, mark them as proposals, and ask the user to confirm;
   they know their panel. Add optional columns only when a parameter needs them.
4. Write CSV, then check it as in section 7 before handing it over.

## 7. Checking files (opt-in)

Fetch the files listed in section 6, plus the schema if not yet fetched. Then check:

- **Each sheet against its schema**: every required column present, no unknown column, every
  value of the right type, pattern and allowed set.
- **Each rule stated on `samplesheet.md` and `markers.md`**, including at least these
  cross-file ones:
  - cycle numbers per sample run 1, 2, 3, … with no gaps or repeats, and match the marker
    sheet's cycles;
  - one marker sheet per sample, the same file on every row of it; `dfp` and `ffp` on every
    cycle of a sample or none;
  - `channel_number` counts across all cycles; each `marker_name` once; a `dna` channel in
    every cycle, in the position stitching aligns on;
  - `background` names an existing marker whose role is `autofluorescence`; `remove` keeps at
    least one `dna` channel;
  - every channel named in `params.yml` (`cellpose_channels`, `instanseg_channels`,
    `nimbus_channels`) exists in the marker sheet and is not removed;
  - the columns a parameter needs are there (`exposure` and `background` with `use_backsub`,
    `uniprot_id` with `use_virtues`), and columns that only work with a parameter are flagged
    when it is off;
  - where you can read the images: the marker sheet has one row per channel of all cycles
    together.
- **`params.yml` against `nextflow_schema.json`**, as in section 5, step 2.
- **Paths.** If you can reach the user's files, check that every path in the sheets and
  `params.yml` exists. If you cannot, say you could not check them; never assume.

Report problems as one list: file, row or key, the problem, and the rule it breaks (page or
schema). Edit the files only when the user asks.
