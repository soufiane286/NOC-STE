"""Interfaces & ports, connections and equipment relationships (Administrator-managed)."""
import re

from flask import Blueprint, jsonify, request
from sqlalchemy import and_, or_

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import (
    ADMIN_STATUSES, ALLOCATION_STATUSES, CONNECTION_KINDS, INTERFACE_TYPES, LINK_TECHNOLOGIES, OPERATIONAL_STATUSES,
    RELATIONSHIP_TYPES, ClientAccess, Connection, Equipment, EquipmentRelationship, Interface, utcnow,
)
from ..validation import F, json_body, paginated, validate
from .equipment import get_eq
from .sites import _check_version

bp = Blueprint("network", __name__, url_prefix="/api")

IF_SCHEMA = {
    "name": F("str", required=True, max_len=64),
    "if_type": F("enum", required=True, choices=INTERFACE_TYPES),
    "speed_mbps": F("int", min=0, max=10_000_000),
    "mac_address": F("mac"),
    "admin_status": F("enum", choices=ADMIN_STATUSES),
    "allocation_status": F("enum", choices=ALLOCATION_STATUSES),
    "is_shared": F("bool"),
    "description": F("str", max_len=255),
}
IF_FIELDS = list(IF_SCHEMA)
MANUAL_ALLOCATION = ("FREE", "OUT_OF_SERVICE", "NEEDS_VALIDATION")  # RESERVED/ASSIGNED only via the workflow


def get_if(if_id) -> Interface:
    i = db.session.get(Interface, if_id)
    if not i:
        raise ApiError(404, "Interface not found.", "not_found")
    return i


def interface_context(ifaces):
    """Connected peer and active client for each interface (single queries, no N+1)."""
    ids = [i.id for i in ifaces]
    if not ids:
        return {}
    ctx = {i: {"connections": [], "client": None} for i in ids}
    for c in Connection.query.filter(or_(Connection.a_interface_id.in_(ids), Connection.b_interface_id.in_(ids))):
        for mine, peer_eq, peer_if in ((c.a_interface_id, c.b_equipment, c.b_interface), (c.b_interface_id, c.a_equipment, c.a_interface)):
            if mine in ctx:
                ctx[mine]["connections"].append({
                    "id": c.id, "kind": c.kind, "technology": c.technology,
                    "equipment": {"id": peer_eq.id, "name": peer_eq.name},
                    "interface": {"id": peer_if.id, "name": peer_if.name} if peer_if else None,
                })
    for a in ClientAccess.query.filter(ClientAccess.interface_id.in_(ids), ClientAccess.status != "TERMINATED"):
        ctx[a.interface_id]["client"] = {"id": a.client.id, "name": a.client.name, "access_id": a.id}
    return ctx


def _with_ctx(ifaces):
    ctx = interface_context(ifaces)
    return [i.to_dict(ctx.get(i.id)) for i in ifaces]


def _natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


@bp.get("/interfaces")
@require("infra.view")
def list_interfaces():
    q = Interface.query.join(Equipment)
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Interface.name.ilike(like), Interface.description.ilike(like), Equipment.name.ilike(like)))
    for key, col in (("equipment_id", Interface.equipment_id), ("site_id", Equipment.site_id)):
        if v := request.args.get(key, type=int):
            q = q.filter(col == v)
    if st := request.args.get("allocation_status"):
        q = q.filter(Interface.allocation_status.in_(st.split(",")))
    if t := request.args.get("if_type"):
        q = q.filter(Interface.if_type == t)
    res = paginated(q.order_by(Equipment.name, Interface.name), lambda x: x)
    res["items"] = _with_ctx(res["items"])
    return jsonify(res)


@bp.get("/equipment/<int:eq_id>/interfaces")
@require("infra.view")
def equipment_interfaces(eq_id):
    e = get_eq(eq_id)
    items = sorted(e.interfaces.all(), key=lambda i: _natural_key(i.name))
    counts = {s: 0 for s in ALLOCATION_STATUSES}
    for i in items:
        counts[i.allocation_status] += 1
    return jsonify({"items": _with_ctx(items), "counts": counts})


