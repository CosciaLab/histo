#!/usr/bin/env bash
# Manual test: an sbatch that times out after SLURM accepted the job must retry in a fresh work dir.
# Usage: tests/fake_slurm/run.sh <job-name-regex> [extra nextflow args...]
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/fake_slurm.XXXXXX")
echo "fake_slurm: launch dir $tmp"

export PATH="$repo/tests/fake_slurm/bin:$PATH"
export FAKE_SBATCH_FAIL=$1
export FAKE_SLURM_STATE=$tmp/state
mkdir "$FAKE_SLURM_STATE"

fail() { echo "fake_slurm: FAIL: $*" >&2; exit 1; }

# laptop caps resources (nf-test uses tests/nextflow.config instead); -profile cannot be given twice.
cd "$tmp"
nextflow run "$repo" -stub -profile test,laptop,slurm -c "$repo/tests/fake_slurm/fast.config" \
    --outdir "$tmp/results" "${@:2}" || fail "nextflow failed; see $tmp/.nextflow.log"

[[ -s $FAKE_SLURM_STATE/failed ]] || fail "no job matched '$1'"
grep -q 'Failed to submit' .nextflow.log || fail "no 'Failed to submit' in .nextflow.log"

# Same task name under two hashes: the retry ran in a fresh work dir.
traces=(results/pipeline_info/execution_trace_*.txt)
awk -F'\t' -v re="$1" 'NR == 1 { for (i = 1; i <= NF; i++) col[$i] = i; next }
    $col["name"] ~ re { print $col["name"] "\t" $col["hash"] }' "${traces[0]}" |
    sort -u | cut -f1 | uniq -d | grep -q . || fail "no task matching '$1' ran under two hashes"

echo "fake_slurm: PASS"
