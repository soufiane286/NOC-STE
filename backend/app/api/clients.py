"""Client directory, services (PRI / VPLS / Ethernet access / other) and official client accesses."""
from flask import Blueprint, g, jsonify, request
from sqlalchemy import func, or_

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import (
    SERVICE_STATUSES, SERVICE_TYPES, Client, ClientAccess, Interface, PriRecord, Reservation, Service, Site,
    VplsRecord,
)
from ..validation import F, json_body, paginated, validate
from .sites import _check_version

bp = Blueprint("clients", __name__, url_prefix="/api")

CLIENT_SCHEMA = {
    "name": F("str", required=True, max_len=160),
    "reference": F("str", required=True, max_len=64, upper=True),
    "address": F("str", max_len=255),
    "contact_name": F("str", max_len=128),
    "contact_phone": F("str", max_len=40),
    "contact_email": F("str", max_len=255, check=lambda v: None if "@" in v else "Must be a valid e-mail address."),
    "site_id": F("fk"),
    "technical_description": F("text", max_len=10000),
}
CLIENT_FIELDS = list(CLIENT_SCHEMA)


def get_client(cid) -> Client:
    c = db.session.get(Client, cid)
    if not c:
        raise ApiError(404, "Client not found.", "not_found")
    return c


def _check_client(v, current=None):
    if v.get("site_id") and not db.session.get(Site, v["site_id"]):
        raise ValidationError({"site_id": "Unknown site."})
    if v.get("reference"):
        q = Client.query.filter_by(reference=v["reference"])
        if current:
            q = q.filter(Client.id != current.id)
        if q.first():
            raise ValidationError({"reference": "Another client already uses this reference."})


@bp.get("/clients")
@require("infra.view")
def list_clients():
    q = Client.query
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        svc = db.session.query(Service.client_id).filter(Service.reference.ilike(like))
        q = q.filter(or_(Client.name.ilike(like), Client.reference.ilike(like), Client.contact_name.ilike(like),
                         Client.id.in_(svc)))
    if sid := request.args.get("site_id", type=int):
        q = q.filter(Client.site_id == sid)
    if st := request.args.get("service_type"):
        q = q.filter(Client.id.in_(db.session.query(Service.client_id).filter(Service.service_type == st)))
    res = paginated(q.order_by(Client.name), lambda x: x)
    ids = [c.id for c in res["items"]]
    svc = dict(db.session.query(Service.client_id, func.count()).filter(Service.client_id.in_(ids or [0]))
               .group_by(Service.client_id).all())
    acc = dict(db.session.query(ClientAccess.client_id, func.count()).filter(
        ClientAccess.client_id.in_(ids or [0]), ClientAccess.status == "ACTIVE").group_by(ClientAccess.client_id).all())
    res["items"] = [c.to_dict({"service_count": svc.get(c.id, 0), "active_accesses": acc.get(c.id, 0)}) for c in res["items"]]
    return jsonify(res)


@bp.get("/clients/<int:cid>")
@require("infra.view")
def get_one(cid):
    c = get_client(cid)
    rq = Reservation.query.filter(Reservation.client_id == c.id).order_by(Reservation.submitted_at.desc())
    if g.user.role_code == "USER":
        rq = rq.filter(Reservation.submitted_by_id == g.user.id)
    return jsonify(c.to_dict() | {
        "services": [s.to_dict() for s in c.services.order_by(Service.service_type, Service.reference)],
        "accesses": [a.to_dict() for a in c.accesses.order_by(ClientAccess.status, ClientAccess.id)],
        "reservations": [r.to_dict() for r in rq.limit(50)],
    })


@bp.post("/clients")
@require("clients.manage")
def create_client():
    v = validate(json_body(), CLIENT_SCHEMA)
    _check_client(v)
    c = Client(**v, created_by_id=g.user.id)
    db.session.add(c)
    db.session.flush()
    audit.record("CREATE", "client", c.id, f"{c.name} ({c.reference})", v)
    db.session.commit()
    return jsonify(c.to_dict()), 201


@bp.put("/clients/<int:cid>")
@require("clients.manage")
def update_client(cid):
    data = json_body()
    c = get_client(cid)
    _check_version(c, data)
    v = validate(data, CLIENT_SCHEMA, partial=True)
    _check_client(v, c)
    before = audit.snapshot(c, CLIENT_FIELDS)
    for k, val in v.items():
        setattr(c, k, val)
    db.session.flush()
    if ch := audit.diff(before, audit.snapshot(c, CLIENT_FIELDS)):
        audit.record("UPDATE", "client", c.id, f"{c.name} ({c.reference})", ch)
    db.session.commit()
    return jsonify(c.to_dict())


@bp.delete("/clients/<int:cid>")
@require("infra.manage")
def delete_client(cid):
    c = get_client(cid)
    if c.services.count() or c.accesses.count() or Reservation.query.filter_by(client_id=c.id).count():
        raise ApiError(409, "Cannot delete: the client has services, accesses or reservation history.", "in_use")
    audit.record("DELETE", "client", c.id, f"{c.name} ({c.reference})")
    db.session.delete(c)
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- services

SERVICE_SCHEMA = {
    "service_type": F("enum", required=True, choices=SERVICE_TYPES),
    "reference": F("str", required=True, max_len=64, upper=True),
    "name": F("str", max_len=160),
    "bandwidth_mbps": F("int", min=0, max=10_000_000),
    "status": F("enum", choices=SERVICE_STATUSES),
    "activation_date": F("date"),
    "termination_date": F("date"),
    "description": F("text", max_len=10000),
}
PRI_SCHEMA = {"number_range": F("str", max_len=100), "pilot_number": F("str", max_len=40),
              "channels": F("int", min=1, max=480), "signaling": F("str", max_len=40),
              "switch_name": F("str", max_len=100), "e1_count": F("int", min=1, max=64), "notes": F("str", max_len=255)}
