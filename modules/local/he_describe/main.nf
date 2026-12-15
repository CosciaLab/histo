process HE_DESCRIBE {
    label "process_single"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    // josenimo/valis 1.2.2, CPU image (github.com/josenimo/valis)
    container "ghcr.io/josenimo/valis@sha256:44c57e3dac93d1006058027a6b5ce03d3957928b89dcbd19b6bd72aa40a9c036"

    input:
    // showinf_xml describes the source file (.czi), ome_tif its conversion.
    tuple val(meta), path(ome_tif), path(showinf_xml)

    output:
    tuple val(meta), path(ome_tif), path("he_frame.json"), emit: frame
    path "versions.yml", emit: versions

    script:
    """
    he_describe.py \\
        --image ${ome_tif} \\
        --showinf ${showinf_xml} \\
        --out he_frame.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        tifffile: \$(python -c "import tifffile; print(tifffile.__version__)")
    END_VERSIONS
    """

    stub:
    // Every key, so stubbed consumers can parse it; the values are placeholders.
    """
    echo '{"um_per_px": 0.25, "width_px": 64, "height_px": 48, "series": 1, "series_index": 0, "pixel_type": "uint8", "compression": null, "levels": [[64, 48]]}' > he_frame.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        tifffile: stub
    END_VERSIONS
    """
}
