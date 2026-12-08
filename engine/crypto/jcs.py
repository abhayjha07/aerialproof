from __future__ import annotations

import json
import math
from typing import Any

try:
    import rfc8785 as _rfc8785
except ImportError:  # pragma: no cover - fallback exercised explicitly in tests
    _rfc8785 = None

_MAX_SAFE_INT = (1 << 53) - 1
_MIN_SAFE_INT = -_MAX_SAFE_INT


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON number {value} is not permitted")


def _strict_int(value: str) -> int:
    parsed = int(value)
    if parsed < _MIN_SAFE_INT or parsed > _MAX_SAFE_INT:
        raise ValueError(f"Integer {value} exceeds IEEE 754 safe integer range")
    return parsed


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def _validate_unicode(obj: Any) -> None:
    if isinstance(obj, str):
        try:
            obj.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError("Lone UTF-16 surrogate is not permitted in JCS input") from exc
    elif isinstance(obj, dict):
        for key, value in obj.items():
            _validate_unicode(key)
            _validate_unicode(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            _validate_unicode(value)


def strict_json_loads(text: str | bytes) -> Any:
    """Parse signed JSON while rejecting duplicate keys, unsafe integers and non-I-JSON values."""
    value = json.loads(text, object_pairs_hook=_unique_object, parse_int=_strict_int, parse_constant=_reject_constant)
    _validate_unicode(value)
    _validate_json_values(value)
    return value


def _validate_json_values(obj: Any) -> None:
    """Recursively ensure all numbers are finite and object keys are strings."""
    if obj is None or isinstance(obj, bool):
        return
    if isinstance(obj, str):
        _validate_unicode(obj)
        return
    if isinstance(obj, int):
        if obj < _MIN_SAFE_INT or obj > _MAX_SAFE_INT:
            raise ValueError(f"Integer {obj} exceeds IEEE 754 safe integer range")
        return
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float {obj!r} is not allowed in RFC 8785 JCS")
        if obj.is_integer() and _MAX_SAFE_INT < abs(obj) < 1e21:
            raise ValueError(f"Integer-valued number {obj!r} exceeds IEEE 754 safe integer range")
        return
    if isinstance(obj, (list, tuple)):
        for item in obj:
            _validate_json_values(item)
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise ValueError(f"RFC 8785 JCS object keys must be strings, got {type(key).__name__}")
            _validate_unicode(key)
            _validate_json_values(value)
        return
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON canonicalizable")


def _format_jcs_float(value: float) -> str:
    """Serialize a finite float according to ES2015/RFC 8785 number rules."""
    if not math.isfinite(value):
        raise ValueError(f"Non-finite float {value!r} is not allowed in RFC 8785 JCS")
    if value == 0.0:
        return "0"
    raw = repr(value)
    if "e" in raw or "E" in raw:
        mantissa_str, exp_str = raw.lower().split("e")
        exp = int(exp_str)
        if mantissa_str.endswith(".0"):
            mantissa_str = mantissa_str[:-2]
        if -6 <= exp < 21:
            # Convert scientific notation into fixed decimal if within ES2015 fixed range.
            negative = mantissa_str.startswith("-")
            unsigned = mantissa_str[1:] if negative else mantissa_str
            digits = unsigned.replace(".", "")
            dot_idx = unsigned.find(".")
            int_len = len(unsigned) if dot_idx == -1 else dot_idx
            new_dot = int_len + exp
            if new_dot <= 0:
                fixed = "0." + ("0" * (-new_dot)) + digits
            elif new_dot >= len(digits):
                fixed = digits + ("0" * (new_dot - len(digits)))
            else:
                fixed = digits[:new_dot] + "." + digits[new_dot:]
            if "." in fixed:
                fixed = fixed.rstrip("0").rstrip(".")
            return ("-" + fixed) if negative else fixed
        sign = "+" if exp >= 0 else "-"
        return f"{mantissa_str}e{sign}{abs(exp)}"
    if raw.endswith(".0"):
        return raw[:-2]
    return raw


def _fallback_canonicalize_str(obj: Any) -> str:
    """Pure-Python RFC 8785 canonicalizer fallback."""
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, int):
        return str(obj)
    if isinstance(obj, float):
        return _format_jcs_float(obj)
    if isinstance(obj, str):
        return json.dumps(obj, ensure_ascii=False, allow_nan=False)
    if isinstance(obj, (list, tuple)):
        return "[" + ",".join(_fallback_canonicalize_str(item) for item in obj) + "]"
    if isinstance(obj, dict):
        sorted_items = sorted(obj.items(), key=lambda kv: kv[0].encode("utf-16-be"))
        parts = [
            f"{json.dumps(k, ensure_ascii=False, allow_nan=False)}:{_fallback_canonicalize_str(v)}"
            for k, v in sorted_items
        ]
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON canonicalizable")


def canonicalize(obj: Any) -> bytes:
    """Canonicalize a JSON-compatible Python value per RFC 8785 JCS into UTF-8 bytes."""
    _validate_json_values(obj)
    if _rfc8785 is not None:
        return _rfc8785.dumps(obj)
    return _fallback_canonicalize_str(obj).encode("utf-8")
