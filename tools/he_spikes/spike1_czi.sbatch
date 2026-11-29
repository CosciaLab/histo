#!/usr/bin/env bash
#
# Spike 1: convert one H&E .czi two ways and compare. Throwaway; the user submits it.
#
# Usage:
#   sbatch tools/he_spikes/spike1_czi.sbatch IN.czi OUT_DIR
#
# Needs NXF_SINGULARITY_CACHEDIR (yours; read only here) holding the three nf-core images below,
# and conda env valis_pipeline (Levente's) for the comparison. Optional, for step 3:
#   LEVENTE_CONVERT_CMD   shell command that converts "$CZI" to "$OUT/levente.ome.tif" with
#                         Levente's prepare.py; copy it from his README / slurm/ dir.
#                         Export it before sbatch (sbatch passes the environment on).

#SBATCH --job-name=spike1_czi
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=04:00:00
#SBATCH --partition=normal
#SBATCH --constraint=ceph
#SBATCH --output=spike1_czi.%j.log
#SBATCH --error=spike1_czi.%j.log

set -euo pipefail

# Exact URIs from nf-core/modules bftools/showinf, bioformats2raw, raw2ometiff (read 2026-11-29).
SHOWINF=https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/b3/b3f18a7262bb2d6c2f64b1e09c65bb1b0b315baabb9bded73678a33c5fcb55ac/data
B2R=https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/e8/e8fbb37ff998b40a62b21207ac52f00ca379cea1ad9e96040e7a461f5b5ac1e9/data
R2O=https://community-cr-prod.seqera.io/docker/registry/v2/blobs/sha256/71/719a355f81f57ee91f5e3a66bb46687b81247eb55d84c2e57dce5d452f54b70a/data

CZI="$(realpath "${1:?usage: sbatch spike1_czi.sbatch IN.czi OUT_DIR}")"
OUT="$(realpath -m "${2:?usage: sbatch spike1_czi.sbatch IN.czi OUT_DIR}")"
: "${NXF_SINGULARITY_CACHEDIR:?set NXF_SINGULARITY_CACHEDIR in your environment first}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$OUT"

# Nextflow's cache file name for an image URI: scheme dropped, / and : become -, plus .img.
img() { local n="${1#*://}"; n="${n//:/-}"; printf '%s/%s.img' "$NXF_SINGULARITY_CACHEDIR" "${n//\//-}"; }
for u in "$SHOWINF" "$B2R" "$R2O"; do
    [[ -f "$(img "$u")" ]] || {
        echo "ERROR: image not staged: $(img "$u")" >&2
        echo "  see tools/he_spikes/README.md, 'Staging the three images'" >&2
        exit 1
    }
done
run() { local u="$1"; shift; apptainer exec --bind "$(dirname "$CZI")" --bind "$OUT" "$(img "$u")" "$@"; }

echo "== 1/3 showinf: metadata only"
# Console summary (series, scenes, compression) followed by the OME-XML.
run "$SHOWINF" showinf -nopix -omexml "$CZI" >"$OUT/showinf.txt" 2>&1

echo "== 2/3 bioformats2raw + raw2ometiff --rgb"
rm -rf "$OUT/b2r.zarr"
run "$B2R" bioformats2raw --max-workers "${SLURM_CPUS_PER_TASK:-8}" "$CZI" "$OUT/b2r.zarr"
run "$R2O" raw2ometiff --rgb "$OUT/b2r.zarr" "$OUT/bftools.ome.tif"

echo "== 3/3 Levente's conversion"
if [[ -n "${LEVENTE_CONVERT_CMD:-}" ]]; then
    export CZI OUT
    eval "$(conda shell.bash hook)"
    conda activate valis_pipeline
    bash -c "$LEVENTE_CONVERT_CMD"
    [[ -f "$OUT/levente.ome.tif" ]] || echo "WARNING: LEVENTE_CONVERT_CMD did not write $OUT/levente.ome.tif"
else
    echo "LEVENTE_CONVERT_CMD not set: skipping. Convert the czi with Levente's prepare step and"
    echo "run compare_czi.py by hand (README)."
fi

if [[ -f "$OUT/levente.ome.tif" ]]; then
    eval "$(conda shell.bash hook)"
    conda activate valis_pipeline
    python "$HERE/compare_czi.py" "$OUT/bftools.ome.tif" "$OUT/levente.ome.tif" --out "$OUT/compare"
fi
echo "done: $OUT"
