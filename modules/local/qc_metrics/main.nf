process QC_METRICS {
    label "process_low"
    tag "${meta.sample}:${meta.method}"

    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container
?         'https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/70/707825bb6afa202806406063665a361b2a4a2fc6d6f802132359407408826ffe/data'
:         'community.wave.seqera.io/library/python_sopa:54a97bc5a187152d' }"

    input:
    // Every input after sdata_path is optional; pass [] to omit. sheet is the marker sheet as
    // written, before backsub dropped channels; staged apart since it may share the markers' name.
    // he lists the store's H&E QC (he_qc/, registration_qc/, he_warp.json, placement.*), staged into he/.
    tuple val(meta), path(sdata_path), path(unsubtracted), path(markers), path(sheet, stageAs: "sheet/*"), path(region), path(he, stageAs: "he/*")

    output:
    tuple val(meta), path("${meta.sample}_${meta.method}_qc.json"), emit: metrics
    path "versions.yml"                                           , emit: versions

    script:
    // meta.table is the method's table, set per method in subworkflows/local/qc.
    def args = task.ext.args ?: ""
    def before = unsubtracted ? "--before-image ${unsubtracted}" : ""
    def markers_flag = markers ? "--markers ${markers}" : ""
    def original = sheet ? "--original-markers ${sheet}" : ""
    def region_flag = region ? "--region ${region}" : ""
    def he_dir = he ? "--he he" : ""
    """
    qc_metrics.py \\
        --sdata ${sdata_path} \\
        --table ${meta.table} \\
        --out ${meta.sample}_${meta.method}_qc.json \\
        ${markers_flag} \\
        ${before} \\
        ${original} \\
        ${region_flag} \\
        ${he_dir} \\
        ${args}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python --version | sed 's/Python //')
        numpy: \$(python -c "import numpy; print(numpy.__version__)")
        zarr: \$(python -c "import zarr; print(zarr.__version__)")
    END_VERSIONS
    """

    stub:
    """
    echo '{"sample": "${meta.sample}", "table": "${meta.table}", "stub": true}' > ${meta.sample}_${meta.method}_qc.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: stub
        numpy: stub
        zarr: stub
    END_VERSIONS
    """
}
