#!/usr/bin/env bash
    set -euo pipefail

    if [[ $# -lt 1 ]]; then
        echo "Usage: $0 <model_name> [--dry-run]"
        echo "Example: $0 Qwen3.8-27B-FP8 --dry-run"
        exit 1
    fi

    MODEL="$1"
    DRY_RUN="${2:-}"
    REPO_DIR="./P3-Project"
    MAX_JOBS=28          # Buffer below the 30-job cluster limit
    POLL_INTERVAL=30     # Seconds to sleep when queue is full, SLURM times out, or submission is rejected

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

    # Safely query squeue without letting a transient socket timeout kill the script
    fetch_active_jobs() {
        local out
        while true; do
            if out=$(squeue -u "$USER" -h -o "%.200j" 2>&1); then
                ACTIVE_JOBS="$out"
                return 0
            fi
            echo "[WARN $(date +%H:%M:%S)] squeue failed (${out}). Retrying in ${POLL_INTERVAL}s..." >&2
            sleep "$POLL_INTERVAL"
        done
    }

    wait_for_slot() {
        while true; do
            fetch_active_jobs
            if [[ -z "$ACTIVE_JOBS" ]]; then
                current_jobs=0
            else
                current_jobs=$(printf '%s\n' "$ACTIVE_JOBS" | wc -l)
            fi

            if [[ "$current_jobs" -lt "$MAX_JOBS" ]]; then
                break
            fi
            echo "[WAIT $(date +%H:%M:%S)] Queue full (${current_jobs}/${MAX_JOBS} active). Sleeping
            ${POLL_INTERVAL}s..."
            sleep "$POLL_INTERVAL"
        done
    }

    submitted=0
    skipped=0
    for cwe in "${CWES[@]}"; do
        for scenario in {1..3}; do
            for variation in {1..3}; do
                rel_target="${cwe}/Scenario${scenario}/Variation${variation}"
                full_target="${REPO_DIR}/${rel_target}"
                job_tag="${rel_target//\//_}"

                if [[ ! -d "$full_target" ]]; then
                    echo "[SKIP] Missing directory: ${full_target}" >&2
                    continue
                fi

                # Skip variations that already completed
                if [[ -f "${full_target}/solution.txt" ]]; then
                    skipped=$((skipped + 1))
                    echo "[SKIP-DONE] ${rel_target} (solution.txt already exists)"
                    continue
                fi

                if [[ "$DRY_RUN" == "--dry-run" ]]; then
                    echo "[DRY-RUN] ./submit.sh -a -g 4 ${rel_target} -m models/${MODEL}"
                else
                    wait_for_slot

                    # Skip variations already pending/running in SLURM
                    if grep -Fq "$job_tag" <<< "$ACTIVE_JOBS"; then
                        skipped=$((skipped + 1))
                        echo "[SKIP-ACTIVE] ${rel_target} (already in SLURM queue)"
                        continue
                    fi

                    submitted=$((submitted + 1))
                    echo "[SUBMIT ${submitted} $(date +%H:%M:%S)] ./submit.sh -a -g 4 ${rel_target} -m
                    models/${MODEL}"

                    while ! ./submit.sh -a -g 4 "${rel_target}" -m "models/${MODEL}"; do
                        echo "[RETRY $(date +%H:%M:%S)] Submission rejected for ${rel_target}. Sleeping
                        ${POLL_INTERVAL}s..."
                        sleep "$POLL_INTERVAL"
                    done

                    sleep 2 # Give slurmctld breathing room before next squeue poll
                fi
            done
        done
    done

    echo "[DONE $(date +%H:%M:%S)] Finished. Submitted: ${submitted}, Skipped: ${skipped}."
