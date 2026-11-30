from datetime import date, datetime
from decimal import Decimal

from flask import g, has_request_context

from .auth import client_ip
from .extensions import db
from .models import AuditLog


def _plain(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    return v


def snapshot(obj, fields) -> dict:
    return {f: _plain(getattr(obj, f)) for f in fields}


def diff(before: dict, after: dict) -> dict:
    return {k: {"from": before.get(k), "to": after.get(k)} for k in after if before.get(k) != after.get(k)}


def record(action: str, entity_type: str, entity_id=None, label=None, changes=None, user=None):
    """Add an audit entry to the current transaction (committed with the change itself)."""
    user = user or (g.get("user") if has_request_context() else None)
    db.session.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else None,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            entity_label=(label or "")[:255] or None,
            changes=changes or None,
            ip_address=client_ip() if has_request_context() else None,
        )
    )
