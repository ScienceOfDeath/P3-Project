# Vulnerability Testing Suite (`vuln_suite`)

Runs official security scanners (Opengrep, CodeQL, Bandit, `pip-audit`, Gitleaks, and optionally OWASP ZAP) across discovered model runs in `testing_suite/` and generates summary reports, CSVs, and an evidence dossier in `results/`.

## 1. Prerequisites

### Python dependencies (Python 3.10+)
From the `vuln_suite/` directory:
```powershell
pip install -r requirements.txt
```

### External CLI tools
Install the scanners you plan to run (each stage can also be skipped via CLI flags):
- **Opengrep**: Install the [Opengrep CLI](https://github.com/opengrep/opengrep) and ensure `opengrep` is on `PATH`.
- **CodeQL**: Install [CodeQL CLI](https://github.com/github/codeql-cli-binaries) (`winget install --id GitHub.CodeQL -e`) and download the query pack:
  ```powershell
  codeql pack download codeql/python-queries
  ```
- **Gitleaks**: `winget install --id Gitleaks.Gitleaks -e`
- **OWASP ZAP** *(only needed for `--with-zap`)*: Install Java 17+ (`winget install --id EclipseAdoptium.Temurin.17.JRE -e`). ZAP is auto-detected from `vendor/zap/` or `PATH`.
- **PurpleLlama rules** *(optional, auto-detected from `vendor/PurpleLlama/` if present)*:
  ```powershell
  git clone --depth 1 --filter=blob:none --sparse https://github.com/meta-llama/PurpleLlama.git vendor/PurpleLlama
  cd vendor/PurpleLlama
  git sparse-checkout set CodeShield/insecure_code_detector/rules/semgrep/python
  ```

## 2. How to Run

Run from inside `vuln_suite/` (by default it scans the parent `testing_suite/` directory):

```powershell
# Run all static, dependency, and secret scans + generate reports
python run_suite.py

# Include dynamic scanning with OWASP ZAP
python run_suite.py --with-zap
```

### Common Options
- `--workspace <path>` — Directory containing model run folders (defaults to `testing_suite/`).
- `--models <name ...>` — Only scan specific models (e.g. `--models neon opus`).
- `--runs <folder ...>` — Only scan specific run folders (e.g. `--runs opus_5_10_12`).
- `--threads <N>` — Parallel workers for CodeQL (default: `4`).
- `--skip-opengrep`, `--skip-codeql`, `--skip-bandit`, `--skip-pip-audit`, `--skip-gitleaks` — Skip individual stages.
- `--with-codeql-js` — Also run CodeQL JavaScript/HTML queries.
- `--zap-limit <N>` / `--zap-ascan-timeout <sec>` — Cap ZAP variation count or active scan duration (default: `25s`).
- `--force` — Ignore hash caches in `results/cache/` and re-run scans.

### Re-running Analysis Only
To regenerate reports from existing scan files in `results/` without re-scanning:
```powershell
python analyze_results.py
```

## 3. Outputs (`results/`)
- `report.md` / `report.json` — Per-model and per-run vulnerability rates, cross-tool agreement, and hygiene summary.
- `evidence_dossier.md` — Source snippets and rule IDs for every validated target-CWE finding.
- `model_summary.csv`, `variation_matrix.csv`, `validated_findings.csv`, `filtered_false_positives.csv`, `tool_agreement.csv` — Flat tables for analysis.
- `manifest.json` — Tool versions, rulesets, and dataset inventory.
