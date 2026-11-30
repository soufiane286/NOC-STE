"""Small, explicit input validation helpers (no hidden coercion of operational data)."""
import ipaddress
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from flask import request

from .errors import ApiError, ValidationError

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^([0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}$")


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "Request body must be a JSON object.", "bad_request")
    return data


@dataclass
class F:
    kind: str = "str"  # str, text, int, float, bool, date, enum, ip, mac, fk
    required: bool = False
    max_len: int | None = None
    choices: tuple | None = None
    min: float | None = None
    max: float | None = None
    upper: bool = False
    check: Callable[[Any], str | None] | None = None
    extra: dict = field(default_factory=dict)


def _convert(name: str, spec: F, raw):
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if spec.required:
            return None, "This field is required."
        return None, None
    k = spec.kind
    if k in ("str", "text"):
        if not isinstance(raw, str):
            return None, "Must be text."
        v = raw.strip()
        if spec.upper:
            v = v.upper()
        if spec.max_len and len(v) > spec.max_len:
            return None, f"Must be at most {spec.max_len} characters."
        return v, None
    if k in ("int", "fk"):
        if isinstance(raw, bool):
            return None, "Must be a whole number."
        try:
            v = int(raw)
        except (TypeError, ValueError):
            return None, "Must be a whole number."
        if spec.min is not None and v < spec.min:
            return None, f"Must be ≥ {spec.min:g}."
        if spec.max is not None and v > spec.max:
            return None, f"Must be ≤ {spec.max:g}."
        return v, None
    if k == "float":
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None, "Must be a number."
        if spec.min is not None and v < spec.min:
            return None, f"Must be ≥ {spec.min:g}."
        if spec.max is not None and v > spec.max:
            return None, f"Must be ≤ {spec.max:g}."
        return v, None
    if k == "bool":
        if isinstance(raw, bool):
            return raw, None
        return None, "Must be true or false."
    if k == "date":
        try:
            return date.fromisoformat(str(raw)[:10]), None
        except ValueError:
            return None, "Must be a date (YYYY-MM-DD)."
    if k == "enum":
        v = str(raw).strip().upper()
        if v not in spec.choices:
            return None, f"Must be one of: {', '.join(spec.choices)}."
        return v, None
    if k == "ip":
        try:
            return str(ipaddress.ip_address(str(raw).strip())), None
        except ValueError:
            return None, "Must be a valid IPv4 or IPv6 address."
    if k == "mac":
        v = str(raw).strip()
        if not MAC_RE.match(v):
            return None, "Must be a valid MAC address (e.g. 00:1A:2B:3C:4D:5E)."
        hexes = re.sub(r"[^0-9A-Fa-f]", "", v).upper()
        return ":".join(hexes[i:i + 2] for i in range(0, 12, 2)), None
    raise RuntimeError(f"unknown field kind {k}")


def validate(data: dict, schema: dict[str, F], partial: bool = False) -> dict:
    """Return cleaned values for keys present (all keys when not partial)."""
    out, errors = {}, {}
    for name, spec in schema.items():
        if partial and name not in data:
            continue
        value, err = _convert(name, spec, data.get(name))
        if not err and spec.check and value is not None:
            err = spec.check(value)
        if err:
            errors[name] = err
        else:
            out[name] = value
    if errors:
        raise ValidationError(errors)
    return out


def page_args(default_per_page=25, max_per_page=200):
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(max_per_page, max(1, int(request.args.get("per_page", default_per_page))))
    except ValueError:
        raise ApiError(400, "Invalid pagination parameters.", "bad_request")
    return page, per_page


def paginated(query, serializer):
    page, per_page = page_args()
    total = query.order_by(None).count()
    items = query.limit(per_page).offset((page - 1) * per_page).all()
    return {
        "items": [serializer(i) for i in items],
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": (total + per_page - 1) // per_page,
    }
