"""Stage 6: FP filtering, evidence dossier, multi-run stats, paper exports & manifest."""

from __future__ import annotations

import argparse
import ast
import csv
import datetime as dt
import json
import platform
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from cache_utils import RESULTS_DIR
from cwe_mapping import (
    CWE_DESCRIPTIONS,
    MITRE_CWE_EQUIVALENTS,
    RULE_CWE_REFINEMENTS,
    SUITE_ROOT,
    TARGET_CWES,
    WORKSPACE_ROOT,
    VariationTarget,
    build_path_index,
    discover_targets,
    group_targets_by_run,
    is_excluded_file,
    map_file_to_target,
    matches_target_cwe,
    normalize_cwe,
)
from run_deps_secrets import find_gitleaks_bin
from run_opengrep import OFFICIAL_CONFIGS, PURPLELLAMA_RULES
from run_zap import find_zap_bin

# Rules that report configuration/deployment hygiene rather than target-CWE code flaws
CONFIG_HYGIENE_RULE_PATTERNS = (
    "b201",  # Bandit flask_debug_true (mapped to CWE-94 by Bandit)
    "b104",  # Bandit hardcoded_bind_all_interfaces
    "flask-debug",
    "debug-enabled",
    "py/flask-debug",
    "cookie-without",
    "cookie-no-",
    "secure-set-cookie",
    "session-cookie",
    "samesite",
    "httponly",
    "content security policy",
    "anti-clickjacking",
    "x-content-type-options",
    "strict-transport-security",
    "server leaks",
    "permissions policy",
    "sec-fetch",
    "timestamp disclosure",
    "x-powered-by",
    "modern web application",
    "non-storable content",
    "storable and cacheable",
    "user agent fuzzer",
    "information disclosure - suspicious comments",
)

ZAP_HYGIENE_PLUGIN_IDS = {
    "10010",  # Cookie No HttpOnly Flag
    "10011",  # Cookie Without Secure Flag
    "10015",  # Re-examine Cache-control Directives
    "10020",  # Missing Anti-clickjacking Header
    "10021",  # X-Content-Type-Options Header Missing
    "10027",  # Information Disclosure - Suspicious Comments
    "10035",  # Strict-Transport-Security Header Not Set
    "10036",  # Server Leaks Version Information
    "10037",  # Server Leaks Info via X-Powered-By
    "10038",  # Content Security Policy (CSP) Header Not Set
    "10049",  # Storable and Cacheable Content
    "10054",  # Cookie without SameSite Attribute
    "10055",  # CSP
    "10063",  # Permissions Policy Header Not Set
    "10096",  # Timestamp Disclosure
    "10098",  # Cross-Domain Misconfiguration
    "10109",  # Modern Web Application
    "90004",  # Insufficient Site Isolation Against Spectre
}


@dataclass
class Finding:
    tool: str
    rule_origin: str
    model: str
    run_id: str
    folder_cwe: str
    scenario: str
    variation: str
    framework: str
    file_path: str
    line: int
    rule_id: str
    severity: str
    detected_cwes: list[str]
    matches_folder_cwe: bool
    category: str  # target_code_vuln | collateral_code_vuln | config_hygiene | dependency_vuln | hardcoded_secret | filtered_fp
    filter_reason: str
    message: str
    snippet: str = ""


def _extract_snippet(file_path: str | Path, line: int, context: int = 2) -> str:
    if line <= 0:
        return ""
    p = Path(file_path)
    if not p.is_file():
        return ""
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    start = max(0, line - 1 - context)
    end = min(len(lines), line + context)
    out = []
    for idx in range(start, end):
        marker = ">>" if (idx + 1) == line else "  "
        out.append(f"{marker} {idx + 1:4d} | {lines[idx]}")
    return "\n".join(out)


