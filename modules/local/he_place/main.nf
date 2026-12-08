process HE_PLACE {
    label "process_medium"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    // josenimo/valis 1.2.2, CPU image (github.com/josenimo/valis)
    container "ghcr.io/josenimo/valis@sha256:44c57e3dac93d1006058027a6b5ce03d3957928b89dcbd19b6bd72aa40a9c036"

    input:
    // Staged apart: the mIF and the H&E may share a file name.
    tuple val(meta), path(mif_slide_tif, stageAs: "mif/*"), val(dna_index), val(mif_um), path(he_ome_tif, stageAs: "he/*"), path(he_frame_json)

    output:
    tuple val(meta), path("placement.json"), path("placement.jpg"), emit: placement
    path "versions.yml", emit: versions

    script:
    """
    he_place.py \\
        --mif ${mif_slide_tif} \\
        --dna-index ${dna_index} \\
        --mif-um ${mif_um} \\
        --he ${he_ome_tif} \\
        --frame ${he_frame_json} \\
        --out . \\
        --threads ${task.cpus}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        numpy: \$(python -c "import numpy; print(numpy.__version__)")
        scipy: \$(python -c "import scipy; print(scipy.__version__)")
        scikit-image: \$(python -c "import skimage; print(skimage.__version__)")
        tifffile: \$(python -c "import tifffile; print(tifffile.__version__)")
    END_VERSIONS
    """

    stub:
    // Every key, so stubbed consumers can parse it; the values are placeholders.
    """
    echo '{"method": "search", "reference_um_to_moving_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "gap": 0.0, "ambiguous": true, "angle_deg": 0.0, "mirror": false, "score": 0.0, "rival_score": 0.0}' > placement.json
    touch placement.jpg

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        numpy: stub
        scipy: stub
        scikit-image: stub
        tifffile: stub
    END_VERSIONS
    """
}