VPLS_SCHEMA = {"vpls_name": F("str", max_len=100), "vpls_id": F("str", max_len=40),
               "route_distinguisher": F("str", max_len=40), "route_target": F("str", max_len=100),
               "topology": F("enum", choices=("FULL_MESH", "HUB_SPOKE")), "mtu": F("int", min=576, max=9216),
               "notes": F("str", max_len=255)}


def get_service(sid) -> Service:
    s = db.session.get(Service, sid)
    if not s:
        raise ApiError(404, "Service not found.", "not_found")
    return s


def _apply_specific(s: Service, data: dict):
    """PRI and VPLS data stay in their own tables; the payload for the other type is ignored."""
    if s.service_type == "PRI" and isinstance(data.get("pri"), dict):
        v = validate(data["pri"], PRI_SCHEMA)
        s.pri = s.pri or PriRecord()
        for k, val in v.items():
            setattr(s.pri, k, val)
    if s.service_type == "VPLS" and isinstance(data.get("vpls"), dict):
        v = validate(data["vpls"], VPLS_SCHEMA)
        s.vpls = s.vpls or VplsRecord()
        for k, val in v.items():
            setattr(s.vpls, k, val)


def _unique_service_ref(ref, current=None):
    q = Service.query.filter_by(reference=ref)
    if current:
        q = q.filter(Service.id != current.id)
    if q.first():
        raise ValidationError({"reference": "This service reference is already used."})


@bp.get("/services")
@require("infra.view")
def list_services():
    q = Service.query.join(Client)
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Service.reference.ilike(like), Service.name.ilike(like), Client.name.ilike(like)))
    for key, col in (("service_type", Service.service_type), ("status", Service.status)):
        if v := request.args.get(key):
            q = q.filter(col == v)
    if cid := request.args.get("client_id", type=int):
        q = q.filter(Service.client_id == cid)
    return jsonify(paginated(q.order_by(Service.service_type, Service.reference), lambda s: s.to_dict()))


@bp.post("/clients/<int:cid>/services")
@require("clients.manage")
def create_service(cid):
    c = get_client(cid)
    data = json_body()
    v = validate(data, SERVICE_SCHEMA)
    _unique_service_ref(v["reference"])
    s = Service(client_id=c.id, **{k: val for k, val in v.items() if val is not None})
    db.session.add(s)
    _apply_specific(s, data)
    db.session.flush()
    audit.record("CREATE", "service", s.id, f"{s.service_type} {s.reference} — {c.name}", v)
    db.session.commit()
    return jsonify(s.to_dict()), 201


@bp.put("/services/<int:sid>")
@require("clients.manage")
def update_service(sid):
    s = get_service(sid)
    data = json_body()
    v = validate(data, {k: f for k, f in SERVICE_SCHEMA.items() if k != "service_type"}, partial=True)
    if "reference" in v:
        _unique_service_ref(v["reference"], s)
    before = audit.snapshot(s, list(SERVICE_SCHEMA))
    for k, val in v.items():
        if k == "status" and val is None:
            continue
        setattr(s, k, val)
    _apply_specific(s, data)
    audit.record("UPDATE", "service", s.id, f"{s.service_type} {s.reference}",
                 audit.diff(before, audit.snapshot(s, list(SERVICE_SCHEMA))) or {"details": "type-specific fields"})
    db.session.commit()
    return jsonify(s.to_dict())


@bp.delete("/services/<int:sid>")
@require("infra.manage")
def delete_service(sid):
    s = get_service(sid)
    if ClientAccess.query.filter_by(service_id=s.id).count() or Reservation.query.filter_by(service_id=s.id).count():
        raise ApiError(409, "Cannot delete: accesses or reservations reference this service.", "in_use")
    audit.record("DELETE", "service", s.id, f"{s.service_type} {s.reference}")
    db.session.delete(s)
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- client accesses (read; changes go through reservations)

@bp.get("/client-accesses")
@require("infra.view")
def list_accesses():
    q = ClientAccess.query.join(Client)
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Client.name.ilike(like), Client.reference.ilike(like)))
    for key, col in (("client_id", ClientAccess.client_id), ("equipment_id", ClientAccess.equipment_id),
                     ("site_id", ClientAccess.site_id), ("interface_id", ClientAccess.interface_id)):
        if v := request.args.get(key, type=int):
            q = q.filter(col == v)
    if st := request.args.get("status"):
        q = q.filter(ClientAccess.status == st)
    if t := request.args.get("service_type"):
        q = q.join(Service, ClientAccess.service_id == Service.id).filter(Service.service_type == t)
    return jsonify(paginated(q.order_by(ClientAccess.id.desc()), lambda a: a.to_dict()))


@bp.get("/client-accesses/<int:aid>")
@require("infra.view")
def get_access(aid):
    a = db.session.get(ClientAccess, aid)
    if not a:
        raise ApiError(404, "Client access not found.", "not_found")
    return jsonify(a.to_dict())


def interface_free_for(i: Interface) -> bool:
    return i.allocation_status == "FREE" or (i.is_shared and i.allocation_status in ("FREE", "ASSIGNED", "RESERVED"))
