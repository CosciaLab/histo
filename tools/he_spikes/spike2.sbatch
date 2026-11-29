#!/usr/bin/env bash
#
# Spike 2: do Levente's coarse placement and Coreograph core boxes land on the right H&E cores?
# Throwaway; the user submits it, once a TMA slide with H&E exists.
#
# Usage:
#   sbatch tools/he_spikes/spike2.sbatch CONFIG.yml SLIDE.ome.tif HE.ome.tif CENTROIDS.txt \
#          CORES_DIR DNA_INDEX
#
#   CONFIG.yml     a copy of spike2_place.yml with the placeholders filled in (placement: search,
#                  reference = the Ashlar slide, moving = the H&E). Leave placement_check at stop.
#   SLIDE.ome.tif  the same Ashlar slide image as the reference (the one Coreograph ran on).
#   HE.ome.tif     the H&E as OME-TIFF (spike 1 output) for the crops.
#   CENTROIDS.txt  Coreograph's {slide}_centroids.txt; CORES_DIR holds its {slide}_coreNNN tifs.
#   DNA_INDEX      0-based channel index of the last-cycle DNA in the slide image.
# Runs prepare.py and place.py only (no register), then the core boxes. Output of the boxes:
# outdir/name/boxes/. VALIS_PIPELINE overrides the checkout.

#SBATCH --job-name=spike2
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=04:00:00
#SBATCH --partition=normal
#SBATCH --constraint=ceph
#SBATCH --output=spike2.%j.log
#SBATCH --error=spike2.%j.log

set -euo pipefail

USAGE="usage: sbatch spike2.sbatch CONFIG.yml SLIDE.ome.tif HE.ome.tif CENTROIDS.txt CORES_DIR DNA_INDEX"
CONFIG="$(realpath "${1:?$USAGE}")"
SLIDE="$(realpath "${2:?$USAGE}")"
HE="$(realpath "${3:?$USAGE}")"
CENTROIDS="$(realpath "${4:?$USAGE}")"
CORES_DIR="$(realpath "${5:?$USAGE}")"
DNA_INDEX="${6:?$USAGE}"
VP="${VALIS_PIPELINE:-/fast/AG_Coscia/Levente/valis_pipeline}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

eval "$(conda shell.bash hook)"
set +u # conda's activate.d hooks read unset variables
conda activate valis_pipeline
set -u

# outdir/name from the config, where his steps write.
RUN="$(python -c 'import sys, yaml; c = yaml.safe_load(open(sys.argv[1])); print(c["outdir"] + "/" + c["name"])' "$CONFIG")"

echo "== prepare, place"
(cd "$VP" && python scripts/prepare.py "$CONFIG")
# place.py writes "ambiguous": true into placement.json and exits normally (register.py is what
# refuses), so a non-zero exit here is a real failure, but the boxes still run if a file exists.
if ! (cd "$VP" && python scripts/place.py "$CONFIG"); then
    echo "WARNING: place.py exited non-zero; using $RUN/placement.json only if it exists" >&2
fi
[[ -f "$RUN/placement.json" ]] || { echo "ERROR: no $RUN/placement.json" >&2; exit 1; }
python -c 'import json, sys; p = json.load(open(sys.argv[1])); print("ambiguous:", p.get("ambiguous"), " gap:", p.get("gap"))' "$RUN/placement.json"

echo "== core boxes -> contact sheet"
python "$HERE/spike2_core_boxes.py" \
    --placement "$RUN/placement.json" --centroids "$CENTROIDS" --cores-dir "$CORES_DIR" \
    --slide "$SLIDE" --he "$HE" --dna-index "$DNA_INDEX" --margin-um 500 --out "$RUN/boxes"
echo "done: look at $RUN/qc/placement.jpg and $RUN/boxes/contact_sheet.png"
