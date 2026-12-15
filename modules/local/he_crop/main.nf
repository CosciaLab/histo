process HE_CROP {
    label "process_medium"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    // josenimo/valis 1.2.2, CPU image (github.com/josenimo/valis)
    container "ghcr.io/josenimo/valis@sha256:44c57e3dac93d1006058027a6b5ce03d3957928b89dcbd19b6bd72aa40a9c036"

    input:
    // Staged apart: the images may share a file name (a whole slide is its own core). Only the
    // slide's size is read. No centroids ([]): a whole slide.
    tuple val(meta), path(mif_core_tif, stageAs: "mif/*"), path(mif_slide_tif, stageAs: "slide/*"), val(mif_um), path(centroids_txt), path(placement_json), path(he_ome_tif, stageAs: "he/*"), path(he_frame_json), val(margin_um)

    output:
    tuple val(meta), path("he_crop.ome.tif"), path("crop.json"), emit: crop
    path "versions.yml", emit: versions

    script:
    def centroids = centroids_txt ? "--centroids ${centroids_txt}" : ''
    """
    he_crop.py \\
        --core ${mif_core_tif} \\
        --slide ${mif_slide_tif} \\
        --mif-um ${mif_um} \\
        ${centroids} \\
        --placement ${placement_json} \\
        --he ${he_ome_tif} \\
        --frame ${he_frame_json} \\
        --margin-um ${margin_um} \\
        --out .

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        numpy: \$(python -c "import numpy; print(numpy.__version__)")
        tifffile: \$(python -c "import tifffile; print(tifffile.__version__)")
        imagecodecs: \$(python -c "import imagecodecs; print(imagecodecs.__version__)")
    END_VERSIONS
    """

    stub:
    // Every key, so stubbed consumers can parse it; the values are placeholders.
    """
    touch he_crop.ome.tif
    echo '{"core_box_slide_px": [0, 0, 1, 1], "he_origin_px": [0, 0], "he_size_px": [1, 1], "mif_core_to_he_crop_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "mif_um": 1.0, "he_um": 1.0, "margin_um": 500.0, "outside_he": false}' > crop.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        numpy: stub
        tifffile: stub
        imagecodecs: stub
    END_VERSIONS
    """
}
