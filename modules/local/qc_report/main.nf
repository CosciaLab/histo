process QC_REPORT {
    // bin/qc_report.py needs numpy and PIL (both in python_sopa) to re-encode images as JPEG.
    label "process_single"
    tag "${meta.sample}:${meta.method}"

    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container
?         'https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/70/707825bb6afa202806406063665a361b2a4a2fc6d6f802132359407408826ffe/data'
:         'community.wave.seqera.io/library/python_sopa:54a97bc5a187152d' }"

    input:
    // image_dir, registration_dir, he and basic are optional ([] when absent). he lists the store's H&E QC
    // (he_qc/, registration_qc/, he_warp.json, placement.*), staged into he/. basic is the BaSiC
    // profiles, dfp1 ffp1 dfp2 ...; one numbered directory each, as supplied profiles may share a name.
    tuple val(meta), path(metrics), path(image_dir), path(registration_dir), path(he, stageAs: "he/*"), path(basic, stageAs: "basic/??/*")

    output:
    tuple val(meta), path("${meta.sample}_${meta.method}_qc_report.html"), emit: report
    path "versions.yml"                                                  , emit: versions

    script:
    def args = task.ext.args ?: ""
    def images = image_dir ? "--images ${image_dir}/qc_images.json" : ""
    def registration = registration_dir ? "--registration ${registration_dir}" : ""
    def he_dir = he ? "--he he" : ""
    def profiles = basic ? "--basic ${basic}" : ""
    """
    qc_report.py \\
        --metrics ${metrics} \\
        --out ${meta.sample}_${meta.method}_qc_report.html \\
        ${images} \\
        ${registration} \\
        ${he_dir} \\
        ${profiles} \\
        ${args}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python --version | sed 's/Python //')
    END_VERSIONS
    """

    stub:
    """
    touch ${meta.sample}_${meta.method}_qc_report.html

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: stub
    END_VERSIONS
    """
}
