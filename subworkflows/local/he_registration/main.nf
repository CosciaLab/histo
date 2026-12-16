// H&E track: convert, QC, place on the slide, crop per core, register, QC, warp onto the N× mIF
// grid. Runs beside the mIF track; workflows/histo.nf adds the warped H&E to each store before QC.
// Every core (or whole slide) gets a warped H&E: a registration that does not finish falls back to placement.

include { BFTOOLS_SHOWINF    } from '../../../modules/nf-core/bftools/showinf/main'
include { BIOFORMATS2RAW     } from '../../../modules/nf-core/bioformats2raw/main'
include { RAW2OMETIFF        } from '../../../modules/nf-core/raw2ometiff/main'
include { HE_DESCRIBE        } from '../../../modules/local/he_describe'
include { HE_QC              } from '../../../modules/local/he_qc'
include { HE_PLACE           } from '../../../modules/local/he_place'
include { HE_CROP            } from '../../../modules/local/he_crop'
include { HE_REGISTER        } from '../../../modules/local/he_register'
include { HE_REGISTRATION_QC } from '../../../modules/local/he_registration_qc'
include { HE_WARP            } from '../../../modules/local/he_warp'
include { lastDnaChannel     } from '../utils_nfcore_histo_pipeline'

workflow HE_REGISTRATION {
    take:
    ch_he          // channel: [ val(meta), path(he) ] one H&E per sample (slide); meta.id is the sample
    ch_stitched    // channel: [ val(meta), path(tif) ] the stitched slide, before dearray and backsub
    ch_markersheet // channel: [ val(meta), path(csv) ] the sample's marker sheet as written (indexes the stitched slide)
    ch_centroids   // channel: [ val(meta), path(txt) ] Coreograph's per slide; empty without dearray
    ch_images      // channel: [ val(meta), path(tif) ] what becomes each store: one per sample, or per TMA core
    ch_markers     // channel: [ val(meta), path(csv) ] each image's own sheet (backsub drops and renumbers)
    mif_um         // value: mIF pixel size, µm
    margin_um      // value: H&E margin around each core, µm

    main:

    def ch_versions = channel.empty()

    // Convert. Versions of the nf-core modules go to the `versions` topic.
    BFTOOLS_SHOWINF(ch_he)
    BIOFORMATS2RAW(ch_he)
    RAW2OMETIFF(BIOFORMATS2RAW.out.omezarr)

    // [meta, ome_tif] join [meta, xml.gz] -> [meta, ome_tif, xml.gz]
    HE_DESCRIBE(RAW2OMETIFF.out.ometiff.join(BFTOOLS_SHOWINF.out.xml))
    ch_versions = ch_versions.mix(HE_DESCRIBE.out.versions)

    HE_QC(HE_DESCRIBE.out.frame)
    ch_versions = ch_versions.mix(HE_QC.out.versions)

    // Per slide, keyed by id (all [id:] maps here): [id, he_tif, he_frame]
    def ch_frame = HE_DESCRIBE.out.frame.map { meta, tif, frame -> [meta.id, tif, frame] }

    // Place: the whole stitched slide on the whole H&E. The sheet as written indexes the stitched
    // slide; backsub's sheet would not.
    // [id, slide_tif] join [id, dna_index] join [id, he_tif, he_frame]
    def ch_place = ch_stitched
        .map { meta, tif -> [meta.id, tif] }
        .join(ch_markersheet.map { meta, csv -> [meta.id, lastDnaChannel(csv.splitCsv(header: true))] })
        .join(ch_frame)
        .map { id, slide, dna, he, frame -> [[id: id], slide, dna, mif_um, he, frame] }
    HE_PLACE(ch_place)
    ch_versions = ch_versions.mix(HE_PLACE.out.versions)

    // Per slide: [id, slide_tif, centroids_or_[]]. A TMA must have its centroids, so a plain join;
    // without dearray the image is the slide itself and there are none.
    def ch_slide = params.use_tma_dearray
        ? ch_stitched.map { meta, tif -> [meta.id, tif] }.join(ch_centroids.map { meta, txt -> [meta.id, txt] })
        : ch_stitched.map { meta, tif -> [meta.id, tif, []] }

    // [id, slide_tif, centroids, placement_json, he_tif, he_frame]
    def ch_slide_context = ch_slide
        .join(HE_PLACE.out.placement.map { meta, json, _jpg -> [meta.id, json] })
        .join(ch_frame)

    // Per image (core, or the whole slide): its slide's context. combine(by: 0), not join(), since
    // join keeps only the first core per slide.
    // [slide, meta, image] combine [slide, ...context] -> [meta, image, slide_tif, centroids, placement, he_tif, he_frame]
    def ch_core_context = ch_images
        .map { meta, image -> [meta.slide ?: meta.id, meta, image] }
        .combine(ch_slide_context, by: 0)
        .map { _slide, meta, image, slide_tif, centroids, placement, he, frame -> [meta, image, slide_tif, centroids, placement, he, frame] }

    HE_CROP(
        ch_core_context.map { meta, image, slide_tif, centroids, placement, he, frame ->
            [meta, image, slide_tif, mif_um, centroids, placement, he, frame, margin_um]
        }
    )
    ch_versions = ch_versions.mix(HE_CROP.out.versions)

    // The per-core image's DNA index comes from its own sheet: after backsub, channels move.
    // [id, meta, image, he_frame] join [id, dna] join [id, he_crop, crop_json]
    def ch_registration_input = ch_core_context
        .map { meta, image, _slide_tif, _centroids, _placement, _he, frame -> [meta.id, meta, image, frame] }
        .join(ch_markers.map { meta, csv -> [meta.id, lastDnaChannel(csv.splitCsv(header: true))] })
        .join(HE_CROP.out.crop.map { meta, crop, json -> [meta.id, crop, json] })

    HE_REGISTER(
        ch_registration_input.map { _id, meta, image, _frame, dna, crop, json ->
            [meta, image, dna, mif_um, crop, json]
        }
    )
    ch_versions = ch_versions.mix(HE_REGISTER.out.versions)

    // Only cores whose registration task finished; one that did not finish has nothing to QC.
    // [id, meta, image, frame, dna, crop, json] join [id, registration]
    HE_REGISTRATION_QC(
        ch_registration_input
            .join(HE_REGISTER.out.registration.map { meta, dir -> [meta.id, dir] })
            .map { _id, meta, image, _frame, dna, crop, _json, registration -> [meta, registration, image, dna, mif_um, crop] }
    )
    ch_versions = ch_versions.mix(HE_REGISTRATION_QC.out.versions)

    // HE_REGISTER is ignored after a third kill (two retries) or any other failure, with a warning, and then
    // emits nothing for that core.
    // join(remainder: true) still emits such a core, with null in place of the missing
    // registration, once HE_REGISTER has finished for every core; [] tells HE_WARP to use placement.
    // [id, meta, image, frame, dna, crop, json] join [id, registration] -> [..., registration or null]
    HE_WARP(
        ch_registration_input
            .join(HE_REGISTER.out.registration.map { meta, dir -> [meta.id, dir] }, remainder: true)
            // Indexed, not destructured: a remainder row from the right side alone would be [id, null, dir].
            .filter { row -> row[1] != null }
            .map { row ->
                def (meta, image, frame, crop, json) = [row[1], row[2], row[3], row[5], row[6]]
                [meta, image, mif_um, crop, frame, json, row[7] ?: []]
            }
    )
    ch_versions = ch_versions.mix(HE_WARP.out.versions)

    // QC per core: the slide's GrandQC, its own registration QC ([] when it did not finish, via remainder as
    // above), the warp summary and the slide's placement (json and picture).
    // [id, meta, he_warp_json] join [id, reg_qc] -> [slide, meta, he_warp_json, reg_qc or []]
    def ch_he_qc_by_slide = HE_QC.out.qc.map { meta, dir -> [meta.id, dir] }
    def ch_placement_by_slide = HE_PLACE.out.placement.map { meta, json, jpg -> [meta.id, json, jpg] }
    def ch_qc = HE_WARP.out.json
        .map { meta, json -> [meta.id, meta, json] }
        .join(HE_REGISTRATION_QC.out.qc.map { meta, dir -> [meta.id, dir] }, remainder: true)
        .filter { row -> row[1] != null }
        .map { row -> [row[1].slide ?: row[1].id, row[1], row[2], row[3] ?: []] }
        // combine(by: 0): one slide row reaches every core of that slide.
        .combine(ch_he_qc_by_slide, by: 0)
        .combine(ch_placement_by_slide, by: 0)
        .map { _slide, meta, warp_json, reg_qc, he_qc, placement, placement_jpg -> [meta, he_qc, reg_qc, warp_json, placement, placement_jpg] }

    // Per slide, for the TMA slide report: GrandQC and the placement picture. One row each side, so a plain join.
    def ch_slide_qc = ch_he_qc_by_slide
        .join(HE_PLACE.out.placement.map { meta, _json, jpg -> [meta.id, jpg] })
        .map { id, he_qc, jpg -> [[id: id], [he_qc, jpg]] }

    emit:
    warped   = HE_WARP.out.zarr // channel: [ val(meta), path(zarr) ] image `he`, one per store; meta as ch_images
    qc       = ch_qc            // channel: [ val(meta), path(he_qc), path(registration_qc) or [], path(he_warp.json), path(placement.json), path(placement.jpg) ]
    slide_qc = ch_slide_qc      // channel: [ val(meta), [ path(he_qc), path(placement.jpg) ] ] one per slide, meta [id: slide]
    versions = ch_versions      // channel: [ path(versions.yml) ]
}
