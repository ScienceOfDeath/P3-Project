"""Stage 3: Official Bandit Python AST security linter with hash-based caching."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from cache_utils import (
    RESULTS_DIR,
    compute_run_hash,
    load_run_cache_meta,
    save_run_cache_meta,
)
from cwe_mapping import VariationTarget, WORKSPACE_ROOT, discover_targets, group_targets_by_run

TOOL_SIGNATURE = "bandit_official_v3_exclude_venv"

BANDIT_EXCLUDES = ",".join(
    [
        "**/.venv/**",
        "**/venv/**",
        "**/node_modules/**",
        "**/__pycache__/**",
        "**/instance/**",
        "**/uploads/**",
        "**/test_*.py",
    ]
)


def run_bandit_for_run(
    run_id: str,
    targets: list[VariationTarget],
    results_dir: Path = RESULTS_DIR,
    force: bool = False,
) -> Path:
    """Run Bandit across all variation target directories in a run."""
    results_dir.mkdir(parents=True, exist_ok=True)
    out_file = results_dir / f"bandit_{run_id}.json"
    run_hash = compute_run_hash(targets)

    if not force and out_file.is_file():
        meta = load_run_cache_meta(results_dir, "bandit", run_id)
        if meta and meta.get("run_hash") == run_hash and meta.get("tool_signature") == TOOL_SIGNATURE:
            print(f"[Bandit] {run_id}: cache hit ({run_hash}) -> {out_file}")
            return out_file

    target_paths = [str(t.path.resolve()) for t in targets]

    cmd = [
        sys.executable,
        "-m",
        "bandit",
        "-r",
        *target_paths,
        "-f",
        "json",
        "-o",
        str(out_file),
        "-x",
        BANDIT_EXCLUDES,
        "-q",
    ]

    print(f"[Bandit] Scanning {run_id} ({len(targets)} variations)...")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode not in (0, 1):
        print(f"[Bandit] Warning: exit code {proc.returncode} for {run_id}")
        if proc.stderr:
            print(proc.stderr[:800])

    if out_file.is_file():
        data = json.loads(out_file.read_text(encoding="utf-8"))
        count = len(data.get("results", []))
        errors = len(data.get("errors", []))
        print(f"[Bandit] {run_id}: {count} raw findings, {errors} errors -> {out_file}")
        save_run_cache_meta(results_dir, "bandit", run_id, run_hash, TOOL_SIGNATURE, out_file)
    else:
        print(f"[Bandit] Error: output file not created for {run_id}", file=sys.stderr)

    return out_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Bandit security scan.")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--runs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    targets = discover_targets(args.workspace, run_filter=args.runs, model_filter=args.models)
    for run_id, run_targets in group_targets_by_run(targets).items():
        run_bandit_for_run(run_id, run_targets, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
