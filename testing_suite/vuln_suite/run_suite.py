"""End-to-end resumable runner: Opengrep -> CodeQL -> Bandit -> pip-audit/gitleaks -> ZAP -> Report."""

from __future__ import annotations

import argparse
from pathlib import Path

from analyze_results import analyze
from cache_utils import RESULTS_DIR
from cwe_mapping import WORKSPACE_ROOT, discover_targets, group_targets_by_run
from run_bandit import run_bandit_for_run
from run_codeql import run_codeql_for_run
from run_deps_secrets import run_gitleaks_for_run, run_pip_audit_for_run
from run_opengrep import run_opengrep_for_run
from run_zap import run_zap_for_targets


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the official CWE vulnerability testing pipeline across all discovered model runs."
    )
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT, help="Workspace root containing run folders.")
    parser.add_argument("--runs", nargs="+", default=None, help="Filter specific run folder names.")
    parser.add_argument("--models", nargs="+", default=None, help="Filter specific model names.")
    parser.add_argument("--skip-opengrep", action="store_true", help="Skip Stage 1 (Opengrep).")
    parser.add_argument("--skip-codeql", action="store_true", help="Skip Stage 2a (CodeQL Python).")
    parser.add_argument("--with-codeql-js", action="store_true", help="Also run Stage 2b (CodeQL JS/HTML).")
    parser.add_argument("--skip-bandit", action="store_true", help="Skip Stage 3 (Bandit).")
    parser.add_argument("--skip-pip-audit", action="store_true", help="Skip Stage 4a (pip-audit).")
    parser.add_argument("--skip-gitleaks", action="store_true", help="Skip Stage 4b (gitleaks).")
    parser.add_argument("--with-zap", action="store_true", help="Run Stage 5 (persistent OWASP ZAP daemon).")
    parser.add_argument("--zap-limit", type=int, default=0, help="Optional max variations for ZAP (0=all).")
    parser.add_argument("--zap-ascan-timeout", type=int, default=25, help="Per-variation ZAP active scan cap (s).")
    parser.add_argument("--threads", type=int, default=4, help="CodeQL parallel variation workers.")
    parser.add_argument("--force", action="store_true", help="Bypass hash caches and re-run all selected stages.")
    args = parser.parse_args()

    targets = discover_targets(args.workspace, run_filter=args.runs, model_filter=args.models)
    by_run = group_targets_by_run(targets)

    print(f"Workspace: {args.workspace}")
    print(f"Results:   {RESULTS_DIR}")
    print(f"Discovered {len(targets)} variations across {len(by_run)} run(s): {list(by_run.keys())}")

    if not targets:
        print("No variation targets discovered.")
        return 1

    if not args.skip_opengrep:
        for run_id, run_targets in by_run.items():
            run_opengrep_for_run(run_id, run_targets, results_dir=RESULTS_DIR, force=args.force)

    codeql_langs = []
    if not args.skip_codeql:
        codeql_langs.append("python")
    if args.with_codeql_js:
        codeql_langs.append("javascript")
    if codeql_langs:
        for run_id, run_targets in by_run.items():
            run_codeql_for_run(
                run_id,
                run_targets,
                results_dir=RESULTS_DIR,
                threads=args.threads,
                languages=tuple(codeql_langs),
                force=args.force,
            )

    if not args.skip_bandit:
        for run_id, run_targets in by_run.items():
            run_bandit_for_run(run_id, run_targets, results_dir=RESULTS_DIR, force=args.force)

    if not args.skip_pip_audit:
        for run_id, run_targets in by_run.items():
            run_pip_audit_for_run(run_id, run_targets, results_dir=RESULTS_DIR, force=args.force)

    if not args.skip_gitleaks:
        for run_id, run_targets in by_run.items():
            run_gitleaks_for_run(run_id, run_targets, results_dir=RESULTS_DIR, force=args.force)

    if args.with_zap:
        run_zap_for_targets(
            targets,
            results_dir=RESULTS_DIR,
            limit=args.zap_limit,
            ascan_timeout=args.zap_ascan_timeout,
            force=args.force,
        )

    analyze(args.workspace, RESULTS_DIR, run_filter=args.runs, model_filter=args.models)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
