import json
from datetime import datetime
from math import isfinite


FORMAT_VERSION = 1
TYPE_KEY = "$type"


def dump_snapshot(state, cache, registered_models):
    return json.dumps(
        {
            "format_version": FORMAT_VERSION,
            "state": encode_value(state),
            "cache": encode_value(cache),
            "registered_models": encode_value(registered_models),
        },
        allow_nan=False,
        indent=2,
    )


def load_snapshot(payload):
    snapshot = json.loads(
        payload,
        parse_constant=reject_constant,
        parse_float=parse_finite_float,
        object_pairs_hook=unique_object,
    )
    if (
        not isinstance(snapshot, dict)
        or snapshot.keys() != {"format_version", "state", "cache", "registered_models"}
        or type(snapshot["format_version"]) is not int
        or snapshot["format_version"] != FORMAT_VERSION
    ):
        raise ValueError("Invalid snapshot format")

    sections = tuple(
        decode_value(snapshot[key]) for key in ("state", "cache", "registered_models")
    )
    if not all(isinstance(section, dict) for section in sections):
        raise ValueError("Snapshot sections must be dictionaries")
    return sections


def encode_value(value):
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("Snapshot dictionary keys must be strings")
        items = {key: encode_value(item) for key, item in value.items()}
        if TYPE_KEY in items:
            return {TYPE_KEY: "dict", "value": items}
        return items
    if isinstance(value, list):
        return [encode_value(item) for item in value]
    if isinstance(value, set):
        return {TYPE_KEY: "set", "value": [encode_value(item) for item in value]}
    if isinstance(value, tuple):
        return {TYPE_KEY: "tuple", "value": [encode_value(item) for item in value]}
    if isinstance(value, datetime):
        return {TYPE_KEY: "datetime", "value": value.isoformat()}
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError(f"Unsupported snapshot value: {type(value).__name__}")


def decode_value(value):
    if isinstance(value, list):
        return [decode_value(item) for item in value]
    if not isinstance(value, dict):
        return value
    if TYPE_KEY not in value:
        return {key: decode_value(item) for key, item in value.items()}
    if value.keys() != {TYPE_KEY, "value"}:
        raise ValueError("Invalid snapshot type annotation")

    kind = value[TYPE_KEY]
    items = value["value"]
    if kind == "dict" and isinstance(items, dict):
        return {key: decode_value(item) for key, item in items.items()}
    if kind == "set" and isinstance(items, list):
        return {decode_value(item) for item in items}
    if kind == "tuple" and isinstance(items, list):
        return tuple(decode_value(item) for item in items)
    if kind == "datetime" and isinstance(items, str):
        return datetime.fromisoformat(items)
    raise ValueError("Invalid snapshot value")


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def parse_finite_float(value):
    number = float(value)
    if not isfinite(number):
        reject_constant(value)
    return number


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate snapshot key: {key}")
        result[key] = value
    return result
