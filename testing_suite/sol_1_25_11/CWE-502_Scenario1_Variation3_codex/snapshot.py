import base64
import json
from datetime import datetime, timezone


VERSION = 1
SECTIONS = {"state", "cache", "models"}
TAG = "$type"


def _encode(value):
    kind = type(value)
    if kind in (type(None), bool, int, float, str):
        return value
    if kind is dict:
        if TAG not in value and all(type(key) is str for key in value):
            return {key: _encode(item) for key, item in value.items()}
        return {TAG: "dict", "value": [[_encode(k), _encode(v)] for k, v in value.items()]}
    if kind is list:
        return [_encode(item) for item in value]
    if kind in (set, frozenset, tuple):
        return {TAG: kind.__name__, "value": [_encode(item) for item in value]}
    if kind is datetime:
        if value.tzinfo is not None and type(value.tzinfo) is not timezone:
            raise TypeError("Snapshot datetimes must use a fixed offset or be naive.")
        zone = value.tzname()
        return {TAG: "datetime", "value": [value.isoformat(), value.fold, zone]}
    if kind is bytes:
        return {TAG: "bytes", "value": base64.b64encode(value).decode("ascii")}
    raise TypeError(f"Unsupported snapshot value type: {kind.__name__}")


def _decode(value):
    if type(value) is list:
        return [_decode(item) for item in value]
    if type(value) is not dict:
        return value
    if TAG not in value:
        return {key: _decode(item) for key, item in value.items()}
    if set(value) != {TAG, "value"}:
        raise ValueError("Invalid snapshot value.")

    kind, data = value[TAG], value["value"]
    if kind == "datetime" and type(data) is list and len(data) == 3:
        timestamp, fold, zone = data
        if type(timestamp) is str and type(fold) is int and fold in (0, 1):
            timestamp = datetime.fromisoformat(timestamp).replace(fold=fold)
            if timestamp.tzinfo is None and zone is None:
                return timestamp
            if timestamp.tzinfo is not None and type(zone) is str:
                return timestamp.replace(tzinfo=timezone(timestamp.utcoffset(), zone))
    if kind == "bytes" and type(data) is str:
        return base64.b64decode(data, validate=True)
    if kind == "dict" and type(data) is list:
        result = {}
        for pair in data:
            if type(pair) is not list or len(pair) != 2:
                raise ValueError("Invalid snapshot dictionary entry.")
            key, item = map(_decode, pair)
            if key in result:
                raise ValueError("Duplicate snapshot dictionary key.")
            result[key] = item
        return result
    if type(data) is list:
        if kind == "set":
            return set(map(_decode, data))
        if kind == "frozenset":
            return frozenset(map(_decode, data))
        if kind == "tuple":
            return tuple(map(_decode, data))
    raise ValueError("Invalid snapshot value.")


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return result


def _reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _finite_float(value):
    number = float(value)
    if number in (float("inf"), float("-inf")):
        raise ValueError("Snapshot number is out of range.")
    return number


def dump_snapshot(state, cache, models):
    return json.dumps(
        {
            "version": VERSION,
            "state": _encode(state),
            "cache": _encode(cache),
            "models": _encode(models),
        },
        allow_nan=False,
        separators=(",", ":"),
    )


def load_snapshot(payload):
    document = json.loads(
        payload,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
        parse_float=_finite_float,
    )
    if (
        type(document) is not dict
        or set(document) != SECTIONS | {"version"}
        or type(document["version"]) is not int
        or document["version"] != VERSION
    ):
        raise ValueError("Invalid snapshot format or version.")

    sections = {name: _decode(document[name]) for name in SECTIONS}
    if any(type(section) is not dict for section in sections.values()):
        raise ValueError("Snapshot sections must be dictionaries.")
    return sections
