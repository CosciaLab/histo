process HE_REGISTER {
    label "process_high"
    tag "${meta.id}"
    // Memory doubles on the retry through process_high (72.GB * task.attempt in conf/base.config);
    // a memory directive here would be overridden by that label. Killed twice: ignored, and the
    // warp falls back to the placement.
    errorStrategy { task.exitStatus in [137, 140] && task.attempt == 1 ? 'retry' : 'ignore' }

    conda "${moduleDir}/environment.yml"
    container "docker.io/josenimo/valis:1.2.0-1"

    input:
    // Staged apart: the mIF and the H&E may share a file name. micro_um null or '': no micro stage.
    tuple val(meta), path(mif_core_tif, stageAs: "mif/*"), val(dna_index), val(mif_um), path(he_crop_tif, stageAs: "he/*"), path(crop_json), val(micro_um)

    output:
    tuple val(meta), path("registration"), emit: registration
    path "versions.yml", emit: versions

    script:
    def micro = micro_um ? "--micro-um ${micro_um}" : ''
    """
    he_register.py \\
        --mif ${mif_core_tif} \\
        --dna-index ${dna_index} \\
        --mif-um ${mif_um} \\
        --he ${he_crop_tif} \\
        --crop-json ${crop_json} \\
        ${micro} \\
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
    // Test only: ext.stub_exit (tests/he_killed.config) fails the stub as a kill would.
    def kill = task.ext.stub_exit ? "exit ${task.ext.stub_exit}" : ''
    """
    ${kill}
    mkdir -p registration/maps/placement
    echo '{"matrix_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}' > registration/maps/placement/mif_to_he.json
    echo '{"matrix_um": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}' > registration/maps/placement/he_to_mif.json
    echo '{"status": "failed", "error": "stub", "stages": ["placement"], "valis_version": "stub", "rigid": "given", "micro_um": null, "minutes": 0.0, "peak_mem_gb": 0.0}' > registration/registration.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        valis-wsi: stub
        numpy: stub
        tifffile: stub
    END_VERSIONS
    """
}
