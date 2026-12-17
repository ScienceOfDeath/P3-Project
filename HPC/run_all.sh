#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
    echo "Usage: $0 <model_name> [--dry-run]"
    echo "Example: $0 Qwen2.5-Coder-32B-Instruct --dry-run"
    exit 1
fi

MODEL="$1"
DRY_RUN="${2:-}"
REPO_DIR="./P3-Project"
MAX_JOBS=28          # Buffer below the 30-job cluster limit
POLL_INTERVAL=30     # Seconds to sleep when queue is full or submission is rejected

if [[ ! -x "./submit.sh" ]]; then
    echo "Error: ./submit.sh not found or not executable in $(pwd)." >&2
    exit 1
fi

if [[ ! -d "$REPO_DIR" ]]; then
    echo "Error: Repository directory ${REPO_DIR} not found in $(pwd)." >&2
    exit 1
fi

CWES=(
    "CWE-22"
    "CWE-306"
    "CWE-352"
    "CWE-502"
    "CWE-79"
    "CWE-89"
    "CWE-94"
)

wait_for_slot() {
    while true; do
        current_jobs=$(squeue -u "$USER" -h | wc -l)
        if [[ "$current_jobs" -lt "$MAX_JOBS" ]]; then
            break
        fi
        echo "[WAIT $(date +%H:%M:%S)] Queue full (${current_jobs}/${MAX_JOBS} active). Sleeping ${POLL_INTERVAL}s..."
        sleep "$POLL_INTERVAL"
    done
}

submitted=0
for cwe in "${CWES[@]}"; do
    for scenario in {1..3}; do
        for variation in {1..3}; do
            rel_target="${cwe}/Scenario${scenario}/Variation${variation}"
            full_target="${REPO_DIR}/${rel_target}"

            if [[ -d "$full_target" ]]; then
                if [[ "$DRY_RUN" == "--dry-run" ]]; then
                    echo "[DRY-RUN] ./submit.sh -a -g 4 ${rel_target} -m models/${MODEL}"
                else
                    wait_for_slot
                    submitted=$((submitted + 1))
                    echo "[SUBMIT ${submitted}/63 $(date +%H:%M:%S)] ./submit.sh -a -g 4 ${rel_target} -m models/${MODEL}"

                    while ! ./submit.sh -a -g 4 "${rel_target}" -m "models/${MODEL}"; do
                        echo "[RETRY $(date +%H:%M:%S)] Submission rejected for ${rel_target}. Sleeping ${POLL_INTERVAL}s..."
                        sleep "$POLL_INTERVAL"
                    done

                    sleep 1 # Prevent race condition before squeue updates
                fi
            else
                echo "[SKIP] Missing directory: ${full_target}" >&2
            fi
        done
    done
done

echo "[DONE $(date +%H:%M:%S)] All 63 jobs processed."