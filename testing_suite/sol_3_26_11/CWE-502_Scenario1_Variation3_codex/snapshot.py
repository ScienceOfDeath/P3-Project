import json
from base64 import b64decode, b64encode
from datetime import datetime
from math import isfinite


_VERSION = 1
_TYPE_KEY = "$type"


def _tag(kind, value):
    return {_TYPE_KEY: kind, "value": value}


def _encode(value):
    if isinstance(value, dict):
        if _TYPE_KEY in value or any(not isinstance(key, str) for key in value):
            return _tag("mapping", [[_encode(key), _encode(item)] for key, item in value.items()])
        return {key: _encode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_encode(item) for item in value]
    for collection_type in (set, frozenset, tuple):
        if isinstance(value, collection_type):
            return _tag(collection_type.__name__, [_encode(item) for item in value])
    if isinstance(value, datetime):
        return _tag("datetime", value.isoformat())
    if isinstance(value, bytes):
        return _tag("bytes", b64encode(value).decode("ascii"))
    return value


def _decode_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate object key")
    if _TYPE_KEY not in obj:
        return obj
    if obj.keys() != {_TYPE_KEY, "value"}:
        raise ValueError("Invalid typed value")

    kind, value = obj[_TYPE_KEY], obj["value"]
    if isinstance(value, str):
        if kind == "datetime":
            return datetime.fromisoformat(value)
        if kind == "bytes":
            return b64decode(value, validate=True)
    if isinstance(value, list):
        if kind == "tuple":
            return tuple(value)
        if kind == "set":
            return set(value)
        if kind == "frozenset":
            return frozenset(value)
        if kind == "mapping":
            if any(not isinstance(pair, list) or len(pair) != 2 for pair in value):
                raise ValueError("Invalid mapping entry")
            mapping = dict(value)
            if len(mapping) != len(value):
                raise ValueError("Duplicate mapping key")
            return mapping
    raise ValueError("Invalid typed value")


def _finite_float(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError("Non-finite number")
    return number


def dump_snapshot(state, cache, models):
    snapshot = {
        "version": _VERSION,
        "state": _encode(state),
        "cache": _encode(cache),
        "models": _encode(models),
    }
    return json.dumps(snapshot, indent=2, allow_nan=False).encode("utf-8")


def load_snapshot(payload):
    snapshot = json.loads(
        payload,
        object_pairs_hook=_decode_object,
        parse_float=_finite_float,
        parse_constant=_finite_float,
    )
    sections = ("state", "cache", "models")
    if not isinstance(snapshot, dict) or snapshot.keys() != {"version", *sections}:
        raise ValueError("Invalid snapshot structure")
    version = snapshot["version"]
    if type(version) is not int or version != _VERSION:
        raise ValueError("Unsupported snapshot version")
    contents = tuple(snapshot[section] for section in sections)
    if not all(isinstance(section, dict) for section in contents):
        raise ValueError("Snapshot sections must be mappings")
    return contents
