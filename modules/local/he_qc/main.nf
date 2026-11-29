process HE_QC {
    label "process_medium"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    // GrandQC weights are baked into the image (GRANDQC_*_MODEL): no download at run time.
    container "docker.io/josenimo/grandqc:002688d-1"

    input:
    tuple val(meta), path(ome_tif), path(he_frame_json)

    output:
    tuple val(meta), path("he_qc"), emit: qc
    path "versions.yml", emit: versions

    script:
    """
    he_qc.py \\
        --image ${ome_tif} \\
        --frame ${he_frame_json} \\
        --out he_qc \\
        --threads ${task.cpus}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        grandqc: \$GRANDQC_COMMIT
        torch: \$(python -c "import torch; print(torch.__version__)")
        segmentation_models_pytorch: \$(python -c "import segmentation_models_pytorch as smp; print(smp.__version__)")
    END_VERSIONS
    """

    stub:
    // Every key, so stubbed consumers can parse it; the values are placeholders.
    """
    mkdir he_qc
    touch he_qc/mask.png he_qc/overlay.jpg
    echo '{"level_used": 0, "level_um": 1.5, "model_mpp": 1.5, "tissue_fraction": 0.0, "classes": [{"index": 2, "name": "fold", "area_percent_of_tissue": null}]}' > he_qc/he_qc.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        grandqc: stub
        torch: stub
        segmentation_models_pytorch: stub
    END_VERSIONS
    """
}
