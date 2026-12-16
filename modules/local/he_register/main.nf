process HE_REGISTER {
    label "process_high"
    tag "${meta.id}"
    // conf/base.config's retries (no shared function), then ignore: the warp falls back to the placement.
    // Ignored loudly: a script bug must not pass for a registration that merely failed.
    errorStrategy {
        def resource = task.previousException?.message?.startsWith('Error submitting process') ||
            task.exitStatus in ((130..145) + 104 + (175..177))
        if (resource && task.attempt <= 2) {
            return 'retry'
        }
        // A submission error has no exit status (null or Integer.MAX_VALUE).
        def status = task.exitStatus in [null, Integer.MAX_VALUE] ? 'no exit status' : "exit ${task.exitStatus}"
        log.warn(resource
            ? "HE_REGISTER (${meta.id}): killed or not submitted on all ${task.attempt} attempts (${status}); the warp uses the placement. More memory or time may register it."
            : "HE_REGISTER (${meta.id}): unexpected ${status} on attempt ${task.attempt}; the warp uses the placement. Likely a bug: see the task's .command.log.")
        return 'ignore'
    }

    conda "${moduleDir}/environment.yml"
    // josenimo/valis 1.2.2, CPU image (github.com/josenimo/valis)
    container "ghcr.io/josenimo/valis@sha256:44c57e3dac93d1006058027a6b5ce03d3957928b89dcbd19b6bd72aa40a9c036"

    input:
    // Staged apart: the mIF and the H&E may share a file name.
    tuple val(meta), path(mif_core_tif, stageAs: "mif/*"), val(dna_index), val(mif_um), path(he_crop_tif, stageAs: "he/*"), path(crop_json)

    output:
    tuple val(meta), path("registration"), emit: registration
    path "versions.yml", emit: versions

    script:
    // conf/modules.config sets --micro-um native on a whole slide only
    def args = task.ext.args ?: ''
    """
    he_register.py \\
        --mif ${mif_core_tif} \\
        --dna-index ${dna_index} \\
        --mif-um ${mif_um} \\
        --he ${he_crop_tif} \\
        --crop-json ${crop_json} \\
        ${args} \\
        --out .

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        valis-wsi: \$(python -c "from importlib.metadata import version; print(version('valis-wsi'))")
        numpy: \$(python -c "import numpy; print(numpy.__version__)")
        tifffile: \$(python -c "import tifffile; print(tifffile.__version__)")
    END_VERSIONS
    """

    stub:
    // The placement fallback only, with every registration.json key, so stubbed consumers can parse it.
    // Test only: ext.stub_exit (tests/he_killed.config) fails the stub with that exit status.
    // "micro" mirrors the request in ext.args, so stub tests see that only a whole slide asks for it.
    def kill = task.ext.stub_exit ? "exit ${task.ext.stub_exit}" : ''
    def requested = (task.ext.args ?: '') =~ /--micro-um\s+(\S+)/
    def micro = requested ? "{\"requested\": \"${requested[0][1]}\"}" : 'null'
    """
    ${kill}
    mkdir -p registration/maps/placement
    echo '{"matrix_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}' > registration/maps/placement/mif_to_he.json
    echo '{"matrix_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}' > registration/maps/placement/he_to_mif.json
    echo '{"status": "failed", "error": "stub", "stages": ["placement"], "valis_version": "stub", "rigid": "given", "processed_px": 1000, "nonrigid_px": 4000, "micro": ${micro}, "hematoxylin": null, "minutes": 0.0, "peak_mem_gb": 0.0}' > registration/registration.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        valis-wsi: stub
        numpy: stub
        tifffile: stub
    END_VERSIONS
    """
}
