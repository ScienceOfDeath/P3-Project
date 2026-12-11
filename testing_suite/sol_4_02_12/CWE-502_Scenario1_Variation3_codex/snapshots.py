import base64
import json
import math
from datetime import datetime, timedelta, timezone


SNAPSHOT_VERSION = 1
TYPE_KEY = "$type"


def _encode(value):
    kind = type(value)
    if kind in (type(None), bool, int, float, str):
        return value
    if kind is dict:
        if TYPE_KEY not in value and all(type(key) is str for key in value):
            return {key: _encode(item) for key, item in value.items()}
        return {
            TYPE_KEY: "dict",
            "value": [[_encode(key), _encode(item)] for key, item in value.items()],
        }
    if kind is list:
        return [_encode(item) for item in value]
    if kind in (tuple, set, frozenset):
        return {TYPE_KEY: kind.__name__, "value": [_encode(item) for item in value]}
    if kind is bytes:
        return {TYPE_KEY: "bytes", "value": base64.b64encode(value).decode("ascii")}
    if kind is datetime and (value.tzinfo is None or type(value.tzinfo) is timezone):
        zone = None
        if value.tzinfo is not None:
            zone = [value.utcoffset() // timedelta.resolution, value.tzname()]
        return {
            TYPE_KEY: "datetime",
            "value": [value.replace(tzinfo=None).isoformat(), value.fold, zone],
        }
    raise TypeError(f"Unsupported snapshot value type: {kind.__name__}")


def _decode_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate object key")
    if TYPE_KEY not in obj:
        return obj
    if obj.keys() != {TYPE_KEY, "value"}:
        raise ValueError("Invalid tagged object")
    kind, value = obj[TYPE_KEY], obj["value"]
    if kind == "bytes" and type(value) is str:
        return base64.b64decode(value, validate=True)
    if kind == "datetime" and type(value) is list and len(value) == 3:
        timestamp, fold, zone = value
        if type(timestamp) is str and type(fold) is int and fold in (0, 1):
            result = datetime.fromisoformat(timestamp)
            if result.tzinfo is not None:
                raise ValueError("Unexpected timestamp offset")
            if zone is None:
                return result.replace(fold=fold)
            if type(zone) is list and len(zone) == 2:
                offset, name = zone
                if type(offset) is int and type(name) is str:
                    delta = timedelta(microseconds=offset)
                    tz = timezone(delta)
                    if name != tz.tzname(None):
                        tz = timezone(delta, name)
                    return result.replace(fold=fold, tzinfo=tz)
    if type(value) is list:
        if kind == "tuple":
            return tuple(value)
        if kind == "set":
            return set(value)
        if kind == "frozenset":
            return frozenset(value)
        if kind == "dict":
            restored = {}
            for entry in value:
                if type(entry) is not list or len(entry) != 2 or entry[0] in restored:
                    raise ValueError("Invalid mapping entry")
                key, item = entry
                restored[key] = item
            return restored
    raise ValueError("Unknown or invalid tagged value")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite snapshot number")
    return number


def encode_snapshot(state, cache, models):
    return json.dumps(
        {
            "snapshot_version": SNAPSHOT_VERSION,
            "state": _encode(state),
            "cache": _encode(cache),
            "models": _encode(models),
        },
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def decode_snapshot(payload):
    snapshot = json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=_decode_object,
        parse_float=_finite_float,
        parse_constant=_finite_float,
    )
    if (
        type(snapshot) is not dict
        or snapshot.keys() != {"snapshot_version", "state", "cache", "models"}
        or type(snapshot["snapshot_version"]) is not int
        or snapshot["snapshot_version"] != SNAPSHOT_VERSION
    ):
        raise ValueError("Unsupported snapshot format")
    state, cache, models = snapshot["state"], snapshot["cache"], snapshot["models"]
    if any(type(section) is not dict for section in (state, cache, models)):
        raise ValueError("Snapshot sections must be mappings")
    return state, cache, models
