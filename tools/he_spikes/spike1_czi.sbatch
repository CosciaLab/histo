#!/usr/bin/env bash
#
# Spike 1: convert one H&E .czi two ways and compare. Throwaway; the user submits it.
#
# Usage:
#   sbatch tools/he_spikes/spike1_czi.sbatch IN.czi OUT_DIR [SCENE]
#
# Needs NXF_SINGULARITY_CACHEDIR (yours; read only here) holding the three nf-core images below,
# and conda env valis_pipeline (Levente's) for his prepare.py and the comparison.
# VALIS_PIPELINE overrides the checkout, default /fast/AG_Coscia/Levente/valis_pipeline.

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

CZI="$(realpath "${1:?usage: sbatch spike1_czi.sbatch IN.czi OUT_DIR [SCENE]}")"
OUT="$(realpath -m "${2:?usage: sbatch spike1_czi.sbatch IN.czi OUT_DIR [SCENE]}")"
SCENE="${3:-1}"
VP="${VALIS_PIPELINE:-/fast/AG_Coscia/Levente/valis_pipeline}"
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
# --series is 0-based, so scene N (1-based, as in his config) is series N-1; without it every
# scene is converted and the comparison would see different tissue.
run "$B2R" bioformats2raw --series "$((SCENE - 1))" --max-workers "${SLURM_CPUS_PER_TASK:-8}" "$CZI" "$OUT/b2r.zarr"
run "$R2O" raw2ometiff --rgb "$OUT/b2r.zarr" "$OUT/bftools.ome.tif"

echo "== 3/3 Levente's prepare.py on the same czi"
# A minimal config whose reference is the czi; prepare.py writes outdir/name/inputs/<name>.ome.tif
# and checks 5 random windows against the czi. The moving entry is only there to make the config
# complete; it names the same file, so prepare converts it too (a few extra minutes).
cat >"$OUT/levente.yml" <<EOF
name: spike1
outdir: $OUT/levente
reference: {name: he, path: $CZI, scene: $SCENE}
moving: {name: he_again, path: $CZI, scene: $SCENE}
EOF
set +u # conda's hook and activate.d scripts read unset variables
eval "$(conda shell.bash hook)"
conda activate valis_pipeline
set -u
(cd "$VP" && python scripts/prepare.py "$OUT/levente.yml")
LEV="$OUT/levente/spike1/inputs/he.ome.tif"
[[ -f "$LEV" ]] || { echo "ERROR: prepare.py did not write $LEV" >&2; exit 1; }
python "$HERE/compare_czi.py" "$OUT/bftools.ome.tif" "$LEV" --out "$OUT/compare"
echo "done: $OUT"
