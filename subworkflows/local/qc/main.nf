// QC: fast metrics, slow images and an HTML report, split so a slow or failed image step
// does not cost the metrics. The metrics JSON is the machine-readable contract.

include { QC_METRICS } from '../../../modules/local/qc_metrics'
include { QC_IMAGES  } from '../../../modules/local/qc_images'
include { QC_REPORT  } from '../../../modules/local/qc_report'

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

workflow QC {
    take:
    ch_sdata         // channel: [ val(meta), path(sdata) ]
    ch_markers       // channel: [ val(meta), path(csv) ], or an empty channel
    ch_unsubtracted  // channel: [ val(meta), path(tif) ], or an empty channel
    ch_registration  // channel: [ val(meta), path(dir) ] Ashlar QC keyed by Ashlar's meta.id, or empty
    ch_he            // channel: [ val(meta), [ path, ... ] ] each store's H&E QC files, keyed by meta.id, or empty
    ch_sheets        // channel: [ val(meta), path(csv) ] each store's marker sheet as written, keyed by meta.id, or empty
    ch_regions       // channel: [ val(meta), path(json) ] each TMA core's region, keyed by meta.id, or empty
    ch_projection    // channel: [ val(meta), [ path(png), path(json) ] ] PROJECT_CHANNELS' preview, keyed by meta.id, or empty
    ch_basic         // channel: [ val(meta), [ path, ... ] ] BaSiC dfp1 ffp1 dfp2 ..., keyed by Ashlar's meta.id, or empty
    methods          // list: segmentation methods that ran; QC runs once per sample and method
    comparison       // boolean: COMPARE_SEGMENTATIONS ran, so each report links its page

    main:

    def ch_versions = channel.empty()

    // remainder: true keeps stores without a pre-subtraction image (no backsub) or marker
    // sheet (pre-stitched input); the missing side becomes [], meaning no flag in the module.
    def ch_sample_input = ch_sdata
        .join(ch_unsubtracted, remainder: true)
        .join(ch_markers, remainder: true)
        // Indexed, not destructured: a marker sheet with no store (upstream failure) is only [meta, null, csv].
        .filter { row -> row[1] != null }
        .map { meta, sdata, tif, markers -> [meta, sdata, tif ?: [], markers ?: []] }

    // Every optional input is matched once per sample, before the fan-out to methods: join pairs
    // only the first item per key. Ashlar and BaSiC run per sample, or per slide before dearraying;
    // a TMA core's id is never its slide's, so those go to MERGE_REPORT instead.
    def ch_sample_meta = ch_sample_input.map { meta, _sdata, _tif, _markers -> meta }
    def ch_sample_registration = optionalById(ch_sample_meta, ch_registration)
    def ch_sample_basic = optionalById(ch_sample_meta, ch_basic)
    // Per store (sample, or TMA core); [] when the option that makes them is off.
    def ch_sample_he = optionalById(ch_sample_meta, ch_he)
    def ch_sample_sheet = optionalById(ch_sample_meta, ch_sheets)
    def ch_sample_region = optionalById(ch_sample_meta, ch_regions)
    def ch_sample_projection = optionalById(ch_sample_meta, ch_projection)

    // Same meta object on every side, so plain joins; each has one row per sample.
    // [meta, sdata, tif, markers, sheet, region, he, projection]
    def ch_sample_all = ch_sample_input
        .join(ch_sample_sheet)
        .join(ch_sample_region)
        .join(ch_sample_he)
        .join(ch_sample_projection)
    // [meta, registration_dir, he, basic]
    def ch_sample_report = ch_sample_registration
        .join(ch_sample_he)
        .join(ch_sample_basic)

    // One row per sample and method; meta.table names the table the QC scripts read.
    // toString(): a GString key never equals a String one, which would break the joins below.
    // Both fan-outs add the same keys, or the join before QC_REPORT finds no match.
    def ch_qc_input = ch_sample_all.flatMap { row ->
        methods.collect { method -> [row[0] + [method: method, table: "${method}_table".toString(), comparison: comparison]] + row.tail() }
    }
    def ch_registration_input = ch_sample_report.flatMap { row ->
        methods.collect { method -> [row[0] + [method: method, table: "${method}_table".toString(), comparison: comparison]] + row.tail() }
    }

    // The metrics carry the H&E numbers too, so MERGE_REPORT gets them with each core's metrics.
    QC_METRICS(
        ch_qc_input.map { meta, sdata, tif, markers, sheet, region, he, _projection -> [meta, sdata, tif, markers, sheet, region, he] }
    )
    ch_versions = ch_versions.mix(QC_METRICS.out.versions)

    if (params.use_qc_images) {
        // The projection is what Cellpose segmented; another method's report must not show it.
        QC_IMAGES(
            ch_qc_input.map { meta, sdata, tif, markers, sheet, _region, _he, projection ->
                [meta, sdata, markers, tif, sheet, meta.method == 'cellpose' ? projection : []]
            }
        )
        ch_versions = ch_versions.mix(QC_IMAGES.out.versions)
        ch_report_input = QC_METRICS.out.metrics.join(QC_IMAGES.out.images)
    }
    else {
        ch_report_input = QC_METRICS.out.metrics.map { meta, metrics -> [meta, metrics, []] }
    }

    // Same meta on both sides, so a plain join; every row has a registration, H&E and BaSiC entry ([] if none).
    ch_report_input = ch_report_input.join(ch_registration_input)

    QC_REPORT(ch_report_input)
    ch_versions = ch_versions.mix(QC_REPORT.out.versions)

    emit:
    metrics  = QC_METRICS.out.metrics  // channel: [ val(meta), path(json) ] the machine-readable contract
    report   = QC_REPORT.out.report    // channel: [ val(meta), path(html) ]
    versions = ch_versions             // channel: [ path(versions.yml) ]
}
