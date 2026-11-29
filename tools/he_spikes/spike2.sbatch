#!/usr/bin/env bash
#
# Spike 2: do Levente's coarse placement and Coreograph core boxes land on the right H&E cores?
# Throwaway; the user submits it, once a TMA slide with H&E exists.
#
# Usage:
#   sbatch tools/he_spikes/spike2.sbatch OUT_DIR PLACE_CONFIG.yml SLIDE.ome.tif HE.ome.tif \
#          CENTROIDS.txt CORES_DIR DNA_INDEX
#
#   PLACE_CONFIG.yml  a copy of Levente's config for this slide with placement: search, the
#                     slide image as reference and the H&E as moving. Leave placement_check at
#                     its default (stop); if the step stops on ambiguity, open qc/placement.jpg
#                     and decide there, do not override.
#   SLIDE.ome.tif     Ashlar's slide image (the one Coreograph ran on).
#   CENTROIDS.txt     Coreograph's {slide}_centroids.txt; CORES_DIR holds its {slide}_coreNNN tifs.
#   DNA_INDEX         0-based channel index of the last-cycle DNA in the slide image.
# Environment: PLACE_CMD, the command that runs Levente's place step on the config, run from
# OUT_DIR and writing placement.json to OUT_DIR/placement.json (copy it from his README / slurm/).
#   e.g. PLACE_CMD='python /fast/AG_Coscia/Levente/valis_pipeline/scripts/place.py --config "$CONFIG"'

#SBATCH --job-name=spike2
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=04:00:00
#SBATCH --partition=normal
#SBATCH --constraint=ceph
#SBATCH --output=spike2.%j.log
#SBATCH --error=spike2.%j.log

set -euo pipefail

OUT="$(realpath -m "${1:?see header}")"
CONFIG="$(realpath "${2:?see header}")"
SLIDE="$(realpath "${3:?see header}")"
HE="$(realpath "${4:?see header}")"
CENTROIDS="$(realpath "${5:?see header}")"
CORES_DIR="$(realpath "${6:?see header}")"
DNA_INDEX="${7:?see header}"
: "${PLACE_CMD:?set PLACE_CMD to the place step command of Levente (see header)}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$OUT"
export CONFIG OUT

eval "$(conda shell.bash hook)"
conda activate valis_pipeline

echo "== place"
(cd "$OUT" && bash -c "$PLACE_CMD")
[[ -f "$OUT/placement.json" ]] || { echo "ERROR: no $OUT/placement.json; where did place.py write it?" >&2; exit 1; }

echo "== core boxes -> contact sheet"
python "$HERE/spike2_core_boxes.py" \
    --placement "$OUT/placement.json" --centroids "$CENTROIDS" --cores-dir "$CORES_DIR" \
    --slide "$SLIDE" --he "$HE" --dna-index "$DNA_INDEX" --margin-um 500 --out "$OUT/boxes"
echo "done: look at $OUT/boxes/contact_sheet.png (and qc/placement.jpg)"
