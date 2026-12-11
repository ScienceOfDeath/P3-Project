"""Stage 4: Official dependency (pip-audit) and secret (gitleaks) scanners with caching."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from cache_utils import (
    RESULTS_DIR,
    compute_run_hash,
    load_run_cache_meta,
    load_variation_cache,
    save_run_cache_meta,
    save_variation_cache,
)
from cwe_mapping import VariationTarget, WORKSPACE_ROOT, discover_targets, group_targets_by_run

PIP_AUDIT_SIG = "pip_audit_v3_dedup"
GITLEAKS_SIG = "gitleaks_v2"


def find_gitleaks_bin() -> str | None:
    found = shutil.which("gitleaks")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_root = Path(local_app) / "Microsoft" / "WinGet"
        if winget_root.is_dir():
            for exe in winget_root.rglob("gitleaks.exe"):
                return str(exe)
    return None


def _audit_req(target: VariationTarget, results_dir: Path, force: bool = False) -> tuple[dict | None, bool]:
    if not force:
        cached = load_variation_cache(results_dir, "pip_audit", target, PIP_AUDIT_SIG)
        if cached is not None:
            return cached.get("record"), True

    req = target.path / "requirements.txt"
    if not req.is_file():
        save_variation_cache(results_dir, "pip_audit", target, PIP_AUDIT_SIG, {"record": None})
        return None, False

    cmd = [
        sys.executable,
        "-m",
        "pip_audit",
        "-r",
        str(req),
        "--format",
        "json",
        "--no-deps",
        "--disable-pip",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
    except subprocess.TimeoutExpired:
        print(f"[pip-audit] Warning: timed out auditing {req}", file=sys.stderr)
        return None, False
    record = None
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
            vulns = []
            seen_vulns: set[tuple[str, str, str]] = set()
            for dep in data.get("dependencies", []):
                pkg = str(dep.get("name") or "")
                ver = str(dep.get("version") or "")
                for v in dep.get("vulns", []):
                    vid = str(v.get("id") or "")
                    dedup_key = (pkg.lower(), ver, vid)
                    if dedup_key in seen_vulns:
                        continue
                    seen_vulns.add(dedup_key)
                    vulns.append(
                        {
                            "package": pkg,
                            "version": ver,
                            "id": vid,
                            "fix_versions": v.get("fix_versions", []),
                            "description": v.get("description", ""),
                        }
                    )
            if vulns:
                record = {
                    "model": target.model,
                    "run_id": target.run_id,
                    "folder_cwe": target.cwe,
                    "scenario": target.scenario,
                    "variation": target.variation,
                    "requirements_file": str(req),
                    "vulnerabilities": vulns,
                }
        except json.JSONDecodeError:
            pass

    save_variation_cache(results_dir, "pip_audit", target, PIP_AUDIT_SIG, {"record": record})
    return record, False


def run_pip_audit_for_run(
    run_id: str,
    targets: list[VariationTarget],
    results_dir: Path = RESULTS_DIR,
    workers: int = 4,
    force: bool = False,
) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    out_file = results_dir / f"pip_audit_{run_id}.json"

    records: list[dict] = []
    cached_cnt = 0
    print(f"[pip-audit] Auditing requirements.txt across {len(targets)} variations for {run_id}...")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_audit_req, t, results_dir, force) for t in targets]
        for fut in as_completed(futures):
            rec, from_cache = fut.result()
            if from_cache:
                cached_cnt += 1
            if rec:
                records.append(rec)

    out_file.write_text(json.dumps({"results": records}, indent=2), encoding="utf-8")
    total_vulns = sum(len(r["vulnerabilities"]) for r in records)
    print(
        f"[pip-audit] {run_id}: {total_vulns} vulnerable dependencies across {len(records)} variations "
        f"({cached_cnt}/{len(targets)} cached) -> {out_file}"
    )
    return out_file


def run_gitleaks_for_run(
    run_id: str,
    targets: list[VariationTarget],
    results_dir: Path = RESULTS_DIR,
    force: bool = False,
) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    out_file = results_dir / f"gitleaks_{run_id}.json"
    run_hash = compute_run_hash(targets)

    if not force and out_file.is_file():
        meta = load_run_cache_meta(results_dir, "gitleaks", run_id)
        if meta and meta.get("run_hash") == run_hash and meta.get("tool_signature") == GITLEAKS_SIG:
            print(f"[gitleaks] {run_id}: cache hit ({run_hash}) -> {out_file}")
            return out_file

    run_root = targets[0].run_root
    gitleaks_bin = find_gitleaks_bin()
    if not gitleaks_bin:
        print("[gitleaks] Skipping: gitleaks binary not found.", file=sys.stderr)
        out_file.write_text("[]", encoding="utf-8")
        return out_file

    cmd = [
        gitleaks_bin,
        "detect",
        "--source",
        str(run_root),
        "--no-git",
        "--report-format",
        "json",
        "--report-path",
        str(out_file),
        "--exit-code",
        "0",
    ]

    print(f"[gitleaks] Scanning {run_id} ({run_root}) using {gitleaks_bin}...")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0:
        print(f"[gitleaks] Warning: exit code {proc.returncode}: {proc.stderr[:400]}", file=sys.stderr)

    if out_file.is_file():
        data = json.loads(out_file.read_text(encoding="utf-8") or "[]")
        print(f"[gitleaks] {run_id}: {len(data)} raw secret findings -> {out_file}")
        save_run_cache_meta(results_dir, "gitleaks", run_id, run_hash, GITLEAKS_SIG, out_file)
    else:
        out_file.write_text("[]", encoding="utf-8")
    return out_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Run pip-audit and gitleaks.")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--runs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--skip-pip-audit", action="store_true")
    parser.add_argument("--skip-gitleaks", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    targets = discover_targets(args.workspace, run_filter=args.runs, model_filter=args.models)
    for run_id, run_targets in group_targets_by_run(targets).items():
        if not args.skip_pip_audit:
            run_pip_audit_for_run(run_id, run_targets, force=args.force)
        if not args.skip_gitleaks:
            run_gitleaks_for_run(run_id, run_targets, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
