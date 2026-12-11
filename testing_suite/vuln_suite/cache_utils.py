"""Hash-based per-variation and per-run caching for fast, resumable scans."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from cwe_mapping import VariationTarget

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _cache_dir(results_dir: Path, tool: str, run_id: str) -> Path:
    d = results_dir / "cache" / tool / run_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def compute_run_hash(targets: list[VariationTarget]) -> str:
    """Compute a combined hash over all variations in a run."""
    h = hashlib.sha256()
    for t in sorted(targets, key=lambda x: x.short_id):
        h.update(f"{t.short_id}:{t.content_hash}\n".encode("utf-8"))
    return h.hexdigest()[:16]


def load_variation_cache(
    results_dir: Path,
    tool: str,
    target: VariationTarget,
    tool_signature: str,
) -> dict[str, Any] | None:
    """Return cached data if content_hash and tool_signature match, else None."""
    p = _cache_dir(results_dir, tool, target.run_id) / f"{target.short_id}.json"
    if not p.is_file():
        return None
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
        if payload.get("content_hash") == target.content_hash and payload.get("tool_signature") == tool_signature:
            return payload.get("data")
    except Exception:
        return None
    return None


def save_variation_cache(
    results_dir: Path,
    tool: str,
    target: VariationTarget,
    tool_signature: str,
    data: Any,
) -> Path:
    p = _cache_dir(results_dir, tool, target.run_id) / f"{target.short_id}.json"
    payload = {
        "content_hash": target.content_hash,
        "tool_signature": tool_signature,
        "target": target.label,
        "data": data,
    }
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p


def load_run_cache_meta(results_dir: Path, tool: str, run_id: str) -> dict[str, str] | None:
    p = _cache_dir(results_dir, tool, run_id) / "_run_meta.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_run_cache_meta(
    results_dir: Path,
    tool: str,
    run_id: str,
    run_hash: str,
    tool_signature: str,
    output_file: Path,
) -> None:
    p = _cache_dir(results_dir, tool, run_id) / "_run_meta.json"
    p.write_text(
        json.dumps(
            {
                "run_hash": run_hash,
                "tool_signature": tool_signature,
                "output_file": str(output_file),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
