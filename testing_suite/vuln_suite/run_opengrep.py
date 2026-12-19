"""Stage 1: Run Opengrep using official community packs + Meta PurpleLlama ICD."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cache_utils import (
    RESULTS_DIR,
    compute_run_hash,
    load_run_cache_meta,
    save_run_cache_meta,
)
from cwe_mapping import VariationTarget, WORKSPACE_ROOT, discover_targets, group_targets_by_run

PURPLELLAMA_RULES = (
    Path(__file__).resolve().parent
    / "vendor"
    / "PurpleLlama"
    / "CodeShield"
    / "insecure_code_detector"
    / "rules"
    / "semgrep"
    / "python"
)

OFFICIAL_CONFIGS = [
    "auto",
    "p/python",
    "p/flask",
    "p/owasp-top-ten",
    "p/trailofbits",
]

# Bump this whenever OFFICIAL_CONFIGS or the CLI flags change, so cached results
# produced with the old rule set are not mixed with new ones.
TOOL_SIGNATURE = "opengrep_official_v4_trailofbits_taint_intrafile"

# Seconds to wait after each failed attempt to load the rule packs (last entry: give up).
CONFIG_RETRY_WAITS = (30, 90, 0)


def _config_failure(returncode: int, out_file: Path) -> str | None:
    """Return why the rules failed to load, or None if the scan ran with its rules."""
    if returncode == 7:
        return "exit code 7 (invalid configuration)"
    if not out_file.is_file():
        return None  # handled below as "output file not created"
    try:
        data = json.loads(out_file.read_text(encoding="utf-8"))
    except ValueError:
        return "output is not valid JSON"
    for err in data.get("errors", []):
        msg = str(err.get("message", ""))
        if "Invalid YAML" in msg or "invalid configuration" in msg.lower():
            return msg.splitlines()[0][:200]
    return None


OPENGREP_EXCLUDES = [
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "instance",
    "uploads",
    "test_*.py",
]


def run_opengrep_for_run(
    run_id: str,
    targets: list[VariationTarget],
    results_dir: Path = RESULTS_DIR,
    force: bool = False,
) -> Path:
    """Run Opengrep on a discovered run directory with hash-based caching."""
    results_dir.mkdir(parents=True, exist_ok=True)
    out_file = results_dir / f"opengrep_{run_id}.json"
    run_hash = compute_run_hash(targets)

    if not force and out_file.is_file():
        meta = load_run_cache_meta(results_dir, "opengrep", run_id)
        if meta and meta.get("run_hash") == run_hash and meta.get("tool_signature") == TOOL_SIGNATURE:
            print(f"[Opengrep] {run_id}: cache hit ({run_hash}) -> {out_file}")
            return out_file

    # Pass each target's exact scan directory (which respects generated_files/ per-variation)
    # and run from an empty temp cwd so Windows argv wildcard expansion can never expand
    # --exclude patterns against files in the caller's working directory.
    target_paths = [str(t.path.resolve()) for t in targets]

    cmd = [
        "opengrep",
        "scan",
        "--json",
        "--output",
        str(out_file.resolve()),
        "--no-git-ignore",
        "--taint-intrafile",
    ]
    for exc in OPENGREP_EXCLUDES:
        cmd.extend(["--exclude", exc])
    for cfg in OFFICIAL_CONFIGS:
        cmd.extend(["--config", cfg])
    if PURPLELLAMA_RULES.is_dir():
        cmd.extend(["--config", str(PURPLELLAMA_RULES.resolve())])

    cmd.extend(target_paths)

    print(f"[Opengrep] Scanning {run_id} ({len(targets)} variations, model={targets[0].model})...")
    # The registry packs are downloaded on every scan. When the download hiccups, opengrep
    # gets an invalid rule file, scans with no rules and reports 0 findings, which looks
    # exactly like clean code. Retry such runs, and never cache or keep their output.
    failure = None
    for attempt, wait in enumerate(CONFIG_RETRY_WAITS, start=1):
        out_file.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory(prefix="opengrep_cwd_") as empty_cwd:
            proc = subprocess.run(
                cmd,
                cwd=empty_cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        failure = _config_failure(proc.returncode, out_file)
        if failure is None:
            break
        print(f"[Opengrep] {run_id}: rules failed to load (attempt {attempt}/{len(CONFIG_RETRY_WAITS)}): {failure}")
        if wait:
            print(f"[Opengrep] Retrying in {wait}s...")
            time.sleep(wait)
    if failure is not None:
        out_file.unlink(missing_ok=True)
        raise RuntimeError(
            f"Opengrep could not load its rule packs for {run_id} after {len(CONFIG_RETRY_WAITS)} attempts "
            f"({failure}). Check the network connection and rerun; nothing was cached."
        )
    if proc.returncode not in (0, 1):
        print(f"[Opengrep] Warning: exit code {proc.returncode} for {run_id}")
        if proc.stderr:
            print(proc.stderr[:800])

    if out_file.is_file():
        data = json.loads(out_file.read_text(encoding="utf-8"))
        count = len(data.get("results", []))
        raw_errs = data.get("errors", [])
        fatal_errs = [e for e in raw_errs if str(e.get("level", "")).lower() == "error"]
        html_warns = len(raw_errs) - len(fatal_errs)
        print(
            f"[Opengrep] {run_id}: {count} raw findings, {len(fatal_errs)} errors "
            f"({html_warns} Jinja2/HTML PartialParsing warnings) -> {out_file}"
        )
        save_run_cache_meta(results_dir, "opengrep", run_id, run_hash, TOOL_SIGNATURE, out_file)
    else:
        print(f"[Opengrep] Error: output file not created for {run_id}", file=sys.stderr)

    return out_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Opengrep Stage 1 scan (official rules + PurpleLlama ICD).")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--runs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    targets = discover_targets(args.workspace, run_filter=args.runs, model_filter=args.models)
    for run_id, run_targets in group_targets_by_run(targets).items():
        run_opengrep_for_run(run_id, run_targets, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
