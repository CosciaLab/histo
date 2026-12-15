// Map each core's grown region into its Coreograph crop, one task per slide.
// Coreograph image: it has scikit-image, tifffile, zarr and matplotlib, so no new image.
process CORE_REGIONS {
    tag "${meta.id}"
    label 'process_single'

    container "docker.io/labsyspharm/unetcoreograph:2.4.6"

    input:
    tuple val(meta), path(labels), path(centroids), path(slide), path(cores)

    output:
    tuple val(meta), path("*_region.json")                                , emit: regions
    tuple val(meta), path("*_core_regions.png"), path("*_core_regions.json"), emit: report
    tuple val("${task.process}"), val('coreograph'), val("2.4.6"), topic: versions, emit: versions_coreograph

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    export MPLCONFIGDIR=\$PWD

    core_regions.py \\
        --labels ${labels} \\
        --centroids ${centroids} \\
        --slide ${slide} \\
        --cores ${cores} \\
        --prefix ${prefix} \\
        ${args}
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    shopt -s nocasematch  # the core id rule of preprocess_images/main.nf
    for f in ${cores}; do
        if [[ \$f =~ ^(.*)\\.ome\\.tiff?\$ || \$f =~ ^(.*)\\.tiff?\$ ]]; then touch "\${BASH_REMATCH[1]}_region.json"; fi
    done
    touch ${prefix}_core_regions.png
    echo '{"clipped": [], "with_other_cores": []}' > ${prefix}_core_regions.json
    """
}
