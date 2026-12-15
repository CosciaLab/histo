process ADD_HE {
    label "process_low"
    tag "${meta.id}"

    conda "${moduleDir}/environment.yml"
    container "docker.io/josenimo/sopa:2.3.0-1"

    input:
    // Writes into the store after its last mIF write; QC and the merge read it afterwards.
    tuple val(meta), path(sdata_path), path(he_zarr)

    output:
    tuple val(meta), path(sdata_path), emit: sdata
    path "versions.yml", emit: versions

    script:
    """
    add_he.py \\
        --sdata ${sdata_path} \\
        --he ${he_zarr}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        spatialdata: \$(python -c "import spatialdata; print(spatialdata.__version__)")
    END_VERSIONS
    """

    stub:
    """
    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        spatialdata: stub
    END_VERSIONS
    """
}
