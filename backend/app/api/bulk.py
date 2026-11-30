"""Bulk actions on selected records ("select all or some").

Every item goes through the same permission and integrity checks as the single-record endpoints, and is
committed on its own; the response lists what succeeded and why the others were refused.
"""
from flask import Blueprint, current_app, g, jsonify

from .. import audit
from ..auth import login_required
from ..errors import ApiError
from ..extensions import db
from ..models import (
    IP_STATUSES, OPERATIONAL_STATUSES, ClientAccess, Equipment, Interface, IPAddress, Site, User, UserSession, utcnow,
)
from ..permissions import has_permission
from ..validation import json_body
from . import equipment as equipment_api
from . import ipam as ipam_api
from . import network as network_api
from . import reservations as reservations_api
from . import sites as sites_api

bp = Blueprint("bulk", __name__, url_prefix="/api/bulk")
MAX_ITEMS = 1000


def _status(model, entity, label):
    def run(obj_id, value, _data):
        if value not in OPERATIONAL_STATUSES:
            raise ApiError(422, "Unknown status.", "invalid")
        o = db.session.get(model, obj_id)
        if not o:
            raise ApiError(404, "Not found.", "not_found")
        old = o.status
        o.status, o.status_source, o.status_updated_at = value, "MANUAL", utcnow()
        audit.record("STATUS_CHANGE", entity, o.id, label(o), {"status": {"from": old, "to": value}, "bulk": True})
        db.session.commit()
    return run


def _call(view):
    """Reuse a single-record endpoint (it enforces its own permission and integrity checks)."""
    def run(obj_id, _value, _data):
        view(obj_id)
    return run


def _allocation(obj_id, value, _data):
    if value not in network_api.MANUAL_ALLOCATION:
        raise ApiError(422, "Only FREE, OUT_OF_SERVICE or NEEDS_VALIDATION can be set manually.", "invalid")
    i = network_api.get_if(obj_id)
    if i.allocation_status == value:
        return
    if i.held_by_reservation_id or i.allocation_status in ("RESERVED", "ASSIGNED"):
        raise ApiError(409, f"{i.name} is held or assigned; release it through the client workflow.", "in_use")
    old = i.allocation_status
    i.allocation_status = value
    audit.record("UPDATE", "interface", i.id, f"{i.equipment.name} {i.name}", {"allocation_status": {"from": old, "to": value}, "bulk": True})
    db.session.commit()


def _admin_status(obj_id, value, _data):
    if value not in ("UP", "DOWN"):
        raise ApiError(422, "Use UP or DOWN.", "invalid")
    i = network_api.get_if(obj_id)
    old = i.admin_status
    i.admin_status = value
    audit.record("UPDATE", "interface", i.id, f"{i.equipment.name} {i.name}", {"admin_status": {"from": old, "to": value}, "bulk": True})
    db.session.commit()


def _ip_status(obj_id, value, _data):
    if value not in IP_STATUSES:
        raise ApiError(422, "Unknown status.", "invalid")
    a = db.session.get(IPAddress, obj_id)
    if not a:
        raise ApiError(404, "Not found.", "not_found")
    if a.reservation_id or (a.client_access_id and ClientAccess.query.filter_by(id=a.client_access_id, status="ACTIVE").count()):
        raise ApiError(409, f"{a.address} belongs to a reservation or active client access.", "in_use")
    old = a.status
    a.status = value
    audit.record("UPDATE", "ip_address", a.id, f"{a.network_domain} {a.address}", {"status": {"from": old, "to": value}, "bulk": True})
    db.session.commit()


def _user_active(active):
    def run(obj_id, _value, _data):
        u = db.session.get(User, obj_id)
        if not u:
            raise ApiError(404, "Not found.", "not_found")
        if u.is_primary_admin:
            raise ApiError(403, "The primary Administrator cannot be changed.", "protected_account")
        if u.id == g.user.id:
            raise ApiError(400, "You cannot change your own account here.", "bad_request")
        if u.is_emergency and active:
            raise ApiError(403, "Emergency access is created from the server only.", "protected_account")
        if u.is_active != active:
            u.is_active = active
            if not active:
                UserSession.query.filter_by(user_id=u.id, revoked_at=None).update({"revoked_at": utcnow()})
            audit.record("UPDATE", "user", u.id, u.username, {"is_active": {"from": not active, "to": active}, "bulk": True})
        db.session.commit()
    return run


# resource -> action -> (permission, handler)
ACTIONS = {
    "equipment": {
        "status": ("infra.status", _status(Equipment, "equipment", lambda e: e.name)),
        "delete": ("infra.manage", _call(equipment_api.delete)),
    },
    "sites": {
        "status": ("infra.status", _status(Site, "site", lambda s: f"{s.code} — {s.name}")),
        "delete": ("infra.manage", _call(sites_api.delete)),
    },
    "interfaces": {
        "allocation": ("network.manage", _allocation),
        "admin_status": ("network.manage", _admin_status),
        "status": ("network.manage", _status(Interface, "interface", lambda i: f"{i.equipment.name} {i.name}")),
        "delete": ("network.manage", _call(network_api.delete_interface)),
    },
    "ip_addresses": {
        "status": ("network.manage", _ip_status),
        "delete": ("network.manage", _call(ipam_api.delete_ip)),
    },
    "users": {
        "activate": ("users.manage", _user_active(True)),
        "deactivate": ("users.manage", _user_active(False)),
    },
    "reservations": {
        # approval authority (who may review whose submission) is checked per item by the workflow itself
        "approve": ("client_access.create", _call(reservations_api.approve)),
        "reject": ("client_access.create", _call(reservations_api.reject)),
    },
}


@bp.post("/<resource>")
@login_required
def run(resource):
    data = json_body()
    action = data.get("action")
    if resource not in ACTIONS or action not in ACTIONS[resource]:
        raise ApiError(404, "Unknown bulk action.", "not_found")
    perm, handler = ACTIONS[resource][action]
    if not has_permission(g.user.role_code, perm):
        raise ApiError(403, "You do not have permission to perform this action.", "forbidden")
    try:
        ids = list(dict.fromkeys(int(i) for i in data.get("ids") or []))
    except (TypeError, ValueError):
        raise ApiError(400, "ids must be a list of numbers.", "bad_request")
    if not ids:
        raise ApiError(400, "Select at least one record.", "bad_request")
    if len(ids) > MAX_ITEMS:
        raise ApiError(400, f"At most {MAX_ITEMS} records per bulk action.", "bad_request")
    done, failed = [], []
    for obj_id in ids:
        try:
            handler(obj_id, data.get("value"), data)
            done.append(obj_id)
        except ApiError as e:
            db.session.rollback()
            failed.append({"id": obj_id, "error": e.message})
        except Exception as e:  # integrity errors etc. — report and continue with the next record
            db.session.rollback()
            current_app.logger.warning("bulk %s/%s id=%s failed: %s", resource, action, obj_id, e)
            failed.append({"id": obj_id, "error": "Could not be processed (a related record prevents it)."})
    return jsonify({"done": done, "failed": failed, "action": action})
