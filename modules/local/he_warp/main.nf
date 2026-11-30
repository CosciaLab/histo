process HE_WARP {
    // Workers take about 1 GB each; a whole slide also needs scratch disk for ~2× the he element.
    label "process_medium"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    container "docker.io/josenimo/sopa:2.3.0-1"

    input:
    // Staged apart: the mIF and the H&E may share a file name. No registration ([]): HE_REGISTER did
    // not finish and was ignored, so the warp uses crop.json's placement.
    tuple val(meta), path(mif_core_tif, stageAs: "mif/*"), val(mif_um), path(he_crop_tif, stageAs: "he/*"), path(he_frame_json), path(crop_json), path(registration_dir)

    output:
    tuple val(meta), path("${meta.id}_he.zarr"), emit: zarr
    tuple val(meta), path("he_warp.json"), emit: json
    path "versions.yml", emit: versions

    script:
    def registration = registration_dir ? "--registration ${registration_dir}" : ''
    """
    he_warp.py \\
        --mif ${mif_core_tif} \\
        --mif-um ${mif_um} \\
        --he ${he_crop_tif} \\
        --frame ${he_frame_json} \\
        --crop-json ${crop_json} \\
        ${registration} \\
        --workers ${task.cpus} \\
        --zarr ${meta.id}_he.zarr \\
        --json he_warp.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        spatialdata: \$(python -c "import spatialdata; print(spatialdata.__version__)")
        dask: \$(python -c "import dask; print(dask.__version__)")
        tifffile: \$(python -c "import tifffile; print(tifffile.__version__)")
    END_VERSIONS
    """

    stub:
    // An empty Zarr v3 group and every he_warp.json key, so stubbed consumers can parse them.
    """
    mkdir -p ${meta.id}_he.zarr
    echo '{"zarr_format": 3, "node_type": "group", "attributes": {}}' > ${meta.id}_he.zarr/zarr.json
    echo '{"stage_used": "placement", "registration": "did_not_finish", "n": 1, "output_um": 1.0, "shape": [3, 1, 1]}' > he_warp.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        spatialdata: stub
        dask: stub
        tifffile: stub
    END_VERSIONS
    """
}
