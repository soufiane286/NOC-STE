"""VLAN management: allocation scopes, pools, inventory. Client assignments are created by the workflow."""
from flask import Blueprint, jsonify, request
from sqlalchemy import func, or_

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..graph import upstream_pes
from ..models import (
    REUSE_POLICIES, SCOPE_TYPES, VLAN_STATUSES, ClientAccess, Equipment, Site, VlanAssignment, VlanInventory, VlanPool,
    VlanScope,
)
from ..validation import F, json_body, paginated, validate
from .equipment import get_eq

bp = Blueprint("vlans", __name__, url_prefix="/api")

MANUAL_VLAN = ("AVAILABLE", "OUT_OF_SERVICE", "NEEDS_VALIDATION")

SCOPE_SCHEMA = {
    "name": F("str", required=True, max_len=100),
    "scope_type": F("enum", required=True, choices=SCOPE_TYPES),
    "site_id": F("fk"),
    "equipment_id": F("fk"),
    "network_domain": F("str", max_len=64, upper=True),
    "reuse_policy": F("enum", required=True, choices=REUSE_POLICIES),
    "description": F("str", max_len=255),
}


def get_scope(sid) -> VlanScope:
    s = db.session.get(VlanScope, sid)
    if not s:
        raise ApiError(404, "VLAN scope not found.", "not_found")
    return s


def _scope_counts(ids):
    rows = db.session.query(VlanInventory.scope_id, VlanInventory.status, func.count(VlanInventory.id)) \
        .filter(VlanInventory.scope_id.in_(ids)).group_by(VlanInventory.scope_id, VlanInventory.status).all() if ids else []
    out = {i: {s: 0 for s in VLAN_STATUSES} for i in ids}
    for sid, st, c in rows:
        out[sid][st] = c
    return out


def _clean_scope(v, member_ids):
    t = v["scope_type"]
    errors = {}
    if t == "SITE":
        if not v.get("site_id") or not db.session.get(Site, v["site_id"]):
            errors["site_id"] = "A site-based scope needs a site."
        v["equipment_id"] = None
    elif t in ("EQUIPMENT", "PE"):
        e = db.session.get(Equipment, v.get("equipment_id") or 0)
        if not e:
            errors["equipment_id"] = "Select the equipment that owns this VLAN space."
        elif t == "PE" and e.equipment_type.code != "PE":
            errors["equipment_id"] = "A PE-based scope must reference PE equipment."
        v["site_id"] = None
    elif t == "DOMAIN":
        if not v.get("network_domain"):
            errors["network_domain"] = "Name the shared network domain."
    if t in ("DOMAIN", "CUSTOM") and not member_ids:
        errors["member_site_ids"] = "Select the sites that share this scope."
    if errors:
        raise ValidationError(errors)
    sites = Site.query.filter(Site.id.in_(member_ids)).all() if member_ids else []
    if len(sites) != len(set(member_ids or [])):
        raise ValidationError({"member_site_ids": "Unknown site in selection."})
    return v, sites if t in ("DOMAIN", "CUSTOM") else []


@bp.get("/vlan-scopes")
@require("infra.view")
def list_scopes():
    scopes = VlanScope.query.order_by(VlanScope.name).all()
    counts = _scope_counts([s.id for s in scopes])
    pools = {}
    for p in VlanPool.query.all():
        pools.setdefault(p.scope_id, []).append(p.to_dict())
    return jsonify([s.to_dict({"counts": counts[s.id], "pools": pools.get(s.id, [])}) for s in scopes])


def compatible_scopes(equipment: Equipment):
    """Scopes that govern VLANs on this device: its own, its site's, shared domains with its site, and its PEs'."""
    pes = upstream_pes(equipment.id)
    out = []
    for s in VlanScope.query.order_by(VlanScope.name):
        if s.scope_type == "EQUIPMENT" and s.equipment_id == equipment.id:
            out.append((s, "Equipment scope"))
        elif s.scope_type == "PE" and s.equipment_id in pes:
            out.append((s, f"PE scope of {s.equipment.name}"))
        elif s.scope_type == "SITE" and s.site_id == equipment.site_id:
            out.append((s, "Site scope"))
        elif s.scope_type in ("DOMAIN", "CUSTOM") and any(m.id == equipment.site_id for m in s.member_sites):
            out.append((s, f"{s.scope_type.title()} scope including this site"))
    return out


@bp.get("/vlan-scopes/compatible")
@require("infra.view")
def compatible():
    e = get_eq(request.args.get("equipment_id", type=int) or 0)
    res = compatible_scopes(e)
    counts = _scope_counts([s.id for s, _ in res])
    return jsonify([s.to_dict({"reason": why, "counts": counts[s.id]}) for s, why in res])


@bp.post("/vlan-scopes")
@require("network.manage")
def create_scope():
    data = json_body()
    v, sites = _clean_scope(validate(data, SCOPE_SCHEMA), data.get("member_site_ids") or [])
    if VlanScope.query.filter_by(name=v["name"]).first():
        raise ValidationError({"name": "A scope with this name exists."})
    s = VlanScope(**v)
    s.member_sites = sites
    db.session.add(s)
    db.session.flush()
    audit.record("CREATE", "vlan_scope", s.id, s.name, v | {"member_sites": [x.code for x in sites]})
    db.session.commit()
    return jsonify(s.to_dict()), 201


