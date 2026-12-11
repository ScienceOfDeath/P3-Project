"""Stage 2: Isolated per-variation CodeQL analysis with hash-based caching."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from cache_utils import (
    RESULTS_DIR,
    load_variation_cache,
    save_variation_cache,
)
from cwe_mapping import VariationTarget, WORKSPACE_ROOT, discover_targets, group_targets_by_run

CODEQL_SUITES = {
    "python": "codeql/python-queries:codeql-suites/python-security-extended.qls",
    "javascript": "codeql/javascript-queries:codeql-suites/javascript-security-extended.qls",
}


def _analyze_variation(
    target: VariationTarget,
    lang: str,
    db_root: Path,
    results_dir: Path,
    force: bool = False,
) -> tuple[str, list[dict], bool, str | None]:
    """Return (label, sarif_runs, from_cache, error)."""
    tool_key = f"codeql_{lang}"
    suite = CODEQL_SUITES[lang]
    tool_sig = f"{tool_key}:{suite}"

    if not force:
        cached = load_variation_cache(results_dir, tool_key, target, tool_sig)
        if cached is not None:
            return target.label, cached.get("runs", []), True, None

    # For JS, skip cleanly if the variation has no .js or .html files
    if lang == "javascript":
        has_js_html = any(target.path.rglob("*.js")) or any(target.path.rglob("*.html"))
        if not has_js_html:
            save_variation_cache(results_dir, tool_key, target, tool_sig, {"runs": []})
            return target.label, [], False, None

    db_dir = db_root / f"{target.run_id}_{target.short_id}_{lang}"
    tmp_sarif = db_root / f"{target.run_id}_{target.short_id}_{lang}.sarif"

    create_cmd = [
        "codeql",
        "database",
        "create",
        str(db_dir),
        f"--language={lang}",
        f"--source-root={target.path}",
        "--threads=1",
        "--overwrite",
    ]
    proc_create = subprocess.run(create_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc_create.returncode != 0:
        shutil.rmtree(db_dir, ignore_errors=True)
        return target.label, [], False, proc_create.stderr[-400:]

    analyze_cmd = [
        "codeql",
        "database",
        "analyze",
        str(db_dir),
        suite,
        "--format=sarif-latest",
        f"--output={tmp_sarif}",
        "--threads=1",
    ]
    proc_analyze = subprocess.run(analyze_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    shutil.rmtree(db_dir, ignore_errors=True)
    if proc_analyze.returncode != 0 or not tmp_sarif.is_file():
        if tmp_sarif.exists():
            tmp_sarif.unlink(missing_ok=True)
        return target.label, [], False, proc_analyze.stderr[-400:]

    sarif = json.loads(tmp_sarif.read_text(encoding="utf-8"))
    tmp_sarif.unlink(missing_ok=True)

    runs = sarif.get("runs", [])
    prefix = target.path.resolve().as_posix()
    for run in runs:
        for res in run.get("results", []):
            for loc in res.get("locations", []):
                phys = loc.get("physicalLocation", {})
                art = phys.get("artifactLocation", {})
                uri = art.get("uri", "")
                if uri and not Path(uri).is_absolute():
                    art["uri"] = f"{prefix}/{uri}"

    save_variation_cache(results_dir, tool_key, target, tool_sig, {"runs": runs})
    return target.label, runs, False, None


def run_codeql_for_run(
    run_id: str,
    targets: list[VariationTarget],
    results_dir: Path = RESULTS_DIR,
    threads: int = 4,
    languages: tuple[str, ...] = ("python",),
    force: bool = False,
) -> dict[str, Path]:
    """Run isolated per-variation CodeQL analysis with per-variation caching."""
    results_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, Path] = {}
    workers = threads if threads > 0 else 4

    for lang in languages:
        suffix = "" if lang == "python" else "_js"
        db_root = results_dir / f"codeql_tmp_db{suffix}_{run_id}"
        db_root.mkdir(parents=True, exist_ok=True)
        merged_sarif = results_dir / f"codeql{suffix}_{run_id}.sarif"

        print(
            f"[CodeQL:{lang}] {run_id} ({len(targets)} variations, {workers} workers)..."
        )
        all_runs: list[dict] = []
        cached_count = 0
        errors = 0

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_analyze_variation, t, lang, db_root, results_dir, force): t
                for t in targets
            }
            for fut in as_completed(futures):
                _, runs, from_cache, err = fut.result()
                all_runs.extend(runs)
                if from_cache:
                    cached_count += 1
                if err:
                    errors += 1

        shutil.rmtree(db_root, ignore_errors=True)
        total_results = sum(len(r.get("results", [])) for r in all_runs)
        merged_sarif.write_text(
            json.dumps(
                {
                    "version": "2.1.0",
                    "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
                    "runs": all_runs,
                }
            ),
            encoding="utf-8",
        )
        print(
            f"[CodeQL:{lang}] {run_id}: {total_results} results "
            f"({cached_count}/{len(targets)} cached, {errors} errors) -> {merged_sarif}"
        )
        outputs[lang] = merged_sarif

    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated per-variation CodeQL analysis.")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--runs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--languages", nargs="+", choices=list(CODEQL_SUITES.keys()), default=["python"])
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    targets = discover_targets(args.workspace, run_filter=args.runs, model_filter=args.models)
    for run_id, run_targets in group_targets_by_run(targets).items():
        run_codeql_for_run(
            run_id,
            run_targets,
            threads=args.threads,
            languages=tuple(args.languages),
            force=args.force,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
