process QC_IMAGES {
    // Separate from QC_METRICS because it is slow (polygon rasterising).
    label "process_medium"
    tag "${meta.sample}:${meta.method}"

    conda "${moduleDir}/environment.yml"
    container "${ workflow.containerEngine in ['singularity', 'apptainer'] && !task.ext.singularity_pull_docker_container
?         'https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/70/707825bb6afa202806406063665a361b2a4a2fc6d6f802132359407408826ffe/data'
:         'community.wave.seqera.io/library/python_sopa:54a97bc5a187152d' }"

    input:
    // Every input after sdata_path is optional; pass [] to omit. sheet is the marker sheet as
    // written (names the unsubtracted image's channels); projection is PROJECT_CHANNELS' png and json.
    tuple val(meta), path(sdata_path), path(markers), path(unsubtracted), path(sheet, stageAs: "sheet/*"), path(projection, stageAs: "projection/*")

    output:
    // A directory, since the number of crops depends on how many windows hold cells.
    tuple val(meta), path("${meta.sample}_${meta.method}_qc_images"), emit: images
    path "versions.yml"                                             , emit: versions

    script:
    // meta.table is the method's table, set per method in subworkflows/local/qc.
    def args = task.ext.args ?: ""
    def markers_flag = markers ? "--markers ${markers}" : ""
    def before = unsubtracted ? "--before-image ${unsubtracted}" : ""
    def original = sheet ? "--original-markers ${sheet}" : ""
    // One file stages as a path, two as a list; pick each by extension.
    def preview = projection instanceof List ? projection : (projection ? [projection] : [])
    def projection_json = preview.find { f -> f.name.endsWith('.json') }
    def projection_png = preview.find { f -> f.name.endsWith('.png') }
    def projection_flags = (projection_json ? "--projection-json ${projection_json} " : "") + (projection_png ? "--projection-png ${projection_png}" : "")
    """
    qc_images.py \\
        --sdata ${sdata_path} \\
        --table ${meta.table} \\
        --out-dir ${meta.sample}_${meta.method}_qc_images \\
        ${markers_flag} \\
        ${before} \\
        ${original} \\
        ${projection_flags} \\
        ${args}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python --version | sed 's/Python //')
        geopandas: \$(python -c "import geopandas; print(geopandas.__version__)")
    END_VERSIONS
    """

    stub:
    """
    mkdir -p ${meta.sample}_${meta.method}_qc_images
    echo '{"sample": "${meta.sample}", "crops": [], "stub": true}' \\
        > ${meta.sample}_${meta.method}_qc_images/qc_images.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: stub
        geopandas: stub
    END_VERSIONS
    """
}
