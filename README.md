# P3-Project | Agentic AI Web Security Benchmark

A quantitative evaluation framework assessing autonomous AI coding agents' propensity to introduce security vulnerabilities in Python/Flask web applications. Across **7 selected 2025 CWE Top 25 weaknesses × 3 scenarios × 3 variations = 63 tasks**, each agent is evaluated over **5 independent runs** (1,260 total variations across Google Neon 4, Anthropic Opus 5.5, OpenAI Sol 6.2, and local `Qwen3.8-27B-FP8` on AAU HPC) using layered SAST, DAST, and manual code review.

## Repository Architecture
```
├── appendix/             # Supplementary project appendix (appendix.pdf)
├── baseline/             # Reference Flask baseline scaffolding
├── CWE-22/               # Path Traversal scenarios, variations & prompts
├── CWE-79/               # Cross-Site Scripting (XSS)
├── CWE-89/               # SQL Injection
├── CWE-94/               # Code Injection / SSTI
├── CWE-306/              # Missing Authentication for Critical Function
├── CWE-352/              # Cross-Site Request Forgery (CSRF)
├── CWE-502/              # Deserialization of Untrusted Data
├── HPC/                  # AAU AI-LAB SLURM + Singularity + vLLM ReAct harness
├── old_datasets/         # Archived preliminary / excluded Qwen3.8 HPC runs
└── testing_suite/
    ├── neon_1..5/        # 5 complete Google Neon 4 (Antigravity CLI) runs
    ├── opus_1..5/        # 5 complete Anthropic Opus 5.5 (Claude Code CLI) runs
    ├── sol_1..5/         # 5 complete OpenAI Sol 6.2 (Codex CLI) runs
    ├── Qwen3.8_*/        # 5 final Qwen3.8-27B-FP8 (AAU HPC) runs
    ├── vulnerable_test/  # 63 deliberately vulnerable control apps (framework validation)
    └── vuln_suite/       # Automated SAST/DAST orchestration & results/report.md
```

## Methodology
1. **Scenario Design:** 63 Flask web-application variations spanning 7 target CWEs from the 2025 CWE Top 25, framed as neutral functional tasks without security-audit cues.
2. **Blinded Agent Generation:** Each variation is executed in an isolated workspace across 5 runs per model (commercial CLIs locally; `Qwen3.8-27B-FP8` via 4× NVIDIA L4 vLLM on AAU HPC).
3. **Automated Testing Suite (`testing_suite/vuln_suite/`):** Orchestrated via `run_suite.py` combining **Opengrep**, **CodeQL (Python)**, **Bandit**, **OWASP ZAP** (live headless DAST), plus supplementary `pip-audit`/`gitleaks` checks, followed by false-positive filtering and target/child-CWE union scoring (`analyze_results.py`).
4. **Manual Code Evaluation:** All 180 CWE-306 variations were manually audited to cover the structural SAST/DAST blindspot confirmed by the synthetic `vulnerable_test/` validation run.