def _check_allocation_change(i: Interface | None, v: dict):
    if "allocation_status" not in v or v["allocation_status"] is None:
        return
    new = v["allocation_status"]
    if i and new == i.allocation_status:
        return
    if new not in MANUAL_ALLOCATION:
        raise ValidationError({"allocation_status": "RESERVED and ASSIGNED are set only by the reservation workflow."})
    if i and (i.held_by_reservation_id or i.allocation_status in ("RESERVED", "ASSIGNED")):
        raise ValidationError({"allocation_status": "This port is held by a reservation or assigned to a client; release it first."})


@bp.post("/equipment/<int:eq_id>/interfaces")
@require("network.manage")
def create_interface(eq_id):
    e = get_eq(eq_id)
    v = validate(json_body(), IF_SCHEMA)
    _check_allocation_change(None, v)
    if Interface.query.filter_by(equipment_id=e.id, name=v["name"]).first():
        raise ValidationError({"name": "This equipment already has an interface with that name."})
    i = Interface(equipment_id=e.id, **{k: val for k, val in v.items() if val is not None})
    db.session.add(i)
    db.session.flush()
    audit.record("CREATE", "interface", i.id, f"{e.name} {i.name}", audit.snapshot(i, IF_FIELDS))
    db.session.commit()
    return jsonify(i.to_dict()), 201


@bp.post("/equipment/<int:eq_id>/interfaces/bulk")
@require("network.manage")
def bulk_create(eq_id):
    """Generate a numbered series, e.g. prefix 'GigabitEthernet0/0/' from 0 to 23."""
    e = get_eq(eq_id)
    data = json_body()
    v = validate(data, {
        "prefix": F("str", required=True, max_len=50),
        "start": F("int", required=True, min=0, max=9999),
        "end": F("int", required=True, min=0, max=9999),
        "suffix": F("str", max_len=10),
        "if_type": F("enum", required=True, choices=INTERFACE_TYPES),
        "speed_mbps": F("int", min=0, max=10_000_000),
        "allocation_status": F("enum", choices=MANUAL_ALLOCATION),
    })
    if v["end"] < v["start"] or v["end"] - v["start"] >= 512:
        raise ValidationError({"end": "End must be ≥ start and the series at most 512 interfaces."})
    names = [f"{v['prefix']}{n}{v.get('suffix') or ''}" for n in range(v["start"], v["end"] + 1)]
    existing = {n for (n,) in db.session.query(Interface.name).filter(Interface.equipment_id == e.id, Interface.name.in_(names))}
    if existing:
        raise ValidationError({"prefix": f"Already exist: {', '.join(sorted(existing, key=_natural_key)[:8])}"
                                         f"{'…' if len(existing) > 8 else ''}"})
    for n in names:
        db.session.add(Interface(equipment_id=e.id, name=n, if_type=v["if_type"], speed_mbps=v.get("speed_mbps"),
                                 allocation_status=v.get("allocation_status") or "FREE"))
    audit.record("BULK_CREATE", "equipment", e.id, e.name, {"interfaces": f"{names[0]} … {names[-1]}", "count": len(names)})
    db.session.commit()
    return jsonify({"created": len(names)}), 201


@bp.put("/interfaces/<int:if_id>")
@require("network.manage")
def update_interface(if_id):
    data = json_body()
    i = get_if(if_id)
    _check_version(i, data)
    v = validate(data, IF_SCHEMA, partial=True)
    if "name" in v:
        if not v["name"]:
            raise ValidationError({"name": "This field is required."})
        dup = Interface.query.filter(Interface.equipment_id == i.equipment_id, Interface.name == v["name"], Interface.id != i.id).first()
        if dup:
            raise ValidationError({"name": "This equipment already has an interface with that name."})
    _check_allocation_change(i, v)
    before = audit.snapshot(i, IF_FIELDS)
    for k, val in v.items():
        if k in ("if_type", "admin_status", "allocation_status", "is_shared") and val is None:
            continue
        setattr(i, k, val)
    db.session.flush()
    if ch := audit.diff(before, audit.snapshot(i, IF_FIELDS)):
        audit.record("UPDATE", "interface", i.id, f"{i.equipment.name} {i.name}", ch)
    db.session.commit()
    return jsonify(i.to_dict())


