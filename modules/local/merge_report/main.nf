process MERGE_REPORT {
    // Slide-level page from the per-core QC_METRICS JSON and the slide's own QC files; it measures nothing itself.
    label 'process_single'
    tag "${meta.sample}:${meta.method}"

    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container
?         'https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/70/707825bb6afa202806406063665a361b2a4a2fc6d6f802132359407408826ffe/data'
:         'community.wave.seqera.io/library/python_sopa:54a97bc5a187152d' }"

    input:
    // meta is the slide and method; core_metrics holds every core of it. The rest is optional ([]):
    // basic as in QC_REPORT; slide_files are the slide's dearray and H&E files, read from slide/.
    tuple val(meta), path(core_metrics), path(registration_dir), path(basic, stageAs: "basic/??/*"), path(slide_files, stageAs: "slide/*")

    output:
    tuple val(meta), path("${meta.sample}_${meta.method}_slide_report.html"), emit: report
    path "versions.yml"                                                     , emit: versions

    script:
    def args = task.ext.args ?: ""
    def registration = registration_dir ? "--registration ${registration_dir}" : ""
    def profiles = basic ? "--basic ${basic}" : ""
    def slide_dir = slide_files ? "--slide-dir slide" : ""
    """
    merge_report.py \\
        --metrics ${core_metrics} \\
        --slide ${meta.sample} \\
        --out ${meta.sample}_${meta.method}_slide_report.html \\
        ${registration} \\
        ${profiles} \\
        ${slide_dir} \\
        ${args}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python --version | sed 's/Python //')
    END_VERSIONS
    """

    stub:
    """
    touch ${meta.sample}_${meta.method}_slide_report.html

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: stub
    END_VERSIONS
    """
}
