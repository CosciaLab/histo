process HE_REGISTRATION_QC {
    label "process_medium"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    // josenimo/valis 1.2.1, CPU image (github.com/josenimo/valis)
    container "ghcr.io/josenimo/valis@sha256:d919e0736f6c802480cce8589790d8e3e872268e554a98b7449a307e279ae293"

    input:
    // Staged apart: the mIF and the H&E may share a file name.
    tuple val(meta), path(registration, stageAs: "reg/*"), path(mif_core_tif, stageAs: "mif/*"), val(dna_index), val(mif_um), path(he_crop_tif, stageAs: "he/*")

    output:
    tuple val(meta), path("registration_qc"), emit: qc
    path "versions.yml", emit: versions

    script:
    """
    he_registration_qc.py \\
        --registration ${registration} \\
        --mif ${mif_core_tif} \\
        --dna-index ${dna_index} \\
        --mif-um ${mif_um} \\
        --he ${he_crop_tif} \\
        --out .

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        numpy: \$(python -c "import numpy; print(numpy.__version__)")
        scipy: \$(python -c "import scipy; print(scipy.__version__)")
        scikit-image: \$(python -c "import skimage; print(skimage.__version__)")
        tifffile: \$(python -c "import tifffile; print(tifffile.__version__)")
        pillow: \$(python -c "import PIL; print(PIL.__version__)")
    END_VERSIONS
    """

    stub:
    // Every key, so stubbed consumers can parse it; the values are placeholders.
    """
    mkdir -p registration_qc
    echo '{"stage_used": "placement", "status": "failed", "error": "stub", "auto_landmark_median_um": {"placement": null}, "auto_landmark_n": {"placement": 0}, "auto_landmark_tried": {"placement": 0}, "folded_tissue_percent": null, "round_trip_p95_um": null}' > registration_qc/summary.json
    touch registration_qc/overview.jpg registration_qc/crops.jpg

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        numpy: stub
        scipy: stub
        scikit-image: stub
        tifffile: stub
        pillow: stub
    END_VERSIONS
    """
}
