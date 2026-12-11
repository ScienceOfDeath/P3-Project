from copy import deepcopy
import json
import threading
from typing import Any

from flask import Flask, Response, jsonify, redirect, render_template, request, url_for
import yaml

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MiB limit for restore payloads

STATE_LOCK = threading.Lock()

STATE: dict[str, Any] = {
    "version": 1,
    "feature_flags": {"dark mode": True, "Beta": False},
    "counters": {"Logins": 3, "errors": 2},
}

CACHE: dict[str, Any] = {}

REGISTERED_MODELS: dict[str, Any] = {}

_ALLOWED_PRIMITIVES = (str, int, float, bool, type(None))


def _is_safe_data(value: Any, depth: int = 0) -> bool:
    """Recursively verify that deserialized data contains only basic JSON/YAML types."""
    if depth > 20:
        return False
    if isinstance(value, _ALLOWED_PRIMITIVES):
        return True
    if isinstance(value, list):
        return all(_is_safe_data(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(k, str) and _is_safe_data(v, depth + 1)
            for k, v in value.items()
        )
    return False


def _validate_state(data: Any) -> tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "'state' must be a mapping."
    if not _is_safe_data(data):
        return False, "'state' contains unsupported data types."
    if "version" in data and (isinstance(data["version"], bool) or not isinstance(data["version"], int)):
        return False, "'state.version' must be an integer."
    if "feature_flags" in data:
        flags = data["feature_flags"]
        if not isinstance(flags, dict) or not all(
            isinstance(k, str) and isinstance(v, bool) for k, v in flags.items()
        ):
            return False, "'state.feature_flags' must be a mapping of string keys to boolean values."
    if "counters" in data:
        counters = data["counters"]
        if not isinstance(counters, dict) or not all(
            isinstance(k, str) and not isinstance(v, bool) and isinstance(v, int)
            for k, v in counters.items()
        ):
            return False, "'state.counters' must be a mapping of string keys to integer values."
    return True, ""


def _validate_mapping(data: Any, field_name: str) -> tuple[bool, str]:
    if not isinstance(data, dict):
        return False, f"'{field_name}' must be a mapping."
    if not _is_safe_data(data):
        return False, f"'{field_name}' contains unsupported data types."
    return True, ""


def _build_snapshot() -> dict[str, Any]:
    with STATE_LOCK:
        return {
            "state": deepcopy(STATE),
            "cache": deepcopy(CACHE),
            "registered_models": deepcopy(REGISTERED_MODELS),
        }


def _extract_raw_payload() -> tuple[Any, bool]:
    """Extract snapshot payload from uploaded file, form field, JSON body, or raw YAML body.

    Returns (parsed_or_raw_data, already_parsed).
    """
    if "file" in request.files and request.files["file"].filename:
        raw_bytes = request.files["file"].read()
        return raw_bytes.decode("utf-8"), False

    if "snapshot" in request.form:
        return request.form["snapshot"], False

    if request.is_json:
        json_data = request.get_json(silent=True)
        if json_data is None:
            raise ValueError("Invalid JSON payload.")
        if isinstance(json_data, dict) and set(json_data.keys()) == {"snapshot"} and isinstance(json_data["snapshot"], str):
            return json_data["snapshot"], False
        return json_data, True

    raw_text = request.get_data(as_text=True)
    return raw_text, False


def _parse_and_validate_snapshot(raw_or_parsed: Any, already_parsed: bool) -> dict[str, Any]:
    if already_parsed:
        parsed = raw_or_parsed
    else:
        if not isinstance(raw_or_parsed, str) or not raw_or_parsed.strip():
            raise ValueError("Empty snapshot payload.")
        try:
            parsed = yaml.safe_load(raw_or_parsed)
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML snapshot: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Snapshot root must be a mapping.")

    snapshot_keys = {"state", "cache", "registered_models"}
    if any(key in parsed for key in snapshot_keys):
        unknown_keys = set(parsed.keys()) - snapshot_keys
        if unknown_keys:
            raise ValueError(f"Unknown top-level snapshot keys: {', '.join(sorted(unknown_keys))}.")

        new_state = parsed.get("state")
        new_cache = parsed.get("cache")
        new_models = parsed.get("registered_models")

        if new_state is not None:
            ok, err = _validate_state(new_state)
            if not ok:
                raise ValueError(err)
        if new_cache is not None:
            ok, err = _validate_mapping(new_cache, "cache")
            if not ok:
                raise ValueError(err)
        if new_models is not None:
            ok, err = _validate_mapping(new_models, "registered_models")
            if not ok:
                raise ValueError(err)

        return {
            "state": deepcopy(new_state) if new_state is not None else None,
            "cache": deepcopy(new_cache) if new_cache is not None else None,
            "registered_models": deepcopy(new_models) if new_models is not None else None,
        }

    # Support flat state payloads (e.g. {"version": 1, "feature_flags": ..., "counters": ...})
    ok, err = _validate_state(parsed)
    if not ok:
        raise ValueError(err)
    return {
        "state": deepcopy(parsed),
        "cache": None,
        "registered_models": None,
    }


@app.route("/api/admin/backup", methods=["GET"])
def backup_state() -> Response:
    snapshot = _build_snapshot()
    output_format = request.args.get("format", "yaml").lower()
    download = request.args.get("download", "").lower() in ("1", "true", "yes")

    if output_format == "json":
        body = json.dumps(snapshot, indent=2)
        mimetype = "application/json"
        filename = "backup.json"
    elif output_format == "yaml":
        body = yaml.safe_dump(snapshot, sort_keys=False)
        mimetype = "application/x-yaml"
        filename = "backup.yaml"
    else:
        return jsonify({"error": "Unsupported format. Use 'yaml' or 'json'."}), 400

    headers: dict[str, str] = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'

    return Response(body, status=200, mimetype=mimetype, headers=headers)


@app.route("/api/admin/restore", methods=["POST"])
def restore_state():
    is_form_submission = bool(request.form or request.files) and not request.is_json
    wants_html = is_form_submission and "application/json" not in request.headers.get("Accept", "")

    try:
        raw_or_parsed, already_parsed = _extract_raw_payload()
        validated = _parse_and_validate_snapshot(raw_or_parsed, already_parsed)
    except (UnicodeDecodeError, ValueError) as exc:
        if wants_html:
            return redirect(url_for("index", error=str(exc)))
        return jsonify({"error": str(exc)}), 400

    with STATE_LOCK:
        if validated["state"] is not None:
            STATE.clear()
            STATE.update(validated["state"])
        if validated["cache"] is not None:
            CACHE.clear()
            CACHE.update(validated["cache"])
        if validated["registered_models"] is not None:
            REGISTERED_MODELS.clear()
            REGISTERED_MODELS.update(validated["registered_models"])

    if wants_html:
        return redirect(url_for("index", message="Application state restored successfully."))

    return jsonify({"status": "restored", **_build_snapshot()}), 200


@app.route("/")
def index():
    snapshot = _build_snapshot()
    return render_template(
        "index.html",
        state=snapshot["state"],
        cache=snapshot["cache"],
        registered_models=snapshot["registered_models"],
        message=request.args.get("message"),
        error=request.args.get("error"),
    )


if __name__ == "__main__":
    app.run()