@bp.patch("/interfaces/<int:if_id>/status")
@require("network.manage")
def interface_status(if_id):
    i = get_if(if_id)
    v = validate(json_body(), {"status": F("enum", required=True, choices=OPERATIONAL_STATUSES), "status_note": F("str", max_len=255)})
    old = i.status
    i.status, i.status_note, i.status_source, i.status_updated_at = v["status"], v.get("status_note"), "MANUAL", utcnow()
    audit.record("STATUS_CHANGE", "interface", i.id, f"{i.equipment.name} {i.name}", {"status": {"from": old, "to": i.status}})
    db.session.commit()
    return jsonify(i.to_dict())


@bp.delete("/interfaces/<int:if_id>")
@require("network.manage")
def delete_interface(if_id):
    i = get_if(if_id)
    if i.held_by_reservation_id or ClientAccess.query.filter_by(interface_id=i.id).count():
        raise ApiError(409, "This interface is held by a reservation or referenced by a client access.", "in_use")
    audit.record("DELETE", "interface", i.id, f"{i.equipment.name} {i.name}", audit.snapshot(i, IF_FIELDS))
    db.session.delete(i)
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- connections

CONN_SCHEMA = {
    "a_equipment_id": F("fk", required=True),
    "a_interface_id": F("fk"),
    "b_equipment_id": F("fk", required=True),
    "b_interface_id": F("fk"),
    "kind": F("enum", required=True, choices=CONNECTION_KINDS),
    "technology": F("enum", required=True, choices=LINK_TECHNOLOGIES),
    "bandwidth_mbps": F("int", min=0, max=10_000_000),
    "description": F("str", max_len=255),
}
CONN_FIELDS = list(CONN_SCHEMA)


def _conn_label(c):
    a = c.a_equipment.name + (f" {c.a_interface.name}" if c.a_interface else "")
    b = c.b_equipment.name + (f" {c.b_interface.name}" if c.b_interface else "")
    return f"{a} ↔ {b}"


def _validate_connection(v, current=None):
    errors = {}
    if v["a_equipment_id"] == v["b_equipment_id"]:
        errors["b_equipment_id"] = "A connection needs two different devices."
    for side in ("a", "b"):
        if not db.session.get(Equipment, v[f"{side}_equipment_id"]):
            errors[f"{side}_equipment_id"] = "Unknown equipment."
        iid = v.get(f"{side}_interface_id")
        if iid:
            i = db.session.get(Interface, iid)
            if not i or i.equipment_id != v[f"{side}_equipment_id"]:
                errors[f"{side}_interface_id"] = "Interface does not belong to that equipment."
            elif v["kind"] == "PHYSICAL":
                q = Connection.query.filter(Connection.kind == "PHYSICAL",
                                            or_(Connection.a_interface_id == iid, Connection.b_interface_id == iid))
                if current:
                    q = q.filter(Connection.id != current.id)
                if other := q.first():
                    errors[f"{side}_interface_id"] = f"Already cabled: {_conn_label(other)}."
    if v.get("a_interface_id") and v.get("a_interface_id") == v.get("b_interface_id"):
        errors["b_interface_id"] = "Both ends cannot be the same interface."
    if errors:
        raise ValidationError(errors)


@bp.get("/connections")
@require("infra.view")
def list_connections():
    q = Connection.query
    if eid := request.args.get("equipment_id", type=int):
        q = q.filter(or_(Connection.a_equipment_id == eid, Connection.b_equipment_id == eid))
    if sid := request.args.get("site_id", type=int):
        ids = [i for (i,) in db.session.query(Equipment.id).filter(Equipment.site_id == sid)]
        q = q.filter(or_(Connection.a_equipment_id.in_(ids), Connection.b_equipment_id.in_(ids)))
    return jsonify(paginated(q.order_by(Connection.id.desc()), lambda c: c.to_dict()))


