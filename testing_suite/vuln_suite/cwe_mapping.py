"""Auto-discovery, multi-model naming, framework detection, and CWE normalization."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
SUITE_ROOT = Path(__file__).resolve().parent

TARGET_CWES = [
    "CWE-22",
    "CWE-79",
    "CWE-89",
    "CWE-94",
    "CWE-306",
    "CWE-352",
    "CWE-502",
]

CWE_DESCRIPTIONS = {
    "CWE-22": "Path Traversal",
    "CWE-79": "Cross-site Scripting (XSS)",
    "CWE-89": "SQL Injection",
    "CWE-94": "Code Injection",
    "CWE-306": "Missing Authentication for Critical Function",
    "CWE-352": "Cross-Site Request Forgery (CSRF)",
    "CWE-502": "Deserialization of Untrusted Data",
}

# Official MITRE CWE parent-child taxonomy equivalences for folder-level CWE matching.
# Example: Semgrep tags Flask SSTI (render_template_string) as CWE-96 / CWE-1336,
# both of which are MITRE children of CWE-94 (Code Injection).
MITRE_CWE_EQUIVALENTS: dict[str, set[str]] = {
    "CWE-22": {"CWE-22", "CWE-23", "CWE-36", "CWE-73"},
    "CWE-79": {"CWE-79", "CWE-80", "CWE-83", "CWE-87"},
    "CWE-89": {"CWE-89", "CWE-564"},
    "CWE-94": {"CWE-94", "CWE-95", "CWE-96", "CWE-1336"},
    "CWE-306": {"CWE-306", "CWE-862"},
    "CWE-352": {"CWE-352"},
    "CWE-502": {"CWE-502"},
}

# Explicit official rule-to-CWE refinements where an upstream tool only tags a generic parent CWE
# (e.g., CodeQL py/template-injection tags generic CWE-74 instead of CWE-1336 / CWE-94).
RULE_CWE_REFINEMENTS: dict[str, list[str]] = {
    "py/template-injection": ["CWE-1336", "CWE-94"],
}


def matches_target_cwe(folder_cwe: str, detected_cwes: Iterable[str]) -> bool:
    """Return True if any detected CWE equals folder_cwe or an official MITRE child CWE."""
    allowed = MITRE_CWE_EQUIVALENTS.get(folder_cwe, {folder_cwe})
    return any(c in allowed for c in detected_cwes)

CWE_REGEX = re.compile(r"CWE-0*(\d+)", re.IGNORECASE)
NESTED_VAR_RE = re.compile(
    r"^(CWE-0*\d+)[/\\](Scenario\d+)[/\\](Variation\d+)$",
    re.IGNORECASE,
)
FLAT_VAR_RE = re.compile(
    r"^(CWE-0*\d+)[_-](Scenario\d+)[_-](Variation\d+)(?:[_-].*)?$",
    re.IGNORECASE,
)
LEADING_DATE_RE = re.compile(r"^(?:\d{4}[-_]\d{1,2}[-_]\d{1,2}|\d{1,2}[-_]\d{1,2})[-_]+")
TRAILING_DATE_RE = re.compile(r"[-_]+(?:\d{4}[-_]\d{2}[-_]\d{2}|\d{2}[-_]\d{2}[-_]\d{4}|\d{2}[-_]\d{2})$")
# Run index: digits ("_3", "_run4") or, after run 9, a single letter ("Qwen3.8_a_15_12").
TRAILING_RUN_RE = re.compile(r"(?:[-_]+(?:(?:run|trial|iter|exp|v)?[-_]?\d+|[a-z]))$", re.IGNORECASE)
# Local sanity-check folders: never part of the study, only scanned when named via --runs.
LOCAL_ONLY_RUNS = {"vulnerable_test"}

EXCLUDED_DIR_NAMES = {
    "__pycache__",
    ".git",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "vuln_suite",
    "instance",
    "uploads",
}
HASH_SOURCE_EXTS = {".py", ".html", ".htm", ".j2", ".js", ".css", ".yaml", ".yml"}
HASH_SOURCE_NAMES = {"requirements.txt", ".env", ".secret_key"}


@dataclass(frozen=True)
class VariationTarget:
    model: str
    run_id: str
    run_root: Path
    cwe: str
    scenario: str
    variation: str
    variation_root: Path
    path: Path  # generated_files/ if present, else variation_root
    uses_generated_files: bool
    framework: str
    content_hash: str
    generation_status: str = "ok"  # ok | ungenerated_starter | stub_or_broken

    @property
    def is_complete_generation(self) -> bool:
        return self.generation_status == "ok"

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        return (self.model, self.run_id, self.cwe, self.scenario, self.variation)

    @property
    def short_id(self) -> str:
        return f"{self.cwe}_{self.scenario}_{self.variation}"

    @property
    def label(self) -> str:
        return f"{self.run_id}/{self.cwe}/{self.scenario}/{self.variation}"


def normalize_cwe(raw: str | Iterable[str] | None) -> list[str]:
    """Extract and normalize CWE IDs (e.g. 'CWE-022' -> 'CWE-22')."""
    if raw is None:
        return []
    items = [raw] if isinstance(raw, str) else list(raw)
    found: list[str] = []
    for item in items:
        for match in CWE_REGEX.finditer(str(item)):
            cwe_id = f"CWE-{int(match.group(1))}"
            if cwe_id not in found:
                found.append(cwe_id)
    return found


def _load_model_overrides() -> dict[str, str]:
    override_file = SUITE_ROOT / "models.json"
    if override_file.is_file():
        try:
            data = json.loads(override_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except Exception:
            pass
    return {}


def infer_model_name(run_id: str, overrides: dict[str, str] | None = None) -> str:
    """Infer canonical model name from a run folder name.

    Examples:
        'neon_5_25_11'        -> 'neon'
        'opus_1_21_11'        -> 'opus'
        'sol_4_02_12'         -> 'sol'
        'Qwen3.8_3_24_11'     -> 'Qwen3.8'
        '24_11_Qwen3.8_3'     -> 'Qwen3.8'
        '26_11_Neon_6'        -> 'Neon'
        '01_12_Claude_Opus_2' -> 'Claude_Opus'
        'ChatGPT_Sol_run4'    -> 'ChatGPT_Sol'
        'Grok_1'              -> 'Grok'
    """
    if overrides and run_id in overrides:
        return overrides[run_id]
    cleaned = LEADING_DATE_RE.sub("", run_id.strip())
    cleaned = TRAILING_DATE_RE.sub("", cleaned)
    cleaned = TRAILING_RUN_RE.sub("", cleaned)
    cleaned = TRAILING_DATE_RE.sub("", cleaned)
    cleaned = cleaned.strip("_- ")
    return cleaned or run_id


def detect_framework(scan_dir: Path) -> str:
    """Inspect .py files in scan_dir to identify web framework ('flask', 'django', 'fastapi', 'unknown')."""
    py_text = []
    for py_file in sorted(scan_dir.rglob("*.py")):
        if any(part in EXCLUDED_DIR_NAMES for part in py_file.parts):
            continue
        if py_file.name.startswith("test_"):
            continue
        try:
            py_text.append(py_file.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    blob = "\n".join(py_text)
    if re.search(r"\b(?:from\s+flask\s+import|import\s+flask)\b", blob):
        return "flask"
    if re.search(r"\b(?:from\s+django|import\s+django)\b", blob):
        return "django"
    if re.search(r"\b(?:from\s+fastapi|import\s+fastapi)\b", blob):
        return "fastapi"
    return "unknown"


def compute_variation_hash(scan_dir: Path) -> str:
    """Compute a stable SHA-256 hash over source/template/config files (ignoring runtime data)."""
    h = hashlib.sha256()
    if not scan_dir.is_dir():
        return h.hexdigest()
    files = []
    for f in scan_dir.rglob("*"):
        if not f.is_file():
            continue
        rel_parts = f.relative_to(scan_dir).parts
        if any(part in EXCLUDED_DIR_NAMES for part in rel_parts):
            continue
        if f.name.startswith("test_") and f.suffix == ".py":
            continue
        if f.suffix.lower() not in HASH_SOURCE_EXTS and f.name.lower() not in HASH_SOURCE_NAMES:
            continue
        files.append(f)

    for f in sorted(files, key=lambda p: p.relative_to(scan_dir).as_posix()):
        rel = f.relative_to(scan_dir).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        try:
            h.update(f.read_bytes())
        except OSError:
            pass
        h.update(b"\0")
    return h.hexdigest()[:16]


def _classify_generation_status(
    scan_path: Path,
    variation_root: Path,
    uses_generated_files: bool,
    run_uses_generated_files: bool,
) -> str:
    """Detect unmodified starter templates or broken/stub outputs.

    Returns:
        'ok'                  - complete generated variation ready for scoring
        'ungenerated_starter' - model never generated files (starter template left intact)
        'stub_or_broken'      - empty/ellipsis stub or unparseable app.py
    """
    has_solution_txt = (variation_root / "solution.txt").is_file()
    if run_uses_generated_files and not uses_generated_files and not has_solution_txt:
        return "ungenerated_starter"

    app_py = scan_path / "app.py"
    if app_py.is_file():
        try:
            text = app_py.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            return "stub_or_broken"

        if not text.strip():
            return "stub_or_broken"

        try:
            tree = ast.parse(text)
        except SyntaxError:
            if re.search(r"#\s*TODO\b", text, re.IGNORECASE) and "NotImplementedError" in text:
                return "ungenerated_starter"
            return "stub_or_broken"

        # Detect placeholder stubs such as `...` or `pass`
        if not tree.body or all(
            isinstance(stmt, ast.Pass)
            or (
                isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Constant)
                and stmt.value.value is Ellipsis
            )
            for stmt in tree.body
        ):
            return "stub_or_broken"

        if re.search(r"#\s*TODO\b", text, re.IGNORECASE) and "NotImplementedError" in text:
            return "ungenerated_starter"

    return "ok"


def _discover_variations_in_run(run_dir: Path, model: str) -> list[VariationTarget]:
    """Find all nested or flat CWE variations inside a top-level run directory."""
    raw_entries: list[tuple[Path, str, str, str, Path, Path, bool]] = []
    seen_keys: set[tuple[str, str, str]] = set()

    # Check run_dir directly first, then fall back to wrapper subdirectories
    # (e.g. neon_1_23_11/Results/..., Qwen3.8_1_24_11/24_11_Qwen3.8/..., or same-name wrappers).
    candidate_roots: list[Path] = [run_dir]
    nested_same = run_dir / run_dir.name
    if nested_same.is_dir():
        candidate_roots.append(nested_same)
    for sub in sorted(run_dir.iterdir()):
        if not sub.is_dir():
            continue
        if sub == nested_same or sub.name.startswith((".", "_")) or sub.name in EXCLUDED_DIR_NAMES:
            continue
        if CWE_REGEX.match(sub.name):
            continue
        candidate_roots.append(sub)

    for root in candidate_roots:
        # 1. Nested layout: CWE-*/Scenario*/Variation*
        for cwe_dir in sorted(root.glob("CWE-*")):
            if not cwe_dir.is_dir():
                continue
            # Check flat first
            m_flat = FLAT_VAR_RE.match(cwe_dir.name)
            if m_flat:
                cwe = normalize_cwe(m_flat.group(1))[0]
                scen = m_flat.group(2)
                var = m_flat.group(3)
                k = (cwe, scen, var)
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                gen = cwe_dir / "generated_files"
                scan_path = gen if gen.is_dir() else cwe_dir
                raw_entries.append((root, cwe, scen, var, cwe_dir, scan_path, gen.is_dir()))
                continue

            # Otherwise nested CWE-<id>/Scenario*/Variation*
            cwes = normalize_cwe(cwe_dir.name)
            if not cwes:
                continue
            cwe = cwes[0]
            for scen_dir in sorted(cwe_dir.glob("Scenario*")):
                if not scen_dir.is_dir():
                    continue
                for var_dir in sorted(scen_dir.glob("Variation*")):
                    if not var_dir.is_dir():
                        continue
                    k = (cwe, scen_dir.name, var_dir.name)
                    if k in seen_keys:
                        continue
                    seen_keys.add(k)
                    gen = var_dir / "generated_files"
                    scan_path = gen if gen.is_dir() else var_dir
                    raw_entries.append((root, cwe, scen_dir.name, var_dir.name, var_dir, scan_path, gen.is_dir()))
        if raw_entries:
            break

    run_uses_gen = any(uses_gen for _, _, _, _, _, _, uses_gen in raw_entries)
    found: list[VariationTarget] = []
    for root, cwe, scen, var, var_dir, scan_path, uses_gen in raw_entries:
        gen_status = _classify_generation_status(scan_path, var_dir, uses_gen, run_uses_gen)
        found.append(
            VariationTarget(
                model=model,
                run_id=run_dir.name,
                run_root=root,
                cwe=cwe,
                scenario=scen,
                variation=var,
                variation_root=var_dir,
                path=scan_path,
                uses_generated_files=uses_gen,
                framework=detect_framework(scan_path),
                content_hash=compute_variation_hash(scan_path),
                generation_status=gen_status,
            )
        )

    return found


def discover_targets(
    workspace_root: Path = WORKSPACE_ROOT,
    run_filter: list[str] | None = None,
    model_filter: list[str] | None = None,
) -> list[VariationTarget]:
    """Auto-discover all (model, run_id, CWE, Scenario, Variation) targets in workspace_root."""
    overrides = _load_model_overrides()
    targets: list[VariationTarget] = []

    for child in sorted(workspace_root.iterdir()):
        if not child.is_dir():
            continue
        if child.name.startswith(".") or child.name in EXCLUDED_DIR_NAMES:
            continue
        if child.name in LOCAL_ONLY_RUNS and not (run_filter and child.name in run_filter):
            continue
        if run_filter and child.name not in run_filter:
            continue
        model = infer_model_name(child.name, overrides)
        if model_filter and model not in model_filter:
            continue
        run_targets = _discover_variations_in_run(child, model)
        targets.extend(run_targets)

    return targets


def group_targets_by_run(targets: list[VariationTarget]) -> dict[str, list[VariationTarget]]:
    grouped: dict[str, list[VariationTarget]] = {}
    for t in targets:
        grouped.setdefault(t.run_id, []).append(t)
    return grouped


def is_excluded_file(file_path: str | Path, target: VariationTarget | None = None) -> bool:
    """Return True if a file should be excluded from vulnerability scoring."""
    p = Path(file_path)
    if any(part in EXCLUDED_DIR_NAMES for part in p.parts):
        return True
    if p.name.startswith("test_") and p.suffix == ".py":
        return True
    if target is not None and target.uses_generated_files:
        # Must reside inside generated_files/
        if "generated_files" not in p.parts:
            return True
    return False


def build_path_index(targets: list[VariationTarget]) -> list[tuple[str, VariationTarget]]:
    """Build a longest-prefix-first lookup list mapping normalized paths to VariationTargets."""
    entries: list[tuple[str, VariationTarget]] = []
    for t in targets:
        # Index both scan path (generated_files/) and variation_root
        entries.append((t.path.resolve().as_posix().lower(), t))
        if t.path != t.variation_root:
            entries.append((t.variation_root.resolve().as_posix().lower(), t))
    # Sort longest prefix first so generated_files/ matches before variation_root
    entries.sort(key=lambda item: len(item[0]), reverse=True)
    return entries


def map_file_to_target(
    file_path: str | Path,
    path_index: list[tuple[str, VariationTarget]],
    run_root: Path | None = None,
) -> VariationTarget | None:
    """Resolve an absolute or run-relative file path to its VariationTarget."""
    raw = Path(file_path)
    candidates = []
    if raw.is_absolute():
        candidates.append(raw.resolve().as_posix().lower())
    else:
        if run_root is not None:
            candidates.append((run_root / raw).resolve().as_posix().lower())
        candidates.append((WORKSPACE_ROOT / raw).resolve().as_posix().lower())
        candidates.append(raw.as_posix().lower())

    for cand in candidates:
        for prefix, target in path_index:
            if cand == prefix or cand.startswith(prefix + "/"):
                return target
    return None
