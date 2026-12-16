/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    IMPORT MODULES / SUBWORKFLOWS / FUNCTIONS
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/
include { paramsSummaryMap        } from 'plugin/nf-schema'
include { softwareVersionsToYAML  } from '../subworkflows/nf-core/utils_nfcore_pipeline'

include { PREPROCESS_IMAGES       } from '../subworkflows/local/preprocess_images'
include { TO_SPATIALDATA          } from '../modules/local/to_spatialdata'
include { MAKE_IMAGE_PATCHES      } from '../modules/local/make_image_patches'
include { TISSUE_SEGMENTATION     } from '../modules/local/tissue_segmentation'
include { MERGE_SPATIALDATA       } from '../modules/local/merge_spatialdata'
include { MERGE_REPORT       } from '../modules/local/merge_report'
include { SET_CHANNEL_NAMES       } from '../modules/local/set_channel_names'
include { SET_CORE_REGION         } from '../modules/local/set_core_region'
include { PROJECT_CHANNELS        } from '../modules/local/project_channels'
include { PUBLISH_SPATIALDATA     } from '../modules/local/publish_spatialdata'
include { SEGMENTATION            } from '../subworkflows/local/segmentation'
include { LEARNED_FEATURES        } from '../subworkflows/local/learned_features'
include { QC                      } from '../subworkflows/local/qc'
include { COMPARE_SEGMENTATIONS   } from '../modules/local/compare_segmentations'
include { HE_REGISTRATION         } from '../subworkflows/local/he_registration'
include { ADD_HE                  } from '../modules/local/add_he'


include { argsCLI; featureSpecs; pixelSize; segmentationSpecs } from '../modules/local/utils'
include { optionalById } from '../subworkflows/local/utils_nfcore_histo_pipeline'
/*
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    RUN MAIN WORKFLOW
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
*/

// Adds per-sample keys after stitching. Images and marker sheets must both use it, as they join on meta.
// Top-level def because Nextflow 26 does not resolve a local closure called inside a map closure.
def addSampleKeys(meta) {
    return meta + [
        sample: meta.id,
        sdata_dir: "${meta.id}.zarr",
    ]
}

