// Cycles in, one stitched OME-TIFF per sample (or per TMA core) out.
// Grouping and multiMap pattern adapted from nf-core/mcmicro workflows/mcmicro.nf.

include { BASICPY    } from '../../../modules/nf-core/basicpy/main'
include { ASHLAR     } from '../../../modules/nf-core/ashlar/main'
include { BACKSUB    } from '../../../modules/nf-core/backsub/main'
include { COREOGRAPH } from '../../../modules/nf-core/coreograph/main'
include { COREOGRAPH_DETECT } from '../../../modules/local/coreograph_detect/main'
include { COREOGRAPH_SELECT } from '../../../modules/local/coreograph_select/main'
include { CORE_REGIONS      } from '../../../modules/local/core_regions/main'
include { dearrayChannel; flagValue } from '../utils_nfcore_histo_pipeline'

workflow PREPROCESS_IMAGES {
    take:
    ch_cycles // channel: [ val(meta), path(image_tiles), path(dfp), path(ffp) ]
    ch_markersheet // channel: [ val(meta), path(csv) ] one marker sheet per sample, or empty

    main:

    // Illumination correction: supplied dfp/ffp are used, otherwise BaSiCPy computes them.
    // validateIlluminationColumns guarantees all-or-nothing per sample.
    ch_cycles
        .branch { _meta, _image_tiles, dfp, ffp ->
            supplied: dfp && ffp
            compute: true
        }
        .set { ch_illumination }

    BASICPY(ch_illumination.compute.map { meta, image_tiles, _dfp, _ffp -> [meta, image_tiles] })

    // meta carries cycle_number, so join() attaches each cycle's own profiles.
    ch_computed = ch_illumination.compute
        .map { meta, image_tiles, _dfp, _ffp -> [meta, image_tiles] }
        .join(BASICPY.out.profiles)

    ch_corrected = ch_computed.mix(ch_illumination.supplied)

    // Stitching. The cycle_number sort keeps images and profiles in matching order for Ashlar.
    // [meta, images, dfps, ffps], one entry per cycle in each list. size_tier is per sample, so it survives.
    ch_cycles_sorted = ch_corrected
        .map { meta, image_tiles, dfp, ffp ->
            [meta.subMap('id', 'size_tier'), [meta.cycle_number, image_tiles, dfp, ffp]]
        }
        .groupTuple(sort: { a, b -> a[0] <=> b[0] })
        .map { meta, cycles -> [meta] + cycles.collect { cycle -> cycle[1..-1] }.transpose() }

    // The profiles for QC, computed or supplied: dfp1 ffp1 dfp2 ffp2 ..., in cycle order.
    ch_profiles = ch_cycles_sorted.map { meta, _images, dfps, ffps -> [meta, [dfps, ffps].transpose().flatten()] }

    ch_cycles_sorted
        // flatten() turns a list of empty lists into [], which Ashlar reads as "no profiles".
        .multiMap { meta, images, dfps, ffps ->
            images: [meta, images]
            dfps: dfps.flatten()
            ffps: ffps.flatten()
        }
        .set { ch_ashlar }

    ASHLAR(ch_ashlar.images, ch_ashlar.dfps, ch_ashlar.ffps)

    // TMA dearray: one slide becomes N cores, each continuing as its own sample.
    // Runs before backsub so the unsubtracted image QC compares against is per core too.
    if (params.use_tma_dearray) {
        // Unless coreograph_args pins it, the downsample factor is chosen per slide by detecting
        // cores at each factor (no tiles written) and scoring them against the expected cores.
        def sweep_factors = [3, 4, 5, 6, 7]
        ch_to_dearray = ASHLAR.out.tif
        if (!params.coreograph_args) {
            // Each slide is dearrayed on its sheet's first dna channel; conf/modules.config reads it.
            // failOnMismatch: a slide whose meta no longer matches its sheet's stops the run instead of vanishing.
            ch_sweep = ASHLAR.out.tif
                .join(ch_markersheet.map { meta, sheet -> [meta.subMap('id', 'size_tier'), dearrayChannel(sheet.splitCsv(header: true))] }, failOnMismatch: true)
                .map { meta, image, dna -> [meta + [dearray_channel: dna], image] }
            COREOGRAPH_DETECT(ch_sweep.combine(channel.fromList(sweep_factors)))
            // size: releases each slide as soon as its own factors finish.
            COREOGRAPH_SELECT(COREOGRAPH_DETECT.out.results.groupTuple(size: sweep_factors.size()))
            ch_to_dearray = ch_sweep
                .join(COREOGRAPH_SELECT.out.selection)
                .map { meta, image, selection ->
                    def choice = new groovy.json.JsonSlurper().parse(selection)
                    if (choice.warning) {
                        log.warn("${meta.id}: ${choice.warning}")
                    }
                    // conf/modules.config reads downsample_factor and dearray_buffer to build COREOGRAPH's args.
                    [meta + [downsample_factor: choice.downsample_factor as Integer, dearray_buffer: choice.buffer], image]
                }
        }
        COREOGRAPH(ch_to_dearray)
        // Back to the slide's [id:] meta: the sweep adds dearray keys.
        ch_centroids = COREOGRAPH.out.centroids.map { meta, txt -> [meta.subMap('id'), txt] }

        // CORE_REGIONS input per slide: COREOGRAPH's outputs and its input share one meta, so join on it.
        ch_dearray_outputs = COREOGRAPH.out.centroids
            .join(ch_to_dearray)
            .join(COREOGRAPH.out.cores)
        if (!params.coreograph_args) {
            // Labels from the sweep at the chosen factor: key both sides on [slide id, k];
            // join drops the other factors' labels, which have no partner.
            ch_sweep_labels = COREOGRAPH_DETECT.out.labels
                .map { meta, mask, _centroids -> [[meta.subMap('id'), (mask.name =~ /_k(\d+)_coremask/)[0][1] as Integer], mask] }
            ch_core_regions = ch_dearray_outputs
                .map { meta, centroids, slide, cores -> [[meta.subMap('id'), meta.downsample_factor], meta, centroids, slide, cores] }
                .join(ch_sweep_labels)
                .map { _key, meta, centroids, slide, cores, labels -> [meta, labels, centroids, slide, cores] }
        }
        else {
            // conf/modules.config reads dearray_channel for the overlay; same default as Coreograph.
            ch_core_regions = COREOGRAPH.out.coremask
                .join(ch_dearray_outputs)
                .map { meta, labels, centroids, slide, cores ->
                    [meta + [dearray_channel: flagValue(params.coreograph_args, ['--channel']) ?: 0], labels, centroids, slide, cores]
                }
        }
        CORE_REGIONS(ch_core_regions)

        // The slide report's dearray files, keyed by the bare slide id: the core regions, and the sweep's when it ran.
        ch_dearray_qc = CORE_REGIONS.out.report.map { meta, png, json -> [meta.subMap('id'), [png, json]] }
        if (!params.coreograph_args) {
            // Both COREOGRAPH_SELECT outputs share its input meta, so a plain join.
            ch_sweep_qc = COREOGRAPH_SELECT.out.report
                .join(COREOGRAPH_SELECT.out.selection)
                .map { meta, tsv, png, json -> [meta.subMap('id'), [tsv, png, json]] }
            ch_dearray_qc = ch_dearray_qc
                .join(ch_sweep_qc)
                .map { meta, regions, sweep -> [meta, regions + sweep] }
        }

        // A clipped core loses edge cells, and the script's own warning only reaches .command.err.
        // subscribe: a side effect on its own branch of the channel, so the region join is not held up.
        CORE_REGIONS.out.report.subscribe { meta, _png, summary ->
            def clipped = new groovy.json.JsonSlurper().parse(summary).clipped
            if (clipped) {
                def ids = clipped.collect { n -> "${meta.id}_core${String.format('%03d', n as Integer)}" }.join(', ')
                log.warn(
                    "${meta.id}: cores ${ids} are clipped by their crop; cells at their edges are lost. " +
                    "See preprocessing/dearray/regions/${meta.id}_core_regions.png"
                )
            }
        }

        // Core id comes from the patched module's {slide}_core001 filename; strip both
        // .tif and .ome.tif (Coreograph 2.4.6), or ".ome" leaks into ids and zarr names.
        ch_dearrayed = COREOGRAPH.out.cores
            .transpose()
            .map { meta, core ->
                def core_id = core.name.replaceFirst(/(?i)\.(ome\.)?tiff?$/, '')
                // error(), not assert: asserts inside channel operators are swallowed.
                if (!(core_id ==~ /.+_core\d{3}/)) {
                    error(
                        "Core filename ${core.name} does not match the expected {slide}_core000 " +
                        "pattern. The Coreograph module patch performs that rename; if the patch " +
                        "was lost during an `nf-core modules update`, this is what it looks like."
                    )
                }
                // A core is sized by the core tier, not its slide's; the slide's is kept for unmeasured processes.
                [meta + [id: core_id, slide: meta.id, size_tier: 'core', slide_size_tier: meta.size_tier], core]
            }

        // Each core inherits its slide's sheet, re-keyed to core meta. combine(by: 0), not
        // join(), since join keeps only the first core per slide.
        ch_dearrayed_markers = ch_dearrayed
            .map { meta, _core -> [[id: meta.slide], meta] }
            .combine(ch_markersheet.map { meta, sheet -> [meta.subMap('id'), sheet] }, by: 0)
            .map { _slide, core_meta, sheet -> [core_meta, sheet] }

        // transpose: one [slide meta, region] per core. Re-keyed to the core's meta by core id,
        // which the region file name carries; failOnMismatch stops a core without a region.
        ch_regions = CORE_REGIONS.out.regions
            .transpose()
            .map { _slide, region -> [region.name.replaceFirst(/_region\.json$/, ''), region] }
            .join(ch_dearrayed.map { meta, _core -> [meta.id, meta] }, failOnMismatch: true)
            .map { _id, region, meta -> [meta, region] }
    }
    else {
        ch_dearrayed = ASHLAR.out.tif
        ch_dearrayed_markers = ch_markersheet
        ch_regions = channel.empty()
        ch_centroids = channel.empty()
        ch_dearray_qc = channel.empty()
    }

    // Background subtraction. The sheet is passed as written; backsub keeps unknown columns.
    if (params.use_backsub) {
        // 1:1 by construction; failOnMismatch: a sample whose sheet meta differs stops the run instead of vanishing.
        ch_dearrayed
            .join(ch_dearrayed_markers, failOnMismatch: true)
            .multiMap { meta, image, markers ->
                image: [meta, image]
                markers: [meta, markers]
            }
            .set { ch_backsub }

        BACKSUB(ch_backsub.image, ch_backsub.markers)
        ch_images = BACKSUB.out.backsub_tif

        // backsub drops removed channels and renumbers the rest, so downstream must use its sheet.
        ch_effective_markers = BACKSUB.out.markerout
    }
    else {
        ch_images = ch_dearrayed
        ch_effective_markers = ch_dearrayed_markers
    }

    // Versions go to the `versions` topic and are collected in workflows/histo.nf.

    // Pre-subtraction image for QC, keyed like the images QC reads. Empty without backsub.
    ch_unsubtracted = params.use_backsub
        ? ch_dearrayed
        : channel.empty()

    emit:
    images       = ch_images          // channel: [ val(meta), path(image) ] one per sample, or one per TMA core
    markers      = ch_effective_markers  // channel: [ val(meta), path(csv) ] the channels each image actually has
    unsubtracted = ch_unsubtracted    // channel: [ val(meta), path(tif) ] Ashlar's output, pre-subtraction
    registration_qc = ASHLAR.out.qc   // channel: [ val(meta), path(dir) ] Ashlar QC, one per Ashlar task
    regions      = ch_regions         // channel: [ val(meta), path(json) ] one per TMA core, keyed like images; empty otherwise
    stitched     = ASHLAR.out.tif     // channel: [ val(meta), path(tif) ] the slide, before dearray and backsub
    centroids    = ch_centroids       // channel: [ val(meta), path(txt) ] Coreograph's, one per slide; empty without dearray
    sheets       = ch_dearrayed_markers  // channel: [ val(meta), path(csv) ] the sheet as written, keyed like images
    illumination = ch_profiles        // channel: [ val(meta), [ path, ... ] ] BaSiC dfp1 ffp1 dfp2 ..., one per Ashlar task
    dearray_qc   = ch_dearray_qc      // channel: [ val(meta), [ path, ... ] ] the slide's core regions and sweep files; empty without dearray
}