@bp.put("/vlan-scopes/<int:sid>")
@require("network.manage")
def update_scope(sid):
    s = get_scope(sid)
    data = json_body()
    v, sites = _clean_scope(validate(data, SCOPE_SCHEMA), data.get("member_site_ids") or [])
    if v["scope_type"] != s.scope_type and s.vlans.count():
        raise ValidationError({"scope_type": "The scope type cannot change once VLANs exist in it."})
    if s.reuse_policy == "SHARED" and v["reuse_policy"] == "EXCLUSIVE":
        multi = db.session.query(VlanAssignment.vlan_inventory_id).join(VlanInventory) \
            .filter(VlanInventory.scope_id == s.id, VlanAssignment.active.is_(True)) \
            .group_by(VlanAssignment.vlan_inventory_id).having(func.count() > 1).first()
        if multi:
            raise ValidationError({"reuse_policy": "Some VLANs in this scope are assigned more than once."})
    before = audit.snapshot(s, list(SCOPE_SCHEMA))
    for k, val in v.items():
        setattr(s, k, val)
    s.member_sites = sites
    audit.record("UPDATE", "vlan_scope", s.id, s.name, audit.diff(before, audit.snapshot(s, list(SCOPE_SCHEMA))))
    db.session.commit()
    return jsonify(s.to_dict())


@bp.delete("/vlan-scopes/<int:sid>")
@require("network.manage")
def delete_scope(sid):
    s = get_scope(sid)
    if s.vlans.count():
        raise ApiError(409, "Cannot delete: the scope still contains VLANs.", "in_use")
    VlanPool.query.filter_by(scope_id=s.id).delete()
    audit.record("DELETE", "vlan_scope", s.id, s.name)
    db.session.delete(s)
    db.session.commit()
    return "", 204


@bp.post("/vlan-scopes/<int:sid>/pools")
@require("network.manage")
def create_pool(sid):
    s = get_scope(sid)
    v = validate(json_body(), {
        "name": F("str", required=True, max_len=100),
        "range_start": F("int", required=True, min=1, max=4094),
        "range_end": F("int", required=True, min=1, max=4094),
        "purpose": F("str", max_len=100),
        "initial_status": F("enum", choices=("AVAILABLE", "NEEDS_VALIDATION")),
    })
    if v["range_end"] < v["range_start"]:
        raise ValidationError({"range_end": "End must be ≥ start."})
    status = v.pop("initial_status", None) or "AVAILABLE"
    p = VlanPool(scope_id=s.id, **v)
    db.session.add(p)
    db.session.flush()
    existing = {x for (x,) in db.session.query(VlanInventory.vlan_id).filter(
        VlanInventory.scope_id == s.id, VlanInventory.vlan_id.between(v["range_start"], v["range_end"]))}
    created = 0
    for vid in range(v["range_start"], v["range_end"] + 1):
        if vid not in existing:
            db.session.add(VlanInventory(scope_id=s.id, pool_id=p.id, vlan_id=vid, status=status))
            created += 1
    audit.record("CREATE", "vlan_pool", p.id, f"{s.name} {p.name} {v['range_start']}-{v['range_end']}",
                 {"created": created, "skipped_existing": len(existing), "status": status})
    db.session.commit()
    return jsonify(p.to_dict() | {"created": created, "skipped_existing": len(existing)}), 201


@bp.delete("/vlan-pools/<int:pid>")
@require("network.manage")
def delete_pool(pid):
    p = db.session.get(VlanPool, pid)
    if not p:
        raise ApiError(404, "Pool not found.", "not_found")
    vlans = VlanInventory.query.filter_by(pool_id=p.id).all()
    busy = [x.vlan_id for x in vlans if x.status in ("RESERVED", "ASSIGNED") or x.held_by_reservation_id]
    if busy or VlanAssignment.query.filter(VlanAssignment.vlan_inventory_id.in_([x.id for x in vlans] or [0])).count():
        raise ApiError(409, "Cannot delete: some VLANs in this pool are or were assigned.", "in_use")
    for x in vlans:
        db.session.delete(x)
    audit.record("DELETE", "vlan_pool", p.id, p.name, {"removed_vlans": len(vlans)})
    db.session.delete(p)
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- inventory

def _vlan_clients(ids):
    out = {}
    if not ids:
        return out
    for a in VlanAssignment.query.filter(VlanAssignment.vlan_inventory_id.in_(ids), VlanAssignment.active.is_(True)):
        acc = db.session.get(ClientAccess, a.client_access_id)
        out.setdefault(a.vlan_inventory_id, []).append({"client_id": acc.client.id, "client": acc.client.name, "access_id": acc.id})
    return out