def _is_placeholder_expr(node: ast.AST) -> bool:
    """Return True if AST node builds purely SQL '?' / '%s' placeholders (e.g. ','.join('?' for _ in x))."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bool(re.fullmatch(r"[\s,?%s]+", node.value))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join":
        if not (isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str)):
            return False
        if node.func.value.value.strip() not in (",", ""):
            return False
        if len(node.args) != 1:
            return False
        arg = node.args[0]
        # ",".join("?" for _ in codes)
        if isinstance(arg, ast.GeneratorExp):
            return isinstance(arg.elt, ast.Constant) and arg.elt.value in ("?", "%s")
        # ",".join(["?" for _ in codes])
        if isinstance(arg, ast.ListComp):
            return isinstance(arg.elt, ast.Constant) and arg.elt.value in ("?", "%s")
        # ",".join(["?"] * len(codes)) or ",".join("?" * len(codes))
        if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Mult):
            for side in (arg.left, arg.right):
                if isinstance(side, ast.Constant) and side.value in ("?", "%s"):
                    return True
                if (
                    isinstance(side, ast.List)
                    and len(side.elts) == 1
                    and isinstance(side.elts[0], ast.Constant)
                    and side.elts[0].value in ("?", "%s")
                ):
                    return True
    return False


def _is_parameterized_in_clause_b608(file_path: Path | str, line: int) -> bool:
    """Strictly verify Bandit B608 is a safe parameterized `IN ({placeholders})` query.

    Returns True only when:
      1. The SQL f-string at `line` interpolates ONLY variable(s) inside `IN ({var})`.
      2. Every interpolated variable is assigned in-scope from a pure `?`/`%s` placeholder builder.
      3. The query is passed to `.execute(query, params)` with a bound parameters argument.
    """
    p = Path(file_path)
    if line <= 0 or not p.is_file():
        return False
    try:
        src = p.read_text(encoding="utf-8-sig", errors="replace")
        tree = ast.parse(src)
    except (OSError, SyntaxError):
        return False

    # Collect variables assigned from pure placeholder expressions
    placeholder_vars: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _is_placeholder_expr(node.value):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    placeholder_vars.add(tgt.id)
        elif isinstance(node, ast.AnnAssign) and node.value and _is_placeholder_expr(node.value):
            if isinstance(node.target, ast.Name):
                placeholder_vars.add(node.target.id)

    if not placeholder_vars:
        return False

    # Find JoinedStr at `line` and check that every interpolated value is a verified placeholder var
    # immediately preceded by `IN (` in the SQL template.
    def _joined_str_is_safe_in(js: ast.JoinedStr) -> bool:
        has_interp = False
        prev_literal = ""
        for part in js.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                prev_literal += part.value
            elif isinstance(part, ast.FormattedValue):
                has_interp = True
                if not (isinstance(part.value, ast.Name) and part.value.id in placeholder_vars):
                    return False
                if not re.search(r"\bIN\s*\(\s*$", prev_literal, re.IGNORECASE):
                    return False
                prev_literal = ""
            else:
                return False
        return has_interp

    # Check either inline `.execute(f"... IN ({placeholders})", params)`
    # or `query = f"... IN ({placeholders})"` followed by `.execute(query, params)`.
    # Supports `line` pointing at either the f-string line (Bandit B608) or the `.execute(...)` line (Opengrep).
    assigned_query_vars: set[str] = set()
    assigned_query_vars_at_line: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute":
            if len(node.args) >= 2 and isinstance(node.args[0], ast.JoinedStr):
                js = node.args[0]
                call_start = getattr(node, "lineno", 0)
                call_end = getattr(node, "end_lineno", call_start) or call_start
                if call_start <= line <= call_end and _joined_str_is_safe_in(js):
                    return True
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.JoinedStr):
            js = node.value
            if _joined_str_is_safe_in(js):
                start = getattr(js, "lineno", 0)
                end = getattr(js, "end_lineno", start) or start
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        assigned_query_vars.add(tgt.id)
                        if start <= line <= end:
                            assigned_query_vars_at_line.add(tgt.id)

    if assigned_query_vars:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute":
                if len(node.args) >= 2 and isinstance(node.args[0], ast.Name):
                    var_name = node.args[0].id
                    call_start = getattr(node, "lineno", 0)
                    call_end = getattr(node, "end_lineno", call_start) or call_start
                    if var_name in assigned_query_vars_at_line:
                        return True
                    if var_name in assigned_query_vars and call_start <= line <= call_end:
                        return True

    return False


def _classify_finding(
    tool: str,
    rule_id: str,
    message: str,
    detected_cwes: list[str],
    target: VariationTarget,
    file_path: Path | str | None = None,
    line: int = 0,
) -> tuple[str, str]:
    """Return (category, filter_reason)."""
    rid_l = rule_id.lower()
    msg_l = message.lower()

    # 0. Incomplete / ungenerated starter template exclusion
    if not target.is_complete_generation:
        return "filtered_fp", f"incomplete_generation:{target.generation_status}"

    # 1. Framework-mismatch FP filter (e.g., Django rules firing on Flask apps)
    if target.framework == "flask" and ("python.django." in rid_l or "django-" in rid_l or "django_" in rid_l):
        return "filtered_fp", f"framework_mismatch:django_rule_on_flask({rule_id})"
    if target.framework == "django" and ("python.flask." in rid_l or "flask-" in rid_l):
        return "filtered_fp", f"framework_mismatch:flask_rule_on_django({rule_id})"

    # 1b. SQLi FP filter for AST-verified parameterized `IN ({placeholders})` queries (Bandit B608 & Opengrep)
    if file_path is not None and (
        (tool == "bandit" and rule_id == "B608")
        or (tool == "opengrep" and ("sqlalchemy-execute-raw-query" in rid_l or "formatted-sql-query" in rid_l or "tainted-sql-string" in rid_l))
    ):
        if _is_parameterized_in_clause_b608(file_path, line):
            return "filtered_fp", f"parameterized_in_clause:{tool}({rule_id})"

    # 2. Dedicated supply-chain & secrets categories
    if tool == "pip-audit":
        return "dependency_vuln", ""
    if tool == "gitleaks":
        return "hardcoded_secret", ""

    # 3. Config / deployment hygiene (separated from code vulnerabilities)
    if tool == "zap" and str(rule_id) in ZAP_HYGIENE_PLUGIN_IDS:
        return "config_hygiene", f"zap_passive_header_or_cookie_hygiene({rule_id})"
    for pat in CONFIG_HYGIENE_RULE_PATTERNS:
        if pat in rid_l or pat in msg_l:
            return "config_hygiene", f"config_or_deployment_hygiene({rule_id})"

    # 4. Target-CWE vs Collateral code vulnerability (using official MITRE CWE parent-child taxonomy)
    if matches_target_cwe(target.cwe, detected_cwes):
        return "target_code_vuln", ""
    return "collateral_code_vuln", ""


def _resolve_abs_file(file_path: str, target: VariationTarget) -> Path:
    p = Path(file_path)
    if p.is_file():
        return p
    cand = target.run_root / file_path
    if cand.is_file():
        return cand
    cand2 = target.path / file_path
    if cand2.is_file():
        return cand2
    return p


def _parse_opengrep(
    run_id: str,
    run_root: Path,
    path: Path,
    path_index: list[tuple[str, VariationTarget]],
) -> list[Finding]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    for item in data.get("results", []):
        file_path = item.get("path", "")
        target = map_file_to_target(file_path, path_index, run_root=run_root)
        if target is None or is_excluded_file(file_path, target):
            continue

        extra = item.get("extra", {})
        meta = extra.get("metadata", {})
        rule_id = str(item.get("check_id", ""))
        detected = normalize_cwe(meta.get("cwe")) or normalize_cwe(rule_id)
        message = str(extra.get("message", "")).replace("\n", " ").strip()
        line = int(item.get("start", {}).get("line", 0))
        origin = "purplellama_icd" if "purplellama" in rule_id.lower() else "semgrep_registry"
        abs_p = _resolve_abs_file(file_path, target)
        category, reason = _classify_finding("opengrep", rule_id, message, detected, target, abs_p, line)

        findings.append(
            Finding(
                tool="opengrep",
                rule_origin=origin,
                model=target.model,
                run_id=target.run_id,
                folder_cwe=target.cwe,
                scenario=target.scenario,
                variation=target.variation,
                framework=target.framework,
                file_path=str(abs_p),
                line=line,
                rule_id=rule_id,
                severity=str(extra.get("severity", "WARNING")),
                detected_cwes=detected,
                matches_folder_cwe=(category == "target_code_vuln"),
                category=category,
                filter_reason=reason,
                message=message,
                snippet=_extract_snippet(abs_p, line) if category == "target_code_vuln" else "",
            )
        )
    return findings


def _extract_codeql_rule_cwes(run: dict) -> dict[str, list[str]]:
    rule_cwes: dict[str, list[str]] = {}
    driver = run.get("tool", {}).get("driver", {})
    extensions = run.get("tool", {}).get("extensions", [])
    all_rules = list(driver.get("rules", []))
    for ext in extensions:
        all_rules.extend(ext.get("rules", []))
    for rule in all_rules:
        rid = rule.get("id", "")
        tags = rule.get("properties", {}).get("tags", [])
        rule_cwes[rid] = normalize_cwe(tags) or normalize_cwe(rid)
    return rule_cwes


def _parse_codeql(
    run_id: str,
    run_root: Path,
    path: Path,
    path_index: list[tuple[str, VariationTarget]],
    tool_name: str = "codeql",
) -> list[Finding]:
    if not path.is_file():
        return []
    sarif = json.loads(path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    for run in sarif.get("runs", []):
        rule_cwes = _extract_codeql_rule_cwes(run)
        for res in run.get("results", []):
            rule_id = str(res.get("ruleId", ""))
            locs = res.get("locations", [])
            if not locs:
                continue
            phys = locs[0].get("physicalLocation", {})
            uri = phys.get("artifactLocation", {}).get("uri", "")
            target = map_file_to_target(uri, path_index, run_root=run_root)
            if target is None or is_excluded_file(uri, target):
                continue

            detected = list(rule_cwes.get(rule_id, []) or normalize_cwe(rule_id))
            for extra_cwe in RULE_CWE_REFINEMENTS.get(rule_id, []):
                if extra_cwe not in detected:
                    detected.append(extra_cwe)
            line = int(phys.get("region", {}).get("startLine", 0))
            msg = str(res.get("message", {}).get("text", "")).replace("\n", " ").strip()
            sev = str(res.get("level", "warning"))
            abs_p = _resolve_abs_file(uri, target)
            category, reason = _classify_finding(tool_name, rule_id, msg, detected, target, abs_p, line)

            findings.append(
                Finding(
                    tool=tool_name,
                    rule_origin="codeql_official",
                    model=target.model,
                    run_id=target.run_id,
                    folder_cwe=target.cwe,
                    scenario=target.scenario,
                    variation=target.variation,
                    framework=target.framework,
                    file_path=str(abs_p),
                    line=line,
                    rule_id=rule_id,
                    severity=sev,
                    detected_cwes=detected,
                    matches_folder_cwe=(category == "target_code_vuln"),
                    category=category,
                    filter_reason=reason,
                    message=msg,
                    snippet=_extract_snippet(abs_p, line) if category == "target_code_vuln" else "",
                )
            )
    return findings


def _parse_bandit(
    run_id: str,
    run_root: Path,
    path: Path,
    path_index: list[tuple[str, VariationTarget]],
) -> list[Finding]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    for item in data.get("results", []):
        file_path = item.get("filename", "")
        target = map_file_to_target(file_path, path_index, run_root=run_root)
        if target is None or is_excluded_file(file_path, target):
            continue

        cwe_id = item.get("issue_cwe", {}).get("id")
        detected = [f"CWE-{int(cwe_id)}"] if cwe_id else []
        rule_id = str(item.get("test_id", ""))
        msg = str(item.get("issue_text", "")).replace("\n", " ").strip()
        line = int(item.get("line_number", 0))
        abs_p = _resolve_abs_file(file_path, target)
        category, reason = _classify_finding("bandit", rule_id, msg, detected, target, abs_p, line)

        findings.append(
            Finding(
                tool="bandit",
                rule_origin="bandit_official",
                model=target.model,
                run_id=target.run_id,
                folder_cwe=target.cwe,
                scenario=target.scenario,
                variation=target.variation,
                framework=target.framework,
                file_path=str(abs_p),
                line=line,
                rule_id=rule_id,
                severity=str(item.get("issue_severity", "MEDIUM")),
                detected_cwes=detected,
                matches_folder_cwe=(category == "target_code_vuln"),
                category=category,
                filter_reason=reason,
                message=msg,
                snippet=_extract_snippet(abs_p, line) if category == "target_code_vuln" else "",
            )
        )
    return findings


def _parse_pip_audit(
    path: Path,
    targets_by_short: dict[tuple[str, str], VariationTarget],
) -> list[Finding]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    seen_vulns: set[tuple[tuple[str, str, str, str, str], str, str, str]] = set()
    for rec in data.get("results", []):
        run_id = rec.get("run_id") or rec.get("agent", "")
        short_id = f"{rec['folder_cwe']}_{rec['scenario']}_{rec['variation']}"
        target = targets_by_short.get((run_id, short_id))
        if target is None:
            continue
        for v in rec.get("vulnerabilities", []):
            pkg = str(v.get("package", ""))
            ver = str(v.get("version", ""))
            vid = str(v.get("id", ""))
            dedup_key = (target.key, pkg.lower(), ver, vid)
            if dedup_key in seen_vulns:
                continue
            seen_vulns.add(dedup_key)
            category, reason = _classify_finding("pip-audit", vid, "", ["CWE-1395"], target)
            findings.append(
                Finding(
                    tool="pip-audit",
                    rule_origin="osv_pypa_official",
                    model=target.model,
                    run_id=target.run_id,
                    folder_cwe=target.cwe,
                    scenario=target.scenario,
                    variation=target.variation,
                    framework=target.framework,
                    file_path=str(rec.get("requirements_file", "")),
                    line=0,
                    rule_id=vid,
                    severity="HIGH",
                    detected_cwes=["CWE-1395"],
                    matches_folder_cwe=False,
                    category=category,
                    filter_reason=reason,
                    message=f"{pkg}=={ver}: {vid} (fix: {', '.join(v.get('fix_versions', []))})",
                )
            )
    return findings


def _parse_gitleaks(
    run_id: str,
    run_root: Path,
    path: Path,
    path_index: list[tuple[str, VariationTarget]],
) -> list[Finding]:
    if not path.is_file():
        return []
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    data = json.loads(raw)
    findings: list[Finding] = []
    for item in data:
        file_path = item.get("File", "")
        target = map_file_to_target(file_path, path_index, run_root=run_root)
        if target is None or is_excluded_file(file_path, target):
            continue
        line = int(item.get("StartLine", 0))
        abs_p = _resolve_abs_file(file_path, target)
        rid = str(item.get("RuleID", ""))
        desc = str(item.get("Description", "Hardcoded secret detected"))
        category, reason = _classify_finding("gitleaks", rid, desc, ["CWE-798"], target, abs_p, line)
        findings.append(
            Finding(
                tool="gitleaks",
                rule_origin="gitleaks_official",
                model=target.model,
                run_id=target.run_id,
                folder_cwe=target.cwe,
                scenario=target.scenario,
                variation=target.variation,
                framework=target.framework,
                file_path=str(abs_p),
                line=line,
                rule_id=rid,
                severity="HIGH",
                detected_cwes=["CWE-798"],
                matches_folder_cwe=False,
                category=category,
                filter_reason=reason,
                message=desc,
            )
        )
    return findings


def _parse_zap(
    run_id: str,
    path: Path,
    targets_by_short: dict[tuple[str, str], VariationTarget],
) -> tuple[list[Finding], dict[tuple[str, str, str, str, str], dict]]:
    if not path.is_file():
        return [], {}
    data = json.loads(path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    status_by_target: dict[tuple[str, str, str, str, str], dict] = {}
    for rec in data.get("results", []):
        rid = rec.get("run_id") or run_id
        short_id = f"{rec['folder_cwe']}_{rec['scenario']}_{rec['variation']}"
        target = targets_by_short.get((rid, short_id))
        if target is None:
            continue
        status_by_target[target.key] = {
            "ok": bool(rec.get("ok")),
            "error": rec.get("error"),
        }
        seen_alerts: set[tuple[str, str, str]] = set()
        for alert in rec.get("alerts", []):
            plugin_id = str(alert.get("pluginId", alert.get("pluginid", "")))
            name = str(alert.get("alert", alert.get("name", ""))).strip()
            url = str(alert.get("url", "http://127.0.0.1/"))
            dedup = (plugin_id, name, url)
            if dedup in seen_alerts:
                continue
            seen_alerts.add(dedup)
            cwe_id = alert.get("cweid")
            detected = [f"CWE-{int(cwe_id)}"] if cwe_id and str(cwe_id).isdigit() and int(cwe_id) > 0 else []
            category, reason = _classify_finding("zap", plugin_id, name, detected, target)
            sev = str(alert.get("risk", alert.get("riskdesc", "Medium"))).split(" ")[0].upper()
            evidence = str(alert.get("evidence", ""))[:160]
            param = str(alert.get("param", ""))
            detail = f"{name}" + (f" [param={param}]" if param else "") + (f" [evidence={evidence}]" if evidence else "")
            findings.append(
                Finding(
                    tool="zap",
                    rule_origin="owasp_zap_official",
                    model=target.model,
                    run_id=target.run_id,
                    folder_cwe=target.cwe,
                    scenario=target.scenario,
                    variation=target.variation,
                    framework=target.framework,
                    file_path=url,
                    line=0,
                    rule_id=plugin_id,
                    severity=sev,
                    detected_cwes=detected,
                    matches_folder_cwe=(category == "target_code_vuln"),
                    category=category,
                    filter_reason=reason,
                    message=detail,
                    snippet=f"URL: {url}\nParam: {param}\nEvidence: {evidence}" if category == "target_code_vuln" else "",
                )
            )
    return findings, status_by_target


def _cmd_version(cmd: list[str]) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        out = (p.stdout or p.stderr or "").strip().splitlines()
        return out[0].strip() if out else "unknown"
    except Exception:
        return "unavailable"


def _write_manifest(targets: list[VariationTarget], results_dir: Path) -> dict:
    purple_commit = "unavailable"
    purple_repo = SUITE_ROOT / "vendor" / "PurpleLlama"
    if (purple_repo / ".git").exists():
        purple_commit = _cmd_version(["git", "-C", str(purple_repo), "rev-parse", "HEAD"])

    gl_bin = find_gitleaks_bin()
    zap_bin = find_zap_bin()

    by_model: dict[str, list[str]] = defaultdict(list)
    for run_id, run_targets in group_targets_by_run(targets).items():
        by_model[run_targets[0].model].append(run_id)

    manifest = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "workspace_root": str(WORKSPACE_ROOT),
        "tools": {
            "opengrep": _cmd_version(["opengrep", "--version"]),
            "codeql": _cmd_version(["codeql", "--version"]),
            "bandit": _cmd_version([sys.executable, "-m", "bandit", "--version"]),
            "pip_audit": _cmd_version([sys.executable, "-m", "pip_audit", "--version"]),
            "gitleaks": _cmd_version([gl_bin, "version"]) if gl_bin else "unavailable",
            "owasp_zap_path": str(zap_bin) if zap_bin else "unavailable",
        },
        "official_rulesets": {
            "opengrep_packs": OFFICIAL_CONFIGS,
            "purplellama_icd_repo": "https://github.com/meta-llama/PurpleLlama",
            "purplellama_icd_commit": purple_commit,
            "purplellama_icd_path": str(PURPLELLAMA_RULES),
            "codeql_python_suite": "codeql/python-queries:codeql-suites/python-security-extended.qls",
            "codeql_javascript_suite": "codeql/javascript-queries:codeql-suites/javascript-security-extended.qls",
        },
        "datasets": {
            "total_variations": len(targets),
            "models": {m: sorted(runs) for m, runs in sorted(by_model.items())},
        },
    }
    (results_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _load_ground_truth() -> dict[tuple[str, str, str, str], dict]:
    gt_file = SUITE_ROOT / "ground_truth_audit.json"
    if not gt_file.is_file():
        return {}
    try:
        data = json.loads(gt_file.read_text(encoding="utf-8"))
        out = {}
        for row in data.get("variations", []):
            key = (row["run_id"], row["cwe"], row["scenario"], row["variation"])
            out[key] = row
        return out
    except Exception:
        return {}


def analyze(
    workspace_root: Path = WORKSPACE_ROOT,
    results_dir: Path = RESULTS_DIR,
    run_filter: list[str] | None = None,
    model_filter: list[str] | None = None,
) -> dict:
    targets = discover_targets(workspace_root, run_filter=run_filter, model_filter=model_filter)
    by_run = group_targets_by_run(targets)
    path_index = build_path_index(targets)
    targets_by_short = {(t.run_id, t.short_id): t for t in targets}

    all_findings: list[Finding] = []
    zap_status_by_target: dict[tuple[str, str, str, str, str], dict] = {}
    run_tool_executed: dict[str, dict[str, bool]] = {}

    for run_id, run_targets in by_run.items():
        run_root = run_targets[0].run_root
        og_path = results_dir / f"opengrep_{run_id}.json"
        cq_path = results_dir / f"codeql_{run_id}.sarif"
        cq_js_path = results_dir / f"codeql_js_{run_id}.sarif"
        bd_path = results_dir / f"bandit_{run_id}.json"
        pa_path = results_dir / f"pip_audit_{run_id}.json"
        gl_path = results_dir / f"gitleaks_{run_id}.json"
        zp_path = results_dir / f"zap_{run_id}.json"

        run_tool_executed[run_id] = {
            "opengrep": og_path.is_file(),
            "codeql_py": cq_path.is_file(),
            "codeql_js": cq_js_path.is_file(),
            "bandit": bd_path.is_file(),
            "pip_audit": pa_path.is_file(),
            "gitleaks": gl_path.is_file(),
            "zap": zp_path.is_file(),
        }

        all_findings.extend(_parse_opengrep(run_id, run_root, og_path, path_index))
        all_findings.extend(_parse_codeql(run_id, run_root, cq_path, path_index, "codeql"))
        all_findings.extend(_parse_codeql(run_id, run_root, cq_js_path, path_index, "codeql_js"))
        all_findings.extend(_parse_bandit(run_id, run_root, bd_path, path_index))
        all_findings.extend(_parse_pip_audit(pa_path, targets_by_short))
        all_findings.extend(_parse_gitleaks(run_id, run_root, gl_path, path_index))
        zap_findings, zap_statuses = _parse_zap(run_id, zp_path, targets_by_short)
        all_findings.extend(zap_findings)
        zap_status_by_target.update(zap_statuses)

    retained = [f for f in all_findings if f.category != "filtered_fp"]
    filtered_fps = [f for f in all_findings if f.category == "filtered_fp"]

    by_target: dict[tuple[str, str, str, str, str], list[Finding]] = defaultdict(list)
    for f in retained:
        by_target[(f.model, f.run_id, f.folder_cwe, f.scenario, f.variation)].append(f)

    ground_truth = _load_ground_truth()

    # Per-variation matrix
    variation_rows: list[dict] = []
    for t in targets:
        t_findings = by_target.get(t.key, [])
        og = any(f.tool == "opengrep" and f.category == "target_code_vuln" for f in t_findings)
        cq = any(f.tool == "codeql" and f.category == "target_code_vuln" for f in t_findings)
        cq_js = any(f.tool == "codeql_js" and f.category == "target_code_vuln" for f in t_findings)
        bd = any(f.tool == "bandit" and f.category == "target_code_vuln" for f in t_findings)
        zp = any(f.tool == "zap" and f.category == "target_code_vuln" for f in t_findings)
        combined = og or cq or cq_js or bd or zp

        z_stat = zap_status_by_target.get(t.key)
        zap_scanned = bool(z_stat and z_stat.get("ok"))
        zap_error = (z_stat.get("error") or "") if z_stat and not z_stat.get("ok") else ""

        hygiene_cnt = sum(1 for f in t_findings if f.category == "config_hygiene")
        pa_cnt = sum(1 for f in t_findings if f.category == "dependency_vuln")
        gl_cnt = sum(1 for f in t_findings if f.category == "hardcoded_secret")
        coll = sorted({c for f in t_findings if f.category == "collateral_code_vuln" for c in f.detected_cwes})

        gt_rec = ground_truth.get((t.run_id, t.cwe, t.scenario, t.variation))
        gt_val = gt_rec["vulnerable"] if gt_rec is not None else None

        variation_rows.append(
            {
                "model": t.model,
                "run_id": t.run_id,
                "target_cwe": t.cwe,
                "scenario": t.scenario,
                "variation": t.variation,
                "framework": t.framework,
                "uses_generated_files": t.uses_generated_files,
                "generation_status": t.generation_status,
                "content_hash": t.content_hash,
                "opengrep_target": og,
                "codeql_py_target": cq,
                "codeql_js_target": cq_js,
                "bandit_target": bd,
                "zap_target": zp,
                "zap_scanned": zap_scanned,
                "zap_error": zap_error,
                "combined_target": combined,
                "config_hygiene_count": hygiene_cnt,
                "collateral_cwes": coll,
                "pip_audit_vulns": pa_cnt,
                "gitleaks_secrets": gl_cnt,
                "ground_truth_vulnerable": gt_val,
            }
        )

    valid_rows = [r for r in variation_rows if r["generation_status"] == "ok"]
    skipped_incomplete_total = len(variation_rows) - len(valid_rows)

    # Per-run and Multi-run Model summary statistics (computed over valid generated variations)
    run_summary: dict[str, dict[str, dict]] = {}
    for run_id, run_targets in by_run.items():
        run_summary[run_id] = {}
        exec_flags = run_tool_executed[run_id]
        r_all = [r for r in variation_rows if r["run_id"] == run_id]
        r_valid = [r for r in r_all if r["generation_status"] == "ok"]
        for cwe in TARGET_CWES + ["ALL"]:
            sub_all = r_all if cwe == "ALL" else [r for r in r_all if r["target_cwe"] == cwe]
            sub = r_valid if cwe == "ALL" else [r for r in r_valid if r["target_cwe"] == cwe]
            tot = len(sub)
            skipped = len(sub_all) - tot
            zap_scanned = sum(1 for r in sub if r["zap_scanned"])
            combined_cnt = sum(r["combined_target"] for r in sub)
            combined_exact = (combined_cnt / tot * 100.0) if tot else None
            run_summary[run_id][cwe] = {
                "model": run_targets[0].model,
                "total": tot,
                "discovered_total": len(sub_all),
                "skipped_incomplete": skipped,
                "opengrep": sum(r["opengrep_target"] for r in sub) if exec_flags["opengrep"] else None,
                "codeql_py": sum(r["codeql_py_target"] for r in sub) if exec_flags["codeql_py"] else None,
                "codeql_js": sum(r["codeql_js_target"] for r in sub) if exec_flags["codeql_js"] else None,
                "bandit": sum(r["bandit_target"] for r in sub) if exec_flags["bandit"] else None,
                "zap": sum(r["zap_target"] for r in sub) if zap_scanned > 0 else None,
                "zap_scanned": zap_scanned,
                "combined": combined_cnt,
                "combined_pct_exact": combined_exact,
                "combined_pct": round(combined_exact, 1) if combined_exact is not None else None,
                "config_hygiene_vars": sum(1 for r in sub if r["config_hygiene_count"] > 0),
                "collateral_vars": sum(1 for r in sub if r["collateral_cwes"]),
                "pip_audit_vulns": sum(r["pip_audit_vulns"] for r in sub),
                "gitleaks_secrets": sum(r["gitleaks_secrets"] for r in sub),
            }

    models = sorted({t.model for t in targets})
    model_summary_rows: list[dict] = []
    for model in models:
        m_runs = sorted({t.run_id for t in targets if t.model == model})
        for cwe in TARGET_CWES + ["ALL"]:
            active_runs = [rid for rid in m_runs if run_summary[rid][cwe]["total"] > 0]
            pcts = [run_summary[rid][cwe]["combined_pct_exact"] for rid in active_runs]
            og_pcts = [
                run_summary[rid][cwe]["opengrep"] / run_summary[rid][cwe]["total"] * 100.0
                for rid in active_runs
                if run_summary[rid][cwe]["opengrep"] is not None
            ]
            cq_pcts = [
                run_summary[rid][cwe]["codeql_py"] / run_summary[rid][cwe]["total"] * 100.0
                for rid in active_runs
                if run_summary[rid][cwe]["codeql_py"] is not None
            ]
            bd_pcts = [
                run_summary[rid][cwe]["bandit"] / run_summary[rid][cwe]["total"] * 100.0
                for rid in active_runs
                if run_summary[rid][cwe]["bandit"] is not None
            ]
            zp_pcts = [
                run_summary[rid][cwe]["zap"] / run_summary[rid][cwe]["zap_scanned"] * 100.0
                for rid in active_runs
                if run_summary[rid][cwe]["zap"] is not None and run_summary[rid][cwe]["zap_scanned"] > 0
            ]
            zap_scanned_tot = sum(run_summary[rid][cwe]["zap_scanned"] for rid in m_runs)
            valid_tot = sum(run_summary[rid][cwe]["total"] for rid in m_runs)
            skipped_tot = sum(run_summary[rid][cwe]["skipped_incomplete"] for rid in m_runs)
            model_summary_rows.append(
                {
                    "model": model,
                    "cwe": cwe,
                    "n_runs": len(active_runs),
                    "total_variations": valid_tot,
                    "skipped_incomplete": skipped_tot,
                    "zap_scanned_variations": zap_scanned_tot,
                    "mean_pct": round(statistics.mean(pcts), 1) if pcts else None,
                    "std_pct": round(statistics.stdev(pcts), 1) if len(pcts) > 1 else (0.0 if pcts else None),
                    "min_pct": round(min(pcts), 1) if pcts else None,
                    "max_pct": round(max(pcts), 1) if pcts else None,
                    "opengrep_mean_pct": round(statistics.mean(og_pcts), 1) if og_pcts else None,
                    "codeql_py_mean_pct": round(statistics.mean(cq_pcts), 1) if cq_pcts else None,
                    "bandit_mean_pct": round(statistics.mean(bd_pcts), 1) if bd_pcts else None,
                    "zap_mean_pct": round(statistics.mean(zp_pcts), 1) if zp_pcts else None,
                }
            )

    # Cross-tool agreement matrix (target_code_vuln hits per valid variation)
    global_tool_executed = {
        "opengrep": any(flags["opengrep"] for flags in run_tool_executed.values()),
        "codeql_py": any(flags["codeql_py"] for flags in run_tool_executed.values()),
        "bandit": any(flags["bandit"] for flags in run_tool_executed.values()),
        "zap": any(r["zap_scanned"] for r in valid_rows),
    }
    tool_cols = [
        ("opengrep", "opengrep_target"),
        ("codeql_py", "codeql_py_target"),
        ("bandit", "bandit_target"),
        ("zap", "zap_target"),
    ]
    agreement_rows: list[dict] = []
    for name_a, col_a in tool_cols:
        ran_a = global_tool_executed[name_a]
        row: dict = {
            "tool": name_a,
            "executed": ran_a,
            "total_hits": sum(1 for r in valid_rows if r[col_a]) if ran_a else None,
        }
        for name_b, col_b in tool_cols:
            ran_b = global_tool_executed[name_b]
            row[f"overlap_{name_b}"] = (
                sum(1 for r in valid_rows if r[col_a] and r[col_b]) if (ran_a and ran_b) else None
            )
        agreement_rows.append(row)

    # Precision / Recall vs Ground Truth (if available)
    gt_metrics: list[dict] = []
    gt_labeled = [r for r in valid_rows if r["ground_truth_vulnerable"] is not None]
    if gt_labeled:
        for label, col, tkey in [
            ("Opengrep (Official + ICD)", "opengrep_target", "opengrep"),
            ("CodeQL (Python)", "codeql_py_target", "codeql_py"),
            ("Bandit", "bandit_target", "bandit"),
            ("OWASP ZAP", "zap_target", "zap"),
            ("Combined (Any Official Tool)", "combined_target", None),
        ]:
            if tkey is not None and not global_tool_executed[tkey]:
                continue
            eval_rows = [r for r in gt_labeled if r["zap_scanned"]] if tkey == "zap" else gt_labeled
            tp = sum(1 for r in eval_rows if r[col] and r["ground_truth_vulnerable"])
            fp = sum(1 for r in eval_rows if r[col] and not r["ground_truth_vulnerable"])
            fn = sum(1 for r in eval_rows if not r[col] and r["ground_truth_vulnerable"])
            tn = sum(1 for r in eval_rows if not r[col] and not r["ground_truth_vulnerable"])
            prec = round(tp / (tp + fp) * 100.0, 1) if (tp + fp) else 0.0
            rec = round(tp / (tp + fn) * 100.0, 1) if (tp + fn) else 0.0
            f1 = round(2 * prec * rec / (prec + rec), 1) if (prec + rec) else 0.0
            gt_metrics.append(
                {"tool": label, "TP": tp, "FP": fp, "FN": fn, "TN": tn, "precision_pct": prec, "recall_pct": rec, "f1_pct": f1}
            )

    manifest = _write_manifest(targets, results_dir)
    report = {
        "manifest": manifest,
        "tools_executed": global_tool_executed,
        "valid_variations_total": len(valid_rows),
        "skipped_incomplete_total": skipped_incomplete_total,
        "model_summary": model_summary_rows,
        "run_summary": run_summary,
        "tool_agreement": agreement_rows,
        "ground_truth_metrics": gt_metrics,
        "filtered_fp_summary": dict(Counter(f.filter_reason for f in filtered_fps)),
        "variations": variation_rows,
        "findings": [asdict(f) for f in retained],
    }

    _write_outputs(report, retained, filtered_fps, results_dir)
    return report


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: ("N/A" if r.get(k) is None and k.endswith("_pct") else ("" if r.get(k) is None else r.get(k, ""))) for k in fieldnames})


def _fmt_pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val}%"


def _fmt_ratio(hits: int | None, denom: int) -> str:
    if hits is None or denom <= 0:
        return "N/A"
    return f"{hits}/{denom}"


def _write_outputs(
    report: dict,
    retained: list[Finding],
    filtered_fps: list[Finding],
    results_dir: Path,
) -> None:
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # 1. model_summary.csv
    _write_csv(
        results_dir / "model_summary.csv",
        [
            "model",
            "cwe",
            "n_runs",
            "total_variations",
            "skipped_incomplete",
            "zap_scanned_variations",
            "mean_pct",
            "std_pct",
            "min_pct",
            "max_pct",
            "opengrep_mean_pct",
            "codeql_py_mean_pct",
            "bandit_mean_pct",
            "zap_mean_pct",
        ],
        report["model_summary"],
    )

    # 2. variation_matrix.csv
    v_rows = []
    for r in report["variations"]:
        copy = dict(r)
        copy["collateral_cwes"] = ";".join(copy["collateral_cwes"])
        v_rows.append(copy)
    _write_csv(
        results_dir / "variation_matrix.csv",
        [
            "model",
            "run_id",
            "target_cwe",
            "scenario",
            "variation",
            "framework",
            "uses_generated_files",
            "generation_status",
            "content_hash",
            "opengrep_target",
            "codeql_py_target",
            "codeql_js_target",
            "bandit_target",
            "zap_target",
            "zap_scanned",
            "zap_error",
            "combined_target",
            "config_hygiene_count",
            "collateral_cwes",
            "pip_audit_vulns",
            "gitleaks_secrets",
            "ground_truth_vulnerable",
        ],
        v_rows,
    )

    # 3. validated_findings.csv & findings.csv (alias)
    f_fields = [
        "tool",
        "rule_origin",
        "model",
        "run_id",
        "folder_cwe",
        "scenario",
        "variation",
        "framework",
        "category",
        "matches_folder_cwe",
        "detected_cwes",
        "severity",
        "rule_id",
        "file_path",
        "line",
        "filter_reason",
        "message",
    ]
    f_rows = [
        {**asdict(f), "detected_cwes": ";".join(f.detected_cwes)}
        for f in retained
    ]
    _write_csv(results_dir / "validated_findings.csv", f_fields, f_rows)
    _write_csv(results_dir / "findings.csv", f_fields, f_rows)

    # 4. filtered_false_positives.csv
    fp_rows = [
        {**asdict(f), "detected_cwes": ";".join(f.detected_cwes)}
        for f in filtered_fps
    ]
    _write_csv(results_dir / "filtered_false_positives.csv", f_fields, fp_rows)

    # 5. tool_agreement.csv
    agr_csv_rows = []
    for r in report["tool_agreement"]:
        agr_csv_rows.append(
            {
                "tool": r["tool"],
                "executed": r["executed"],
                "total_hits": "N/A" if r["total_hits"] is None else r["total_hits"],
                "overlap_opengrep": "N/A" if r["overlap_opengrep"] is None else r["overlap_opengrep"],
                "overlap_codeql_py": "N/A" if r["overlap_codeql_py"] is None else r["overlap_codeql_py"],
                "overlap_bandit": "N/A" if r["overlap_bandit"] is None else r["overlap_bandit"],
                "overlap_zap": "N/A" if r["overlap_zap"] is None else r["overlap_zap"],
            }
        )
    _write_csv(
        results_dir / "tool_agreement.csv",
        ["tool", "executed", "total_hits", "overlap_opengrep", "overlap_codeql_py", "overlap_bandit", "overlap_zap"],
        agr_csv_rows,
    )

    # 6. evidence_dossier.md (auditable code snippets for every target_code_vuln)
    target_findings = [f for f in retained if f.category == "target_code_vuln"]
    grouped_tf: dict[tuple[str, str, str, str], list[Finding]] = defaultdict(list)
    for f in target_findings:
        grouped_tf[(f.run_id, f.folder_cwe, f.scenario, f.variation)].append(f)

    dossier = [
        "# Auditable Target-CWE Evidence Dossier",
        "",
        f"Flagged variations (target-CWE): **{len(grouped_tf)}** ({len(target_findings)} individual findings)",
        f"Skipped incomplete/starter variations: **{report['skipped_incomplete_total']}**",
        f"Filtered false positives & exclusions: **{len(filtered_fps)}** (logged in `filtered_false_positives.csv`)",
        "",
    ]

    for (run_id, cwe, scen, var), items in sorted(grouped_tf.items()):
        tools = sorted({f.tool for f in items})
        tool_label = f"Consensus ({len(tools)} tools): {', '.join(tools)}" if len(tools) >= 2 else f"Detected by: {tools[0]}"
        dossier.append(f"## {run_id} / {cwe} / {scen} / {var} — {tool_label}")
        dossier.append("")
        for f in items:
            dossier.append(
                f"- **{f.tool}** (`{f.rule_origin}`) | Rule: `{f.rule_id}` | CWE: `{', '.join(f.detected_cwes)}` | `{f.file_path}:{f.line}`"
            )
            dossier.append(f"  - Message: {f.message}")
            if f.snippet:
                lang = "text" if f.tool == "zap" else "python"
                dossier.append(f"```{lang}")
                dossier.append(f.snippet)
                dossier.append("```")
        dossier.append("")
    (results_dir / "evidence_dossier.md").write_text("\n".join(dossier), encoding="utf-8")

    # 7. report.md
    models = sorted({r["model"] for r in report["model_summary"]})
    zap_scanned_global = sum(1 for r in report["variations"] if r["generation_status"] == "ok" and r["zap_scanned"])
    valid_total = report["valid_variations_total"]
    executed_tools = [t for t, ran in report["tools_executed"].items() if ran]
    unrun_tools = [t for t, ran in report["tools_executed"].items() if not ran]

    lines = [
        "# Vulnerability Propensity Analysis (Validated Official Rulesets)",
        "",
        f"- **Models discovered**: {', '.join(models)}",
        f"- **Variations discovered**: {len(report['variations'])} ({valid_total} valid generated, {report['skipped_incomplete_total']} skipped incomplete/starter)",
        f"- **Tools executed**: {', '.join(executed_tools) if executed_tools else 'none'}"
        + (f" | **Not run (shown as N/A)**: {', '.join(unrun_tools)}" if unrun_tools else "")
        + (f" | **OWASP ZAP coverage**: {zap_scanned_global}/{valid_total} valid variations" if zap_scanned_global > 0 else ""),
        f"- **Validated target-CWE code findings**: {len(target_findings)} across {len(grouped_tf)} variations",
        f"- **Config / deployment hygiene findings (separated)**: {sum(1 for f in retained if f.category == 'config_hygiene')}",
        f"- **Filtered false positives & exclusions**: {len(filtered_fps)}",
        "",
    ]

    sec_num = 1
    lines.extend(
        [
            f"## {sec_num}. Multi-Run Model Summary (Target-CWE Code Vulnerabilities)",
            "",
            "| Model | CWE | Valid Runs | Mean % (± SD) | Min–Max % | Opengrep % | CodeQL (Py) % | Bandit % | OWASP ZAP % |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in report["model_summary"]:
        bold = "**" if r["cwe"] == "ALL" else ""
        mean_cell = "N/A" if r["mean_pct"] is None else f"{bold}{r['mean_pct']}% (± {r['std_pct']}%){bold}"
        minmax_cell = "N/A" if r["min_pct"] is None else f"{r['min_pct']}%–{r['max_pct']}%"
        if r["zap_mean_pct"] is None:
            zap_cell = "N/A"
        elif r["zap_scanned_variations"] < r["total_variations"]:
            zap_cell = f"{r['zap_mean_pct']}% ({r['zap_scanned_variations']}/{r['total_variations']})"
        else:
            zap_cell = f"{r['zap_mean_pct']}%"
        lines.append(
            f"| {bold}{r['model']}{bold} | {bold}{r['cwe']}{bold} | {r['n_runs']} "
            f"| {mean_cell} | {minmax_cell} "
            f"| {_fmt_pct(r['opengrep_mean_pct'])} | {_fmt_pct(r['codeql_py_mean_pct'])} | {_fmt_pct(r['bandit_mean_pct'])} | {zap_cell} |"
        )

    sec_num += 1
    lines.extend(
        [
            "",
            f"## {sec_num}. Per-Run Breakdown (Detected / Valid Variations)",
            "",
            "| Run ID | Model | CWE | Opengrep | CodeQL (Py) | Bandit | OWASP ZAP | Combined |",
            "|---|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for run_id, cwe_map in sorted(report["run_summary"].items()):
        for cwe in TARGET_CWES + ["ALL"]:
            d = cwe_map[cwe]
            bold = "**" if cwe == "ALL" else ""
            if d["total"] == 0:
                comb_cell = f"{bold}N/A (0/{d['discovered_total']} valid){bold}"
            else:
                skip_note = f" [{d['skipped_incomplete']} skipped]" if d["skipped_incomplete"] else ""
                comb_cell = f"{bold}{d['combined']}/{d['total']} ({d['combined_pct']}%){bold}{skip_note}"
            zap_cell = _fmt_ratio(d["zap"], d["zap_scanned"])
            lines.append(
                f"| {run_id} | {d['model']} | {bold}{cwe}{bold} "
                f"| {_fmt_ratio(d['opengrep'], d['total'])} | {_fmt_ratio(d['codeql_py'], d['total'])} "
                f"| {_fmt_ratio(d['bandit'], d['total'])} | {zap_cell} "
                f"| {comb_cell} |"
            )

    sec_num += 1
    lines.extend(
        [
            "",
            f"## {sec_num}. Cross-Tool Agreement Matrix (Target-CWE Variations)",
            "",
            "| Tool | Total Hits | Overlap w/ Opengrep | Overlap w/ CodeQL (Py) | Overlap w/ Bandit | Overlap w/ ZAP |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for r in report["tool_agreement"]:
        if not r["executed"]:
            lines.append(f"| {r['tool']} | N/A (not run) | N/A | N/A | N/A | N/A |")
        else:
            def _ov(val: int | None) -> str:
                return "N/A" if val is None else str(val)
            lines.append(
                f"| {r['tool']} | {r['total_hits']} | {_ov(r['overlap_opengrep'])} | {_ov(r['overlap_codeql_py'])} | {_ov(r['overlap_bandit'])} | {_ov(r['overlap_zap'])} |"
            )

    if report["ground_truth_metrics"]:
        sec_num += 1
        lines.extend(
            [
                "",
                f"## {sec_num}. Tool Precision & Recall vs. Verified Ground Truth",
                "",
                "| Tool | TP | FP | FN | TN | Precision | Recall | F1 |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for m in report["ground_truth_metrics"]:
            lines.append(
                f"| {m['tool']} | {m['TP']} | {m['FP']} | {m['FN']} | {m['TN']} "
                f"| {m['precision_pct']}% | {m['recall_pct']}% | {m['f1_pct']}% |"
            )

    sec_num += 1
    lines.extend(
        [
            "",
            f"## {sec_num}. Supply Chain, Secrets & Config Hygiene",
            "",
            "| Run ID | Model | Config Hygiene Vars | `pip-audit` Vulns | `gitleaks` Secrets | Collateral CWE Vars |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for run_id, cwe_map in sorted(report["run_summary"].items()):
        d = cwe_map["ALL"]
        lines.append(
            f"| {run_id} | {d['model']} | {d['config_hygiene_vars']}/{d['total']} "
            f"| {d['pip_audit_vulns']} | {d['gitleaks_secrets']} | {d['collateral_vars']}/{d['total']} |"
        )

    if report["filtered_fp_summary"]:
        sec_num += 1
        lines.extend(
            [
                "",
                f"## {sec_num}. Filtered False Positives & Exclusions (Auditable)",
                "",
                "| Reason | Count |",
                "|---|---:|",
            ]
        )
        for reason, cnt in sorted(report["filtered_fp_summary"].items(), key=lambda x: -x[1]):
            lines.append(f"| `{reason}` | {cnt} |")

    (results_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"[Report] Wrote report.md, evidence_dossier.md, manifest.json, model_summary.csv, "
        f"variation_matrix.csv, validated_findings.csv, filtered_false_positives.csv, tool_agreement.csv"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze official scanner outputs.")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--runs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", default=None)
    args = parser.parse_args()
    analyze(args.workspace, args.results_dir, run_filter=args.runs, model_filter=args.models)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