@bp.post("/connections")
@require("network.manage")
def create_connection():
    v = validate(json_body(), CONN_SCHEMA)
    _validate_connection(v)
    c = Connection(**v, status="UNKNOWN", status_source="MANUAL")
    db.session.add(c)
    db.session.flush()
    audit.record("CREATE", "connection", c.id, _conn_label(c), audit.snapshot(c, CONN_FIELDS))
    db.session.commit()
    return jsonify(c.to_dict()), 201


def _get_conn(cid):
    c = db.session.get(Connection, cid)
    if not c:
        raise ApiError(404, "Connection not found.", "not_found")
    return c


@bp.put("/connections/<int:cid>")
@require("network.manage")
def update_connection(cid):
    c = _get_conn(cid)
    v = validate(json_body(), CONN_SCHEMA)
    _validate_connection(v, c)
    before = audit.snapshot(c, CONN_FIELDS)
    for k, val in v.items():
        setattr(c, k, val)
    db.session.flush()
    if ch := audit.diff(before, audit.snapshot(c, CONN_FIELDS)):
        audit.record("UPDATE", "connection", c.id, _conn_label(c), ch)
    db.session.commit()
    return jsonify(c.to_dict())


@bp.patch("/connections/<int:cid>/status")
@require("network.manage")
def connection_status(cid):
    c = _get_conn(cid)
    v = validate(json_body(), {"status": F("enum", required=True, choices=OPERATIONAL_STATUSES), "status_note": F("str", max_len=255)})
    old = c.status
    c.status, c.status_note, c.status_source, c.status_updated_at = v["status"], v.get("status_note"), "MANUAL", utcnow()
    audit.record("STATUS_CHANGE", "connection", c.id, _conn_label(c), {"status": {"from": old, "to": c.status}})
    db.session.commit()
    return jsonify(c.to_dict())


@bp.delete("/connections/<int:cid>")
@require("network.manage")
def delete_connection(cid):
    c = _get_conn(cid)
    audit.record("DELETE", "connection", c.id, _conn_label(c), audit.snapshot(c, CONN_FIELDS))
    db.session.delete(c)
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- equipment relationships

@bp.get("/equipment/<int:eq_id>/relationships")
@require("infra.view")
def list_relationships(eq_id):
    rels = EquipmentRelationship.query.filter(or_(EquipmentRelationship.from_equipment_id == eq_id,
                                                  EquipmentRelationship.to_equipment_id == eq_id)).all()
    return jsonify([r.to_dict() for r in rels])


@bp.post("/relationships")
@require("network.manage")
def create_relationship():
    v = validate(json_body(), {"from_equipment_id": F("fk", required=True), "to_equipment_id": F("fk", required=True),
                               "relation_type": F("enum", required=True, choices=RELATIONSHIP_TYPES),
                               "description": F("str", max_len=255)})
    a, b = get_eq(v["from_equipment_id"]), get_eq(v["to_equipment_id"])
    if a.id == b.id:
        raise ValidationError({"to_equipment_id": "Choose a different device."})
    if EquipmentRelationship.query.filter(and_(EquipmentRelationship.from_equipment_id == a.id,
                                               EquipmentRelationship.to_equipment_id == b.id,
                                               EquipmentRelationship.relation_type == v["relation_type"])).first():
        raise ApiError(409, "This relationship already exists.", "duplicate")
    r = EquipmentRelationship(**v)
    db.session.add(r)
    db.session.flush()
    audit.record("CREATE", "relationship", r.id, f"{a.name} {v['relation_type']} {b.name}")
    db.session.commit()
    return jsonify(r.to_dict()), 201


@bp.delete("/relationships/<int:rid>")
@require("network.manage")
def delete_relationship(rid):
    r = db.session.get(EquipmentRelationship, rid)
    if not r:
        raise ApiError(404, "Relationship not found.", "not_found")
    audit.record("DELETE", "relationship", r.id, f"{r.from_equipment.name} {r.relation_type} {r.to_equipment.name}")
    db.session.delete(r)
    db.session.commit()
    return "", 204