@bp.get("/vlans")
@require("infra.view")
def list_vlans():
    q = VlanInventory.query
    if sid := request.args.get("scope_id", type=int):
        q = q.filter(VlanInventory.scope_id == sid)
    if st := request.args.get("status"):
        q = q.filter(VlanInventory.status.in_(st.split(",")))
    if s := request.args.get("q", "").strip():
        q = q.filter(or_(VlanInventory.vlan_id == int(s)) if s.isdigit() else VlanInventory.name.ilike(f"%{s}%"))
    res = paginated(q.order_by(VlanInventory.scope_id, VlanInventory.vlan_id), lambda x: x)
    clients = _vlan_clients([x.id for x in res["items"]])
    res["items"] = [x.to_dict({"clients": clients.get(x.id, [])}) for x in res["items"]]
    return jsonify(res)


@bp.get("/vlans/allocatable")
@require("infra.view")
def allocatable():
    """VLANs that may be proposed in a reservation for this scope (NEEDS_VALIDATION is never offered)."""
    s = get_scope(request.args.get("scope_id", type=int) or 0)
    statuses = ("AVAILABLE",) if s.reuse_policy == "EXCLUSIVE" else ("AVAILABLE", "RESERVED", "ASSIGNED")
    q = VlanInventory.query.filter(VlanInventory.scope_id == s.id, VlanInventory.status.in_(statuses))
    if v := request.args.get("q", "").strip():
        if v.isdigit():
            q = q.filter(VlanInventory.vlan_id == int(v))
    items = q.order_by(VlanInventory.vlan_id).limit(500).all()
    return jsonify({"scope": s.to_dict(), "items": [x.to_dict() for x in items]})


VLAN_SCHEMA = {"vlan_id": F("int", required=True, min=1, max=4094), "name": F("str", max_len=100),
               "status": F("enum", choices=MANUAL_VLAN), "description": F("str", max_len=255)}


@bp.post("/vlan-scopes/<int:sid>/vlans")
@require("network.manage")
def create_vlan(sid):
    s = get_scope(sid)
    v = validate(json_body(), VLAN_SCHEMA)
    if VlanInventory.query.filter_by(scope_id=s.id, vlan_id=v["vlan_id"]).first():
        raise ValidationError({"vlan_id": f"VLAN {v['vlan_id']} already exists in scope {s.name}."})
    x = VlanInventory(scope_id=s.id, **{k: val for k, val in v.items() if val is not None})
    db.session.add(x)
    db.session.flush()
    audit.record("CREATE", "vlan", x.id, f"{s.name} VLAN {x.vlan_id}", v)
    db.session.commit()
    return jsonify(x.to_dict()), 201


def _get_vlan(vid):
    x = db.session.get(VlanInventory, vid)
    if not x:
        raise ApiError(404, "VLAN not found.", "not_found")
    return x


@bp.put("/vlans/<int:vid>")
@require("network.manage")
def update_vlan(vid):
    x = _get_vlan(vid)
    v = validate(json_body(), {k: f for k, f in VLAN_SCHEMA.items() if k != "vlan_id"}, partial=True)
    if v.get("status") and v["status"] != x.status and (x.status in ("RESERVED", "ASSIGNED") or x.held_by_reservation_id):
        raise ValidationError({"status": "This VLAN is held or assigned; release it through the client workflow."})
    before = audit.snapshot(x, ["name", "status", "description"])
    for k, val in v.items():
        if k == "status" and val is None:
            continue
        setattr(x, k, val)
    audit.record("UPDATE", "vlan", x.id, f"{x.scope.name} VLAN {x.vlan_id}", audit.diff(before, audit.snapshot(x, ["name", "status", "description"])))
    db.session.commit()
    return jsonify(x.to_dict())


@bp.post("/vlans/bulk-status")
@require("network.manage")
def bulk_status():
    """Bulk validate / take out of service. Held or assigned VLANs are skipped and reported."""
    data = json_body()
    v = validate(data, {"status": F("enum", required=True, choices=MANUAL_VLAN)})
    ids = [int(i) for i in data.get("ids") or []][:5000]
    changed, skipped = 0, []
    for x in VlanInventory.query.filter(VlanInventory.id.in_(ids or [0])):
        if x.status in ("RESERVED", "ASSIGNED") or x.held_by_reservation_id:
            skipped.append(x.vlan_id)
            continue
        if x.status != v["status"]:
            x.status = v["status"]
            changed += 1
    audit.record("BULK_STATUS", "vlan", None, f"{changed} VLAN(s) → {v['status']}", {"skipped": skipped[:50]})
    db.session.commit()
    return jsonify({"changed": changed, "skipped": skipped})


@bp.delete("/vlans/<int:vid>")
@require("network.manage")
def delete_vlan(vid):
    x = _get_vlan(vid)
    if x.status in ("RESERVED", "ASSIGNED") or x.held_by_reservation_id or VlanAssignment.query.filter_by(vlan_inventory_id=x.id).count():
        raise ApiError(409, "Cannot delete a VLAN that is or was assigned; mark it OUT_OF_SERVICE instead.", "in_use")
    audit.record("DELETE", "vlan", x.id, f"{x.scope.name} VLAN {x.vlan_id}")
    db.session.delete(x)
    db.session.commit()
    return "", 204