workflow HISTO {
    take:
    ch_samplesheet // channel: samplesheet read in from --input
    ch_markersheet // channel: [ val(meta), path(csv) ] one marker sheet per sample
    ch_he          // channel: [ val(meta), path(he) ] one H&E per sample with use_he, else empty
    outdir

    main:

    def ch_versions = channel.empty()

    if (params.use_preprocessing) {
        PREPROCESS_IMAGES(ch_samplesheet, ch_markersheet)

        ch_input_spatialdata = PREPROCESS_IMAGES.out.images.map { meta, image ->
            [addSampleKeys(meta), image, []]
        }
        ch_markers = PREPROCESS_IMAGES.out.markers.map { meta, markers ->
            [addSampleKeys(meta), markers]
        }
    }
    else {
        ch_input_spatialdata = ch_samplesheet.map { meta -> [meta, meta.data_dir, []] }

        // Pre-stitched images are assumed to carry their own channel names.
        ch_markers = channel.empty()
    }

    // preprocessing_only stops at the stitched images already published under preprocessing/.
    if (!params.preprocessing_only) {
        (ch_spatialdata, versions) = TO_SPATIALDATA(ch_input_spatialdata)
        ch_versions = ch_versions.mix(versions)

        // Ashlar output has only Channel:0:N names; rename from the marker sheet. Must precede
        // AGGREGATE (feature column names) and segmentation (cellpose_channels by marker name).
        if (params.use_preprocessing) {
            SET_CHANNEL_NAMES(ch_spatialdata.join(ch_markers))
            ch_named = SET_CHANNEL_NAMES.out.sdata
            ch_versions = ch_versions.mix(SET_CHANNEL_NAMES.out.versions)
        }
        else {
            ch_named = ch_spatialdata
        }

        if (params.use_tissue_segmentation) {
            (ch_tissue_seg, versions) = TISSUE_SEGMENTATION(ch_named, argsCLI("tissue_segmentation"))
            ch_versions = ch_versions.mix(versions)
        }
        else {
            ch_tissue_seg = ch_named
        }

        // After tissue segmentation, whose sopa tissue() overwrites region_of_interest; before
        // projection and patching, which only cover the region.
        if (params.use_tma_dearray) {
            // Joined on core id (meta.id): a full-meta join silently drops a core whose meta gained a key.
            ch_regions = PREPROCESS_IMAGES.out.regions.map { meta, region -> [meta.id, region] }
            ch_with_region = ch_tissue_seg
                .map { meta, sdata -> [meta.id, meta, sdata] }
                .join(ch_regions, failOnMismatch: true)
                .map { _id, meta, sdata, region -> [meta, sdata, region] }
            SET_CORE_REGION(ch_with_region)
            ch_cored = SET_CORE_REGION.out.sdata
            ch_versions = ch_versions.mix(SET_CORE_REGION.out.versions)
        }
        else {
            ch_cored = ch_tissue_seg
        }

        // Projection runs after tissue segmentation, which must see a single image element.
        // It adds <image>_projected beside the full image; only Cellpose specs read it.
        if (params.use_projection) {
            PROJECT_CHANNELS(ch_cored.join(ch_markers))
            ch_to_patch = PROJECT_CHANNELS.out.sdata
            ch_versions = ch_versions.mix(PROJECT_CHANNELS.out.versions)
        }
        else {
            ch_to_patch = ch_cored
        }

        // One patch grid per sample, shared by every segmentation.
        (ch_image_patches, versions) = MAKE_IMAGE_PATCHES(ch_to_patch, argsCLI("image_patches"))
        ch_versions = ch_versions.mix(versions)

        // One spec per method x target, built once from params (modules/local/utils.nf).
        def specs = segmentationSpecs(params)
        SEGMENTATION(ch_image_patches, ch_markers, specs)
        ch_segmented = SEGMENTATION.out.sdata
        ch_versions = ch_versions.mix(SEGMENTATION.out.versions)

        // Learned features are written after segmentation and before QC, which reads the store.
        def feature_specs = featureSpecs(params)
        if (feature_specs) {
            LEARNED_FEATURES(ch_segmented, ch_markers, feature_specs, specs*.method.unique())
            ch_featured = LEARNED_FEATURES.out.sdata
            ch_versions = ch_versions.mix(LEARNED_FEATURES.out.versions)
        }
        else {
            ch_featured = ch_segmented
        }

        // The H&E track needs only preprocessing's outputs, so it runs beside segmentation; the
        // two meet here, before QC. use_he requires use_preprocessing (validateParams).
        if (params.use_he) {
            HE_REGISTRATION(
                ch_he,
                PREPROCESS_IMAGES.out.stitched,
                ch_markersheet,
                PREPROCESS_IMAGES.out.centroids,
                PREPROCESS_IMAGES.out.images,
                PREPROCESS_IMAGES.out.markers,
                pixelSize(params),
                params.he_margin_um,
            )
            ch_versions = ch_versions.mix(HE_REGISTRATION.out.versions)

            // Each store with its warped H&E, matched on meta.id (sample, or TMA core).
            // [id, meta, sdata] join [id, zarr] -> [meta, sdata, zarr]. remainder: true, so a store
            // without an H&E stops the run instead of silently dropping out of QC and publishing.
            def ch_store_he = ch_featured
                .map { meta, sdata -> [meta.id, meta, sdata] }
                .join(HE_REGISTRATION.out.warped.map { meta, zarr -> [meta.id, zarr] }, remainder: true)
                // Indexed, not destructured: a remainder row with no store is only [id, null, zarr].
                .filter { row -> row[1] != null }
                .map { row ->
                    if (row[3] == null) {
                        error("${row[0]}: no warped H&E for this store; every store gets one with use_he.")
                    }
                    [row[1], row[2], row[3]]
                }
            ADD_HE(ch_store_he)
            ch_versions = ch_versions.mix(ADD_HE.out.versions)
            // From here on, readers take the store after ADD_HE wrote into it.
            ch_final = ADD_HE.out.sdata
        }
        else {
            ch_final = ch_featured
        }

        // Ashlar's QC directory, keyed by its own meta.id (sample, or slide on a TMA).
        def ch_registration_qc = params.use_preprocessing
            ? PREPROCESS_IMAGES.out.registration_qc
            : channel.empty()

        // Each store's H&E QC as one file list, which QC stages into he/; no registration_qc when HE_REGISTER did not finish.
        def ch_he_qc = params.use_he
            ? HE_REGISTRATION.out.qc.map { meta, he_qc, reg_qc, warp, placement, placement_jpg ->
                [meta, reg_qc ? [he_qc, reg_qc, warp, placement, placement_jpg] : [he_qc, warp, placement, placement_jpg]]
            }
            : channel.empty()

        // QC needs the aggregated tables. Nothing writes to the store after the last write,
        // so QC and the merge can read it concurrently.
        if (params.use_qc) {
            // Same sample keys as the stores, or QC's join on meta misses and drops the before-image.
            def ch_unsubtracted = params.use_preprocessing
                ? PREPROCESS_IMAGES.out.unsubtracted.map { meta, tif -> [addSampleKeys(meta), tif] }
                : channel.empty()

            // A second opinion when both methods segmented cells; reads the written store beside QC.
            // From the specs, so it follows segmentationTargets' truthiness (a bare flag is "true").
            def cell_methods = specs.findAll { spec -> spec.target == 'cells' }*.method as Set
            def compare = cell_methods == ['cellpose', 'instanseg'] as Set

            // The sheet as written (pairs the unsubtracted image's channels by name) and each core's region.
            def ch_qc_sheets = params.use_preprocessing
                ? PREPROCESS_IMAGES.out.sheets.map { meta, sheet -> [addSampleKeys(meta), sheet] }
                : channel.empty()
            def ch_qc_regions = params.use_preprocessing
                ? PREPROCESS_IMAGES.out.regions.map { meta, region -> [addSampleKeys(meta), region] }
                : channel.empty()
            def ch_projection = params.use_projection
                ? PROJECT_CHANNELS.out.preview
                : channel.empty()
            // Per Ashlar task, so only a whole-slide sample matches; a TMA's go to MERGE_REPORT.
            def ch_basic = params.use_preprocessing
                ? PREPROCESS_IMAGES.out.illumination
                : channel.empty()

            QC(
                ch_final,
                ch_markers,
                ch_unsubtracted,
                ch_registration_qc,
                ch_he_qc,
                ch_qc_sheets,
                ch_qc_regions,
                ch_projection,
                ch_basic,
                specs*.method.unique(),
                compare,
            )
            ch_versions = ch_versions.mix(QC.out.versions)

            if (compare) {
                COMPARE_SEGMENTATIONS(ch_final)
                ch_versions = ch_versions.mix(COMPARE_SEGMENTATIONS.out.versions)
            }
        }

        // TMA cores are merged last so each core is segmented and QCed on its own.
        // `sample` is set because downstream processes tag on meta.sample; size_tier sizes the merge by the slide.
        if (params.use_tma_dearray) {
            ch_cores_by_slide = ch_final
                .map { meta, sdata -> [[id: meta.slide, sample: meta.slide, size_tier: meta.slide_size_tier], sdata] }
                .groupTuple()

            MERGE_SPATIALDATA(ch_cores_by_slide)
            ch_versions = ch_versions.mix(MERGE_SPATIALDATA.out.versions)

            // Only the merged store is published; it already contains every core's elements.
            ch_publish = MERGE_SPATIALDATA.out.merged

            // One slide-level QC page per method from the per-core metrics, grouped by slide as the merge is.
            if (params.use_qc) {
                // Grouped per slide first, so each slide-level input joins once; join pairs only the
                // first item per key. Then one row per slide and method.
                def ch_slide_grouped = QC.out.metrics
                    .map { meta, metrics -> [[id: meta.slide], meta.method, metrics] }
                    .groupTuple()
                def ch_slide_meta = ch_slide_grouped.map { row -> row[0] }

                // The slide's dearray and H&E files as one list. groupTuple without size waits for
                // both sources to finish; acceptable, as MERGE_REPORT waits for every core anyway.
                def ch_slide_files = PREPROCESS_IMAGES.out.dearray_qc
                    .mix(params.use_he ? HE_REGISTRATION.out.slide_qc : channel.empty())
                    .groupTuple()
                    // Sorted by name: mix() order varies between runs and would break -resume.
                    .map { meta, lists -> [meta, lists.flatten().sort(false) { f -> f.name }] }

                // Ashlar QC, BaSiC profiles and slide files, each [] when the slide has none.
                ch_slide_metrics = ch_slide_grouped
                    .join(optionalById(ch_slide_meta, ch_registration_qc))
                    .join(optionalById(ch_slide_meta, PREPROCESS_IMAGES.out.illumination))
                    .join(optionalById(ch_slide_meta, ch_slide_files))
                    .flatMap { meta, methods, metrics, dir, basic, files ->
                        [methods, metrics].transpose()
                            .groupBy { pair -> pair[0] }
                            // Sorted by name, so -resume does not depend on the order cores finished.
                            .collect { method, pairs -> [[id: meta.id, sample: meta.id, method: method], pairs*.get(1).sort(false) { m -> m.name }, dir, basic, files] }
                    }

                MERGE_REPORT(ch_slide_metrics)
                ch_versions = ch_versions.mix(MERGE_REPORT.out.versions)
            }
        }
        else {
            ch_publish = ch_final
        }

        PUBLISH_SPATIALDATA(ch_publish)
    }

    //
    // Collate and save software versions
    //
    def topic_versions = channel.topic("versions")
        .distinct()
        .branch { entry ->
            versions_file: entry instanceof Path
            versions_tuple: true
        }

    def topic_versions_string = topic_versions.versions_tuple
        .map { process, tool, version ->
            [ process[process.lastIndexOf(':')+1..-1], "  ${tool}: ${version}" ]
        }
        .groupTuple(by:0)
        .map { process, tool_versions ->
            tool_versions.unique().sort()
            "${process}:\n${tool_versions.join('\n')}"
        }

    def ch_collated_versions = softwareVersionsToYAML(ch_versions.mix(topic_versions.versions_file))
        .mix(topic_versions_string)
        .collectFile(
            storeDir: "${outdir}/pipeline_info",
            name: 'histo_software_versions.yml',
            sort: true,
            newLine: true
        )
    emit:
    versions       = ch_versions                 // channel: [ path(versions.yml) ]
}
