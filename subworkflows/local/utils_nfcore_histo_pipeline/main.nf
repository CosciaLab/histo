//
// Subworkflow with functionality specific to the CosciaLab/histo pipeline
//

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    IMPORT FUNCTIONS / MODULES / SUBWORKFLOWS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

include { UTILS_NFSCHEMA_PLUGIN     } from '../../nf-core/utils_nfschema_plugin'
include { paramsSummaryMap          } from 'plugin/nf-schema'
include { samplesheetToList         } from 'plugin/nf-schema'
include { completionEmail           } from '../../nf-core/utils_nfcore_pipeline'
include { completionSummary         } from '../../nf-core/utils_nfcore_pipeline'
include { UTILS_NFCORE_PIPELINE     } from '../../nf-core/utils_nfcore_pipeline'
include { UTILS_NEXTFLOW_PIPELINE   } from '../../nf-core/utils_nextflow_pipeline'
include { segmentationTargets       } from '../../../modules/local/utils'
include { defaultInstansegChannels  } from '../../../modules/local/utils'
include { getChannels               } from '../../../modules/local/utils'
include { inputBytes                } from '../../../modules/local/utils'
include { instansegGpuMaxChannels   } from '../../../modules/local/utils'
include { pixelSize                 } from '../../../modules/local/utils'
include { sizeTier                  } from '../../../modules/local/utils'
include { virtuesChannels           } from '../../../modules/local/utils'

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    SUBWORKFLOW TO INITIALISE PIPELINE
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

