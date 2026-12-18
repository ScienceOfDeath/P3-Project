#!/bin/bash
set -euo pipefail

: "${TARGET_PATH:?Error: TARGET_PATH environment variable not set}"
: "${MODEL_PATH:?Error: MODEL_PATH environment variable not set}"
: "${GPU_MODE:=1}"
: "${RUN_MODE:=single}"

HOME_DIR="/ceph/home/student.aau.dk/rr30ub"
REPO_DIR="$HOME_DIR/P3-Project"
SOURCE_TASK="$REPO_DIR/$TARGET_PATH"

if [ "$RUN_MODE" = "agent" ]; then
    SIF_IMAGE="$HOME_DIR/vllm.sif"
    SCRIPT_PATH="$HOME_DIR/vllm_agent_task_construction.py"
elif [ "$GPU_MODE" -eq 4 ]; then
    SIF_IMAGE="$HOME_DIR/vllm.sif"
    SCRIPT_PATH="$HOME_DIR/vllm_task_construction.py"
else
    SIF_IMAGE="$HOME_DIR/pytorch26.sif"
    SCRIPT_PATH="$HOME_DIR/task_construction.py"
fi

JOB_SCRATCH="${TMPDIR:-/tmp}/job_${SLURM_JOB_ID}"
mkdir -p "$JOB_SCRATCH/task"
trap 'rm -rf "$JOB_SCRATCH"' EXIT

cp -r "$SOURCE_TASK/." "$JOB_SCRATCH/task/"

singularity exec --nv \
    -B "$HOME_DIR:$HOME_DIR" \
    -B "$JOB_SCRATCH:$JOB_SCRATCH" \
    "$SIF_IMAGE" \
    python3 "$SCRIPT_PATH" "$JOB_SCRATCH/task" "$MODEL_PATH"

if [ "$RUN_MODE" = "agent" ]; then
    cp -r "$JOB_SCRATCH/task/." "$SOURCE_TASK/"
else
    cp "$JOB_SCRATCH/task/solution.txt" "$SOURCE_TASK/solution.txt"
fi
