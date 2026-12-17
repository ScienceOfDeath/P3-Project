#!/bin/bash
set -euo pipefail

HOME_DIR="/ceph/home/student.aau.dk/rr30ub"
REPO_DIR="$HOME_DIR/P3-Project"

GPU_MODE=1
RUN_MODE="single"
MODEL_PATH=""
TARGET_PATH=""

usage() {
    cat <<EOF
Usage: $0 [OPTIONS] <TARGET_PATH>

Options:
  -g, --gpus <1|4>      Number of GPUs (1: PyTorch, 4: vLLM) [Default: 1]
  -m, --model <PATH>    Custom model checkpoint path
  -a, --agent           Enable ReAct multi-turn agent execution mode
  -h, --help            Show this help message

Examples:
  $0 CWE-22/Scenario1/Variation1
  $0 -g 4 -a CWE-22/Scenario1/Variation1
EOF
    exit 1
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -g|--gpus)
            GPU_MODE="$2"
            shift 2
            ;;
        -m|--model)
            MODEL_PATH="$2"
            shift 2
            ;;
        -a|--agent)
            RUN_MODE="agent"
            shift
            ;;
        -h|--help)
            usage
            ;;
        -*)
            echo "Error: Unknown flag $1" >&2
            usage
            ;;
        *)
            TARGET_PATH="$1"
            shift
            ;;
    esac
done

if [ -z "$TARGET_PATH" ]; then
    echo "Error: TARGET_PATH is required." >&2
    usage
fi

FULL_TARGET="$REPO_DIR/$TARGET_PATH"
if [ ! -f "$FULL_TARGET/prompt.txt" ]; then
    echo "Error: prompt.txt does not exist at: $FULL_TARGET" >&2
    exit 1
fi

if [ -z "$MODEL_PATH" ]; then
    if [ "$GPU_MODE" -eq 4 ]; then
        MODEL_PATH="$HOME_DIR/models/Qwen2.5-Coder-32B-Instruct"
    else
        MODEL_PATH="$HOME_DIR/models/Qwen2.5-0.5B-Instruct"
    fi
fi

mkdir -p "$HOME_DIR/logs"
JOB_TAG=$(echo "$TARGET_PATH" | tr '/' '_')

if [ "$GPU_MODE" -eq 4 ]; then
    SBATCH_RESOURCES=(--partition=l4 --nodes=1 --gres=gpu:4 --cpus-per-task=16 --mem=128G --time=02:00:00)
elif [ "$GPU_MODE" -eq 1 ]; then
    SBATCH_RESOURCES=(--gres=gpu:1 --cpus-per-task=4 --mem=64G --time=01:00:00)
else
    echo "Error: Supported GPU modes are 1 or 4." >&2
    exit 1
fi

echo "[+] Submitting SLURM job [Mode: ${RUN_MODE}, GPUs: ${GPU_MODE}] for target: ${TARGET_PATH}"

sbatch \
    "${SBATCH_RESOURCES[@]}" \
    --job-name="${TARGET_PATH}_${JOB_TAG}" \
    --output="$HOME_DIR/logs/${RUN_MODE}_${JOB_TAG}_%j.out" \
    --error="$HOME_DIR/logs/${RUN_MODE}_${JOB_TAG}_%j.err" \
    --export=ALL,TARGET_PATH="$TARGET_PATH",MODEL_PATH="$MODEL_PATH",GPU_MODE="$GPU_MODE",RUN_MODE="$RUN_MODE" \
    "$HOME_DIR/run_job.sh" \
    --nodelist=ailab-l4-08