workflow PIPELINE_INITIALISATION {
    take:
    version // boolean: Display version and exit
    validate_params // boolean: Boolean whether to validate parameters against the schema at runtime
    monochrome_logs // boolean: Do not use coloured log outputs
    nextflow_cli_args //   array: List of positional nextflow CLI args
    outdir //  string: The output directory where the results will be saved
    input //  string: Path to input samplesheet
    help // boolean: Display help message and exit
    help_full // boolean: Show the full help message
    show_hidden // boolean: Show hidden parameters in the help message

    main:

    ch_versions = channel.empty()

    //
    // Print version and exit if required and dump pipeline parameters to JSON file
    //
    UTILS_NEXTFLOW_PIPELINE(
        version,
        true,
        outdir,
        workflow.profile.tokenize(',').intersect(['conda', 'mamba']).size() >= 1,
    )

    //
    // Validate parameters and generate parameter summary to stdout
    //

    def before_text = ""
    def after_text = ""
    before_text = """
-\033[2m----------------------------------------------------\033[0m-
\033[0;35m  ${workflow.manifest.name} ${workflow.manifest.version}\033[0m
\033[2m  ${workflow.manifest.description}\033[0m
-\033[2m----------------------------------------------------\033[0m-
"""
    after_text = """
* The nf-core framework
    https://doi.org/10.1038/s41587-020-0439-x

* Software dependencies
    https://github.com/CosciaLab/histo/blob/main/CITATIONS.md
"""
    if (monochrome_logs) {
        before_text = before_text.replaceAll(/\033\[[0-9;]*m/, '')
    }

    command = "nextflow run ${workflow.manifest.name} -profile singularity,slurm -params-file params.yml"

    UTILS_NFSCHEMA_PLUGIN(
        workflow,
        validate_params,
        null,
        help,
        help_full,
        show_hidden,
        before_text,
        after_text,
        command,
        // cast_cli_params: CLI values arrive as strings and would fail number/boolean validation
        true,
    )

    //
    // Check config provided to the pipeline
    //
    UTILS_NFCORE_PIPELINE(
        nextflow_cli_args
    )

    // size_* profiles predate automatic tiers; kept for one release so 4.0.0 launch scripts still run.
    workflow.profile.tokenize(',').findAll { name -> name ==~ /size_(tiny|small|medium|huge)/ }.each { name ->
        log.warn("-profile ${name} is ignored: resources are sized automatically from the input (docs/usage.md#profiles).")
    }

    //
    // Create channel from input file provided through params.input
    // use_preprocessing: one row per acquisition cycle; otherwise one row per sample, already sopa-readable.
    // cycle_rows and sample_tiers (IF only) are declared here because the marker sheet block below also needs them.
    def cycle_rows = null
    def sample_tiers = [:]
    def he_rows = []

    if (params.use_preprocessing) {
        // Rows are [meta, image_tiles, dfp, ffp, marker_sheet], in schema property order.
        def all_rows = samplesheetToList(params.input, "${projectDir}/assets/schema_input_cycle.json")

        validateHeRows(all_rows)
        he_rows = all_rows.findAll { row -> row[0].modality == 'HE' }
        // modality is dropped from IF metas so they, and their task hashes, match runs without HE.
        cycle_rows = all_rows
            .findAll { row -> row[0].modality != 'HE' }
            .collect { row -> [row[0].findAll { k, _v -> k != 'modality' }] + row.drop(1) }

        validateIlluminationColumns(cycle_rows)
        validateCycleNumbers(cycle_rows)
        validateMarkerSheetColumn(cycle_rows)

        // One tier per sample from the sum of its cycle files; every cycle meta carries it.
        sample_tiers = cycle_rows.groupBy { row -> row[0].id }.collectEntries { sample, rows ->
            [sample, sampleSizeTier(sample, rows.collect { row -> row[1] })]
        }
        cycle_rows = cycle_rows.collect { row -> [row[0] + [size_tier: sample_tiers[row[0].id]]] + row.drop(1) }

        channel
            .fromList(cycle_rows)
            .map { meta, image_tiles, dfp, ffp, _marker_sheet ->
                // sdata_dir and marker_sheet are per sample, so both are attached after stitching
                // (marker_sheet via ch_markersheet).
                [meta, image_tiles, dfp, ffp]
            }
            .set { ch_samplesheet }
    }
    else {
        channel
            .fromList(samplesheetToList(params.input, "${projectDir}/assets/schema_input.json"))
            .map { meta, data_path ->
                if (!data_path) {
                    error("The `data_path` column must be provided when use_preprocessing is false")
                }

                if (!meta.sample) {
                    meta.sample = file(data_path).baseName
                }

                meta.data_dir = data_path
                meta.sdata_dir = "${meta.sample}.zarr"
                meta.size_tier = sampleSizeTier(meta.sample, [data_path])

                return meta
            }
            .set { ch_samplesheet }
    }

    // Params validation
    rejectSpacedBooleans(workflow.commandLine)
    rejectStringBooleans(params)
    rejectUnknownParams(params)
    validateParams(params)

    // Marker sheets, one per sample, emitted as paths (each consumer parses the CSV itself).
    // Validated here, not in a channel operator, where a failed assert dies without a message.
    if (params.use_preprocessing) {
        def sheets_by_sample = markerSheetsBySample(cycle_rows)

        // Every marker sheet column is declared as meta, so each row is [meta], hence it[0].
        // Parsed once: the same file is checked against every sample's sheet.
        def virtues_stats = params.use_virtues && params.virtues_stats
            ? new groovy.json.JsonSlurper().parse(new File(params.virtues_stats.toString()))
            : null
        sheets_by_sample.each { sample, sheet ->
            def rows = samplesheetToList(sheet, "${projectDir}/assets/schema_marker.json").collect { row -> row[0] }
            validateMarkersheet(rows, sample)
            checkReferenceChannels(rows, sample)
            if (params.use_virtues) {
                validateVirtuesMarkers(rows, "marker_sheet for sample '${sample}'", virtues_stats)
            }
        }

        ch_markersheet = channel.fromList(
            sheets_by_sample.collect { sample, sheet -> [[id: sample, size_tier: sample_tiers[sample]], file(sheet)] }
        )
    }
    else {
        // Pre-stitched images are assumed to carry their own channel names.
        ch_markersheet = channel.empty()
    }

    // One H&E image per sample, only with use_he (validateHeRows guarantees the rows exist).
    ch_he = channel.fromList(
        params.use_he ? he_rows.collect { row -> [[id: row[0].id], file(row[1])] } : []
    )

    emit:
    samplesheet = ch_samplesheet
    markersheet = ch_markersheet
    he = ch_he
    versions = ch_versions
}

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    SUBWORKFLOW FOR PIPELINE COMPLETION
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

workflow PIPELINE_COMPLETION {
    take:
    email //  string: email address
    email_on_fail //  string: email address sent on pipeline failure
    plaintext_email // boolean: Send plain-text email instead of HTML
    outdir //    path: Path to output directory where results will be published
    monochrome_logs // boolean: Disable ANSI colour codes in log output

    main:
    summary_params = paramsSummaryMap(workflow, parameters_schema: "nextflow_schema.json")

    //
    // Completion email and summary
    //
    workflow.onComplete {
        if (email || email_on_fail) {
            completionEmail(
                summary_params,
                email,
                email_on_fail,
                plaintext_email,
                outdir,
                monochrome_logs,
                [],
            )
        }

        completionSummary(monochrome_logs)

    }

    workflow.onError {
        log.error "Pipeline failed. Read the failing task's .command.err and .command.out in its work directory (with use_qc, Ashlar's errors are in .command.out), then .nextflow.log."
    }
}

/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    FUNCTIONS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

// A sample's resource tier (conf/sizes.config) from its input files, logged so the choice is visible.
// An unreadable size (e.g. a remote file) gets the largest tier rather than failing the run.
def sampleSizeTier(sample, List paths) {
    def bytes = inputBytes(paths)
    if (bytes == null) {
        log.warn("${sample}: input size unreadable -> size tier huge")
        return 'huge'
    }
    def tier = sizeTier(bytes)
    // Locale.ROOT: a decimal point whatever the machine's locale, for tools/resource_report.py --log.
    log.info("${sample}: inputs ${String.format(java.util.Locale.ROOT, '%.1f', bytes / 1e9)} GB -> size tier ${tier}")
    return tier
}

// H&E rows (IF_or_HE = HE) ride on a sample's IF cycles; JSON Schema cannot check across rows.
// Empty IF_or_HE counts as IF. Runs before the cycle checks, which then see IF rows only.
def validateHeRows(rows) {
    def heRows = rows.findAll { row -> row[0].modality == 'HE' }

    if (params.use_he && !heRows) {
        error("use_he is set but no samplesheet row has IF_or_HE = HE.")
    }
    if (heRows && !params.use_he) {
        error("HE rows need use_he: the samplesheet has IF_or_HE = HE rows but use_he is not set.")
    }

    def ifSamples = rows.findAll { row -> row[0].modality != 'HE' }.collect { row -> row[0].id } as Set
    heRows.groupBy { row -> row[0].id }.each { sample, hes ->
        if (hes.size() > 1) {
            error("Sample '${sample}': at most one HE row, found ${hes.size()}.")
        }
        if (!(sample in ifSamples)) {
            error("Sample '${sample}': an HE row needs the sample's IF cycles; none have IF_or_HE = IF or empty.")
        }
    }
    // Every store gets an H&E; a sample without one would otherwise stop the run after segmentation.
    def withoutHe = (ifSamples - (heRows.collect { row -> row[0].id } as Set)).sort()
    if (params.use_he && withoutHe) {
        error("use_he needs one HE row per sample; none for: ${withoutHe.join(', ')}.")
    }
    return rows
}

// dfp/ffp must be given for every cycle of a sample or none; a mix silently misaligns
// profiles against images in Ashlar. JSON Schema cannot check across rows.
def validateIlluminationColumns(rows) {
    rows.groupBy { row -> row[0].id }.each { sample, cycles ->
        def withProfiles = cycles.count { row -> row[2] && row[3] }
        assert withProfiles == 0 || withProfiles == cycles.size() : (
            "Sample '${sample}': dfp and ffp must be given for every cycle or for none. " +
            "Found ${withProfiles} of ${cycles.size()} cycles with profiles. " +
            "Supplying them for some cycles only would misalign illumination profiles against images."
        )
    }
    return rows
}

// cycle_number must run 1..N per sample. Repeats give two cycles the same meta (the BaSiCPy
// join key), so profiles attach by completion order. Gaps usually mean a missing cycle.
def validateCycleNumbers(rows) {
    rows.groupBy { row -> row[0].id }.each { sample, cycles ->
        def numbers = cycles.collect { row -> row[0].cycle_number }.sort()
        def expected = (1..numbers.size()).toList()

        def repeated = numbers.countBy { n -> n }.findAll { _n, count -> count > 1 }.keySet().sort()
        assert !repeated : (
            "Sample '${sample}': cycle_number is repeated: ${repeated}. Cycles are identified " +
            "by sample and cycle_number together, so two rows sharing both are the same cycle " +
            "as far as the pipeline can tell, and each cycle's illumination profile would be " +
            "attached to whichever image finished first. Number the cycles 1..${numbers.size()}."
        )

        assert numbers == expected : (
            "Sample '${sample}': cycle_number must run 1..${numbers.size()} without gaps. " +
            "Got ${numbers}. A gap usually means a cycle is missing from the samplesheet, and " +
            "the pipeline would process the rest without remarking on it."
        )
    }
    return rows
}

// marker_sheet repeats on every cycle row of a sample; all copies must agree.
def validateMarkerSheetColumn(rows) {
    rows.groupBy { row -> row[0].id }.each { sample, cycles ->
        def sheets = cycles.collect { row -> row[4] as String }.unique()
        assert sheets.size() == 1 : (
            "Sample '${sample}': every cycle must name the same marker_sheet. Found " +
            "${sheets.size()}: ${sheets}. The marker sheet describes the whole stitched " +
            "image rather than one cycle of it, so a sample can only have one."
        )
    }
    return rows
}

// Sample name to marker sheet. Relies on validateMarkerSheetColumn having run.
def markerSheetsBySample(rows) {
    return rows.collectEntries { row -> [(row[0].id): row[4]] }
}

// Marker sheet checks that JSON Schema cannot express.
def validateMarkersheet(rows, sample = null) {
    def where = sample ? "marker_sheet for sample '${sample}'" : "marker_sheet"
    // channel_number is continuous across cycles; restarting per cycle mislabels later channels.
    def numbers = rows.collect { row -> row.channel_number }
    def expected = (1..rows.size()).toList()
    assert numbers == expected : (
        "${where}: channel_number must run 1..${rows.size()} continuously across all cycles, " +
        "without restarting per cycle. Got ${numbers}."
    )

    // Unique marker names: they become feature columns, and roleByName below (collectEntries)
    // would silently keep only the last role of a duplicate. Also saves a full stitch.
    def duplicateNames = rows
        .groupBy { row -> row.marker_name }
        .findAll { _name, group -> group.size() > 1 }
        .keySet()
        .sort()
    assert !duplicateNames : (
        "${where}: marker_name must be unique. Repeated: ${duplicateNames}. Marker names " +
        "become the feature matrix column names, so a duplicate makes a column ambiguous."
    )

    // Every cycle needs a dna channel: registration, segmentation and the photobleaching metric use it.
    def cyclesWithoutDna = rows
        .groupBy { row -> row.cycle_number }
        .findAll { _cycle, channels -> !channels.any { row -> row.channel_role == 'dna' } }
        .keySet()
        .sort()
    assert !cyclesWithoutDna : (
        "${where}: every cycle needs at least one channel with channel_role 'dna'. " +
        "Missing for cycle(s): ${cyclesWithoutDna}. Registration, segmentation and the " +
        "cross-cycle photobleaching check all read the nuclear stain."
    )

    // A background channel must have role autofluorescence. Checked even without backsub,
    // since QC reads channel_role too.
    def roleByName = rows.collectEntries { row -> [(row.marker_name): row.channel_role] }
    def wrongRole = rows
        .findAll { row -> row.background && roleByName[row.background] != 'autofluorescence' }
        .collect { row -> "${row.marker_name} -> ${row.background} (role: ${roleByName[row.background] ?: 'no such channel'})" }
    assert !wrongRole : (
        "${where}: background must name a channel whose channel_role is " +
        "'autofluorescence'. Offending rows: ${wrongRole}"
    )

    // backsub needs exposure and a valid background; otherwise it fails confusingly inside the tool.
    if (params.use_backsub) {
        def noExposure = rows.findAll { row -> !row.exposure }.collect { row -> row.marker_name }
        assert !noExposure : (
            "${where}: use_backsub is enabled, so every channel needs an exposure. " +
            "Missing for: ${noExposure}"
        )

        def names = rows.collect { row -> row.marker_name } as Set
        def unknown = rows.findAll { row -> row.background && !(row.background in names) }
            .collect { row -> "${row.marker_name} -> ${row.background}" }
        assert !unknown : (
            "${where}: background must name another channel's marker_name. Unknown: ${unknown}"
        )

        // Removing extra dna channels is common; removing all of them fails late, in QC_IMAGES.
        assert rows.any { row -> row.channel_role == 'dna' && !row.remove } : (
            "${where}: use_backsub is enabled, so remove drops channels, and every 'dna' " +
            "channel is marked remove. Keep at least one 'dna' channel without remove: " +
            "segmentation and QC read the nuclear stain after removal."
        )

        // Segmentation runs after backsub, so a removed channel is no longer in the image.
        def removed = rows.findAll { row -> row.remove }.collect { row -> row.marker_name } as Set
        ['cellpose_channels', 'instanseg_channels', 'nimbus_channels'].each { param ->
            def value = params[param]
            if (!(value instanceof CharSequence)) {
                return
            }
            // Same split as getChannels (modules/local/utils.nf).
            def gone = value.toString().split(/[ ,|]+/).findAll { name -> name in removed }
            assert !gone : (
                "${where}: ${param} names channel(s) marked remove: ${gone}. With use_backsub, " +
                "removed channels are dropped before segmentation."
            )
        }
    }
    else {
        def ignored = rows.findAll { row -> row.remove }.collect { row -> row.marker_name }
        if (ignored) {
            log.warn(
                "${where}: remove has no effect without use_backsub; these channels are kept: ${ignored}"
            )
        }
    }

    if (params.use_projection) {
        validateProjectionGroups(rows, where)
    }

    // The same count SEGMENTATION takes, from the sheet after backsub drops removed channels.
    if (params.use_gpu && params.use_instanseg && params.instanseg_channels == null) {
        def kept = params.use_backsub ? rows.findAll { row -> !row.remove } : rows
        segmentationTargets(params).each { target ->
            def n_channels = defaultInstansegChannels(kept, target).size()
            assert n_channels <= instansegGpuMaxChannels() : (
                "${where}: InstanSeg ${target} would read ${n_channels} channels (channel_role dna and marker), " +
                "but use_gpu runs InstanSeg on at most ${instansegGpuMaxChannels()} until its GPU memory is " +
                "measured (ROADMAP). Set instanseg_channels, or set use_gpu to false."
            )
        }
    }

    return rows
}

// VirTues embeds a channel only when it has a uniprot_id; checked on the rows backsub keeps.
def validateVirtuesMarkers(rows, where, stats = null) {
    def kept = params.use_backsub ? rows.findAll { row -> !row.remove } : rows

    if (!kept.any { row -> row.uniprot_id }) {
        error("${where}: use_virtues needs a uniprot_id on at least one marker row; a channel is embedded only when it has one.")
    }

    def dna = kept.findAll { row -> row.channel_role == 'dna' && row.uniprot_id }.collect { row -> row.marker_name }
    if (dna) {
        error("${where}: DNA stains are not embedded; remove the uniprot_id from: ${dna}.")
    }

    def repeated = kept
        .findAll { row -> row.uniprot_id }
        .groupBy { row -> row.uniprot_id }
        .findAll { _id, group -> group.size() > 1 }
        .keySet()
        .sort()
    if (repeated) {
        error("${where}: uniprot_id must be unique. Repeated: ${repeated}.")
    }

    if (stats != null) {
        def recorded = stats.markers ?: [:]
        def channels = virtuesChannels(kept)
        def missing = channels.findAll { name, _id -> !recorded.containsKey(name) }.collect { name, _id -> name }
        if (missing) {
            error("${where}: virtues_stats has no statistics for: ${missing}.")
        }
        channels.each { name, id ->
            if (recorded[name].uniprot_id != id) {
                error("${where}: virtues_stats records a different uniprot_id for: ${name} (sheet ${id}, stats ${recorded[name].uniprot_id}).")
            }
        }
    }
}

// Mirrors resolve_groups in bin/project_channels.py, so an empty group fails before stitching.
def validateProjectionGroups(rows, where) {
    // Removed channels are gone from the image by the time it is projected.
    def kept = params.use_backsub ? rows.findAll { row -> !row.remove } : rows
    def bySheet = rows.any { row -> row.segmentation }

    if (bySheet && params.use_backsub) {
        def gone = rows.findAll { row -> row.remove && row.segmentation in ['nuclear', 'cell'] }.collect { row -> row.marker_name }
        assert !gone : (
            "${where}: segmentation selects channel(s) marked remove: ${gone}. With use_backsub, " +
            "removed channels are dropped before projection."
        )
    }

    def groups = bySheet
        ? [
            nuclear: kept.findAll { row -> row.segmentation == 'nuclear' },
            cell: kept.findAll { row -> row.segmentation == 'cell' },
        ]
        : [
            nuclear: kept.findAll { row -> row.channel_role == 'dna' },
            cell: kept.findAll { row ->
                row.channel_role == 'marker' &&
                    (row.channel_compartment ?: '').split(/\+/).any { c -> c in ['membrane', 'cytoplasm'] }
            },
        ]
    def how = bySheet
        ? "the segmentation column"
        : "channel_role 'dna' (nuclear) and markers with channel_compartment membrane or cytoplasm (cell)"
    def empty = groups.findAll { _name, group -> !group }.keySet().toList()
    assert !empty : (
        "${where}: use_projection needs at least one channel for ${empty.collect { target -> "'${target}'" }.join(' and ')}, " +
        "selected by ${how}. Set the segmentation column to 'nuclear' or 'cell' on the channels to use."
    )
}

// Element at a Python-style index (-1 is the last), or null when out of range.
def atIndex(list, index) {
    return index < list.size() && index >= -list.size() ? list[index] : null
}

// Integer value of the first matching flag in a CLI string (`-c 1`, `-c1`, `--channel=1`), else null.
def flagValue(args, flags) {
    def tokens = (args ?: '').tokenize(' ')
    return tokens.indexed().findResult { i, t ->
        def value = null
        if (t in flags) {
            value = i + 1 < tokens.size() ? tokens[i + 1] : null
        }
        else {
            def flag = flags.find { f -> t.startsWith("${f}=") || (f.size() == 2 && t.startsWith(f) && t.size() > 2) }
            value = flag ? t.substring(flag.size()).replaceFirst('^=', '') : null
        }
        value?.isInteger() ? value.toInteger() : null
    }
}

// Image index of the first dna channel by channel_number; the Coreograph sweep dearrays on it.
// Rows may come from splitCsv, so channel_number can be text.
def dearrayChannel(rows) {
    return rows.sort(false) { row -> row.channel_number as Integer }.findIndexOf { row -> row.channel_role == 'dna' }
}

// Image index of the dna channel in the highest cycle (the first, if several); H&E registers on it.
// Pass backsub's sheet for backsub images: it drops and renumbers channels.
def lastDnaChannel(rows) {
    def sorted = rows.sort(false) { row -> row.channel_number as Integer }
    def dna = sorted.findAll { row -> row.channel_role == 'dna' }
    if (!dna) {
        error("The marker sheet has no dna channel, which H&E registration needs.")
    }
    def uncycled = dna.findAll { row -> !(row.cycle_number as String)?.trim() }.collect { row -> row.marker_name }
    if (uncycled) {
        error("H&E registration needs the cycle_number of every dna channel; missing for: ${uncycled.join(', ')}")
    }
    def lastCycle = dna.collect { row -> row.cycle_number as Integer }.max()
    return sorted.findIndexOf { row -> row.channel_role == 'dna' && (row.cycle_number as Integer) == lastCycle }
}

// Ashlar and Coreograph take the nuclear channel by index from *_args, not from the sheet.
// A non-dna channel there registers or dearrays on a marker without any error, so stop.
def checkReferenceChannels(rows, sample = null) {
    def where = sample ? "Sample '${sample}'" : "marker_sheet"
    def problems = []

    // Ashlar applies one within-cycle index (default 0, -1 for the last) to every cycle.
    def align = flagValue(params.ashlar_args, ['-c', '--align-channel']) ?: 0
    def offCycles = rows.groupBy { row -> row.cycle_number }.sort().findResults { cycle, channels ->
        def ch = atIndex(channels.sort(false) { row -> row.channel_number }, align)
        ch?.channel_role == 'dna' ? null : "cycle ${cycle}: ${ch ? "${ch.marker_name} (${ch.channel_role})" : 'no such channel'}"
    }
    if (offCycles) {
        problems << (
            "Ashlar aligns every cycle on within-cycle channel index ${align} (ashlar_args -c, " +
            "default 0), which is not a dna channel in ${offCycles.join('; ')}. Put the nuclear " +
            "stain at the same position in every cycle, or set -c."
        )
    }

    // Coreograph reads one index (default 0, -1 for the last) of the stitched image, all channels.
    // Only with coreograph_args: without them the sweep dearrays on the first dna channel itself.
    if (params.use_tma_dearray && params.coreograph_args) {
        def index = flagValue(params.coreograph_args, ['--channel']) ?: 0
        def ch = atIndex(rows.sort(false) { row -> row.channel_number }, index)
        if (ch?.channel_role != 'dna') {
            problems << (
                "Coreograph dearrays on channel index ${index} (coreograph_args --channel, default 0), " +
                "which is ${ch ? "${ch.marker_name} (${ch.channel_role})" : 'not in the sheet'}, not a " +
                "dna channel. Set --channel to a dna channel_number minus 1."
            )
        }
    }

    problems.each { problem ->
        if (params.skip_reference_dna_check) {
            log.warn("${where}: ${problem} Continuing because skip_reference_dna_check is set.")
        }
    }
    // A plain boolean, so the assert does not repeat the message in its value dump.
    def ok = params.skip_reference_dna_check || !problems
    assert ok : (
        "${where}: ${problems.join(' ')} If this is intended, set skip_reference_dna_check: true."
    )
    return rows
}

// Every parameter in nextflow_schema.json (top level and $defs groups), as name to definition.
def schemaParams() {
    def schema = new groovy.json.JsonSlurper().parseText(
        file("${projectDir}/nextflow_schema.json").text
    )
    def declared = [:]
    declared.putAll(schema.properties ?: [:])
    (schema['$defs'] ?: [:]).each { _group, body ->
        declared.putAll(body.properties ?: [:])
    }
    return declared
}

// Rejects `--flag false` for booleans: Nextflow sets the bare flag to true and drops the value,
// which survives only in workflow.commandLine. `--flag true` is rejected too, for consistency.
def rejectSpacedBooleans(command_line) {
    if (!command_line) {
        return command_line
    }

    def booleans = schemaParams().findAll { _name, definition -> definition.type == 'boolean' }.keySet()

    // Tokenised, not regex: the pair arrives quoted (`'--use_qc false'`) and interpolated
    // slashy patterns fail under the Nextflow 26 parser.
    def tokens = command_line.replace("'", " ").replace('"', " ").tokenize(" ")

    def offenders = []
    tokens.eachWithIndex { token, i ->
        if (!token.startsWith("--")) {
            return
        }
        def name = token.substring(2)
        // Next token starting with `-` means a bare flag. `--x=false` is left to rejectStringBooleans.
        if (name in booleans && i + 1 < tokens.size() && !tokens[i + 1].startsWith("-")) {
            offenders << "  --${name} ${tokens[i + 1]}"
        }
    }
    offenders = offenders.sort()

    if (!offenders) {
        return command_line
    }

    error(
        "Boolean parameter(s) written with a space:\n${offenders.join('\n')}\n\n" +
        "Nextflow reads the flag on its own and throws the value away, so each of these " +
        "is enabled regardless of what follows it. The value never reaches the pipeline, " +
        "which is why this has to be caught here rather than checked after the fact.\n\n" +
        "Use a params file, where the value is a real boolean:\n\n" +
        "    nextflow run . -params-file params.yml\n\n" +
        "To switch a boolean on, a bare flag is enough: `--use_cellpose`."
    )
}

// Rejects `--flag=false`: the string "false" is truthy in Groovy, and params ignores writes to
// keys already set, so it cannot be coerced. A bare flag arrives as "true" and is allowed.
def rejectStringBooleans(params) {
    def declared = schemaParams()
    def offenders = declared
        .findAll { name, definition ->
            definition.type == 'boolean' &&
                params.containsKey(name) &&
                params[name] instanceof CharSequence &&
                params[name].toString().toLowerCase() != 'true'
        }
        .collect { name, _definition -> "  --${name}=${params[name]}" }
        .sort()

    if (!offenders) {
        return params
    }

    error(
        "Boolean parameter(s) given as text on the command line:\n${offenders.join('\n')}\n\n" +
        "Nextflow passes these through as strings, and every non-empty string is true in " +
        "Groovy, so the pipeline would read each of these as enabled and do the opposite " +
        "of what was asked while reporting success. The value cannot be corrected here " +
        "because a parameter already set on the command line is not writable. Use a " +
        "params file instead, where `false` is a real boolean:\n\n" +
        "    nextflow run . -params-file params.yml\n\n" +
        "To switch a boolean on, a bare flag works: `--use_cellpose`."
    )
}

// Rejects params the schema does not declare, which would otherwise be silently ignored.
// TODO: replace with nf-schema's validation.failUnrecognisedParams once it stops throwing (broken up to 2.8.0).
def rejectUnknownParams(params) {
    def declared = schemaParams().keySet()

    // Set by tooling, not users. A missing entry aborts every nf-test pipeline run.
    def injected = [
        'nf_test_output',  // nf-test
        // tests/nextflow.config, for the nf-core module tests
        'modules_testdata_base_path',
    ] as Set

    // Removed params stop the run: a stale params file must not silently run something else.
    def gone = 'StarDist is no longer offered; use use_cellpose or use_instanseg'
    def removed = [
        technology: 'always ome_tif',
        aggregate_channels: 'always on',
        use_stardist: gone,
        stardist_model_type: gone,
        prob_thresh: gone,
        nms_thresh: gone,
        stardist_channels: gone,
        stardist_kwargs: gone,
        instanseg_target: 'use segment_cells and segment_nuclei',
        min_intensity_ratio: 'cells are never dropped at aggregation; filtering comes in a later release',
    ]
    def stale = removed.findAll { name, _now -> params.containsKey(name) }
    if (stale) {
        error(stale.collect { name, now -> "${name} was removed in 2.0 (${now})" }.join('\n'))
    }

    def unknown = (params.keySet() - declared - injected).sort()
    if (!unknown) {
        return params
    }

    // Substring match catches doubled prefixes such as `use_use_tma_dearray`.
    def hints = unknown.collectEntries { name ->
        def near = declared.findAll { d -> d != name && (d.contains(name) || name.contains(d)) }.sort()
        [(name): near]
    }

    def lines = unknown.collect { name ->
        hints[name] ? "  ${name}  (did you mean: ${hints[name].join(', ')}?)" : "  ${name}"
    }

    error(
        "Unrecognised parameter(s):\n${lines.join('\n')}\n\n" +
        "Every parameter must be declared in nextflow_schema.json. A parameter that is " +
        "not declared is silently ignored, so a run configured with a misspelt switch " +
        "does the opposite of what was asked and still reports success. Run with --help " +
        "to list the parameters this pipeline accepts."
    )
}

def validateParams(params) {
    def STAINING_BASED_METHODS = ['use_cellpose', 'use_instanseg']
    def enabled = STAINING_BASED_METHODS.count { p -> params[p] }

    // InstanSeg rescales to its training resolution; without it the objects are at the wrong scale
    // and the run succeeds with few or no cells.
    // Called unconditionally so a conflicting pixel-size pair stops every run, not only InstanSeg's.
    pixelSize(params)
    if (params.instanseg_pixel_size != null) {
        log.warn("instanseg_pixel_size is deprecated; use pixel_size.")
    }
    assert !(params.use_instanseg && pixelSize(params) == null) :
        "use_instanseg requires pixel_size (microns per pixel of the image). Without it " +
        "InstanSeg does not rescale and may return no cells."

    // Channel roles come from the marker sheet, which pre-stitched input does not have.
    assert !(params.use_instanseg && params.instanseg_channels == null && !params.use_preprocessing) :
        "use_instanseg without use_preprocessing needs instanseg_channels: the default channels " +
        "come from the marker sheet. Name the channels, separated by space, comma or pipe."

    // Nimbus scores each segmented cell, at the model's training resolution.
    assert !(params.use_nimbus && pixelSize(params) == null) :
        "use_nimbus requires pixel_size (microns per pixel of the image). Without it Nimbus " +
        "cannot rescale to its training resolution."
    assert !(params.use_nimbus && !('cells' in segmentationTargets(params))) :
        "use_nimbus requires segment_cells: Nimbus scores cells, so there must be a cell segmentation."
    assert !(params.use_nimbus && params.nimbus_channels == null && !params.use_preprocessing) :
        "use_nimbus without use_preprocessing needs nimbus_channels: the default channels " +
        "come from the marker sheet. Name the channels, separated by space, comma or pipe."
    if (params.use_nimbus && !params.use_gpu) {
        log.warn("use_nimbus without use_gpu: near-identical scores, but a whole slide can take days on CPU and may exceed the task time limit.")
    }

    if (params.use_virtues) {
        if (!params.use_gpu) {
            error("use_virtues requires use_gpu: VirTues runs on FlashAttention, which has no CPU path.")
        }
        if (!params.use_preprocessing) {
            error("use_virtues requires use_preprocessing: UniProt IDs come from the marker sheet, which pre-stitched input does not have.")
        }
        if (!params.use_tissue_segmentation) {
            error("use_virtues requires use_tissue_segmentation: intensity statistics are computed over tissue pixels.")
        }
        if (!('cells' in segmentationTargets(params))) {
            error("use_virtues requires segment_cells: VirTues embeds cells, so there must be a cell segmentation.")
        }
        if (pixelSize(params) == null) {
            error("use_virtues requires pixel_size (microns per pixel of the image): VirTues runs at 1 µm per pixel.")
        }
    }
    if (params.virtues_stats && !params.use_virtues) {
        error("virtues_stats is set but use_virtues is not.")
    }

    if (params.use_he && !params.use_preprocessing) {
        error("use_he requires use_preprocessing: the H&E row is read from the cycle samplesheet.")
    }
    if (params.use_he && pixelSize(params) == null) {
        error("use_he requires pixel_size (microns per pixel of the image): placement, crops and the H&E grid are in microns.")
    }
    if (params.use_he && params.preprocessing_only) {
        log.warn("use_he with preprocessing_only: the H&E is not registered, since there are no stores to add it to.")
    }

    if (params.preprocessing_only) {
        assert params.use_preprocessing : "preprocessing_only requires use_preprocessing: with " +
            "pre-stitched input there is nothing to run."
        log.info("preprocessing_only: stopping after preprocessing; no segmentation, quantification or sample QC (Ashlar's QC stays with use_qc).")
    }
    else {
        assert enabled >= 1 : "A segmentation method is required: set at least one of use_cellpose and use_instanseg " +
            "to true, or use a profile that does (for example -profile test)"
        // The same function that builds the specs, so validation and segmentation cannot disagree.
        assert segmentationTargets(params) :
            "At least one of segment_cells and segment_nuclei must be true: otherwise there is nothing to segment."
    }

    if (params.use_projection) {
        assert params.use_cellpose : "use_projection requires use_cellpose: the projection is " +
            "Cellpose's two input channels."
        assert params.use_preprocessing : "use_projection requires use_preprocessing: the channels " +
            "come from the marker sheet, which pre-stitched input does not have."
        assert params.cellpose_channels == null : "use_projection sets the Cellpose channels to the " +
            "projection's 'cell' and 'nuclear', so cellpose_channels must be unset. Got: ${params.cellpose_channels}"
    }
    // Without instanseg_channels the count comes from each marker sheet (validateMarkersheet).
    if (params.use_gpu && params.use_instanseg && params.instanseg_channels != null) {
        def n_channels = getChannels(params.instanseg_channels, true).size()
        assert n_channels <= instansegGpuMaxChannels() :
            "use_gpu runs InstanSeg on at most ${instansegGpuMaxChannels()} channels until its GPU memory is " +
            "measured (ROADMAP); instanseg_channels names ${n_channels}. Name fewer, or set use_gpu to false."
    }
    assert !(params.keep_projection && !params.use_projection) :
        "keep_projection requires use_projection: without it there is no projected image to keep."

    // Dearraying (preprocessing only) sets meta.slide, which MERGE_SPATIALDATA groups on;
    // without it every core shares a null key and unrelated slides merge.
    assert !(params.use_tma_dearray && !params.use_preprocessing) :
        "use_tma_dearray requires use_preprocessing. Dearraying is part of the preprocessing " +
        "half; to re-enter already-dearrayed cores, list them in the samplesheet with " +
        "use_preprocessing = false and use_tma_dearray = false."

    // Without coreograph_args the downsample factor is chosen by a sweep scored against these.
    if (params.use_tma_dearray && !params.coreograph_args) {
        assert params.tma_expected_cores != null && params.tma_core_diameter_mm != null :
            "use_tma_dearray needs tma_expected_cores (total cores on the slide) and " +
            "tma_core_diameter_mm (core diameter in mm) to choose Coreograph's downsample factor. " +
            "To set Coreograph's arguments yourself instead, set coreograph_args."
        assert params.tma_expected_cores > 0 :
            "tma_expected_cores must be greater than 0. Got: ${params.tma_expected_cores}"
        assert params.tma_core_diameter_mm > 0 :
            "tma_core_diameter_mm must be greater than 0. Got: ${params.tma_core_diameter_mm}"
    }
    // CORE_REGIONS assumes one crop size per slide, which --tissue mode does not give.
    assert !(params.use_tma_dearray && '--tissue' in (params.coreograph_args ?: '').tokenize(' ')) :
        "Coreograph --tissue mode sizes each crop separately, which core regions do not support. " +
        "Remove --tissue from coreograph_args."

    // QC reads the mean, and a repeated statistic would write duplicate columns.
    if (params.quantification_statistics != null) {
        def stats = params.quantification_statistics.split(',') as List
        assert 'mean' in stats : "quantification_statistics must include mean: QC reads it. " +
            "Got: ${params.quantification_statistics}"
        def twice = stats.findAll { s -> stats.count(s) > 1 }.unique()
        assert !twice : "quantification_statistics lists ${twice.join(', ')} twice. " +
            "Got: ${params.quantification_statistics}"
    }

    return params
}

// Each meta's entry in ch_optional ([meta, value]), matched on meta.id: [meta, value], or [meta, []] without one.
// Matched on id because the sides' metas differ (e.g. Ashlar's is only [id]).
def optionalById(ch_meta, ch_optional) {
    return ch_meta
        .map { meta -> [meta.id, meta] }
        // remainder: true keeps a meta with no entry; the missing side becomes null.
        .join(ch_optional.map { meta, value -> [meta.id, value] }, remainder: true)
        // Indexed, not destructured: an entry with no meta is only [id, null, value], and is dropped.
        .filter { row -> row[1] != null }
        .map { row -> [row[1], row.size() > 2 && row[2] ? row[2] : []] }
}
