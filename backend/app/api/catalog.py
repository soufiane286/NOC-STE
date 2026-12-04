"""Locations (data centers / rooms), racks, equipment categories and manufacturers."""
from flask import Blueprint, jsonify, request

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import EQUIPMENT_DOMAINS, LOCATION_KINDS, VENDOR_KINDS, Equipment, EquipmentType, Location, Manufacturer, Rack
from ..validation import F, json_body, validate
from .sites import get_site

bp = Blueprint("catalog", __name__, url_prefix="/api")


def _get(model, oid, label):
    obj = db.session.get(model, oid)
    if not obj:
        raise ApiError(404, f"{label} not found.", "not_found")
    return obj


# ---- locations -----------------------------------------------------------------------------
LOC_SCHEMA = {
    "name": F("str", required=True, max_len=128),
    "kind": F("enum", required=True, choices=LOCATION_KINDS),
    "floor": F("str", max_len=40),
    "description": F("str", max_len=255),
}


@bp.get("/locations")
@require("infra.view")
def list_locations():
    q = Location.query
    if sid := request.args.get("site_id", type=int):
        q = q.filter_by(site_id=sid)
    return jsonify([loc.to_dict() for loc in q.order_by(Location.name)])


@bp.post("/sites/<int:site_id>/locations")
@require("infra.manage")
def create_location(site_id):
    site = get_site(site_id)
    v = validate(json_body(), LOC_SCHEMA)
    loc = Location(site_id=site.id, **v)
    db.session.add(loc)
    db.session.flush()
    audit.record("CREATE", "location", loc.id, f"{site.code} / {loc.name}", v)
    db.session.commit()
    return jsonify(loc.to_dict()), 201


@bp.put("/locations/<int:loc_id>")
@require("infra.manage")
def update_location(loc_id):
    loc = _get(Location, loc_id, "Location")
    v = validate(json_body(), LOC_SCHEMA, partial=True)
    before = audit.snapshot(loc, list(LOC_SCHEMA))
    for k, val in v.items():
        setattr(loc, k, val)
    audit.record("UPDATE", "location", loc.id, loc.name, audit.diff(before, audit.snapshot(loc, list(LOC_SCHEMA))))
    db.session.commit()
    return jsonify(loc.to_dict())


@bp.delete("/locations/<int:loc_id>")
@require("infra.manage")
def delete_location(loc_id):
    loc = _get(Location, loc_id, "Location")
    if loc.racks.count() or Equipment.query.filter_by(location_id=loc.id).count():
        raise ApiError(409, "Cannot delete: racks or equipment are still assigned to this location.", "in_use")
    audit.record("DELETE", "location", loc.id, loc.name)
    db.session.delete(loc)
    db.session.commit()
    return "", 204


# ---- racks ---------------------------------------------------------------------------------
RACK_SCHEMA = {
    "name": F("str", required=True, max_len=64),
    "height_u": F("int", required=True, min=1, max=60),
    "width_mm": F("int", min=1, max=2000),
    "depth_mm": F("int", min=1, max=2000),
    "description": F("str", max_len=255),
}


@bp.get("/racks")
@require("infra.view")
def list_racks():
    q = Rack.query.join(Location)
    if sid := request.args.get("site_id", type=int):
        q = q.filter(Location.site_id == sid)
    if lid := request.args.get("location_id", type=int):
        q = q.filter(Rack.location_id == lid)
    return jsonify([r.to_dict() for r in q.order_by(Location.name, Rack.name)])


@bp.get("/racks/<int:rack_id>")
@require("infra.view")
def get_rack(rack_id):
    r = _get(Rack, rack_id, "Rack")
    occupants = [
        {"id": e.id, "name": e.name, "rack_position": e.rack_position, "rack_units": e.rack_units,
         "type": e.equipment_type.code, "status": e.status}
        for e in r.equipment.filter(Equipment.rack_position.isnot(None)).order_by(Equipment.rack_position.desc())
    ]
    used = sum(o["rack_units"] for o in occupants)
    return jsonify(r.to_dict() | {"occupants": occupants, "used_u": used, "free_u": r.height_u - used})


@bp.post("/locations/<int:loc_id>/racks")
@require("infra.manage")
def create_rack(loc_id):
    loc = _get(Location, loc_id, "Location")
    v = validate(json_body(), RACK_SCHEMA)
    r = Rack(location_id=loc.id, **v)
    db.session.add(r)
    db.session.flush()
    audit.record("CREATE", "rack", r.id, f"{loc.name} / {r.name}", v)
    db.session.commit()
    return jsonify(r.to_dict()), 201


@bp.put("/racks/<int:rack_id>")
@require("infra.manage")
def update_rack(rack_id):
    r = _get(Rack, rack_id, "Rack")
    v = validate(json_body(), RACK_SCHEMA, partial=True)
    if "height_u" in v:
        top = max((e.rack_position + e.rack_units - 1 for e in r.equipment if e.rack_position), default=0)
        if v["height_u"] < top:
            raise ApiError(409, f"Equipment occupies up to U{top}; the rack cannot be shorter.", "conflict")
    before = audit.snapshot(r, list(RACK_SCHEMA))
    for k, val in v.items():
        setattr(r, k, val)
    audit.record("UPDATE", "rack", r.id, r.name, audit.diff(before, audit.snapshot(r, list(RACK_SCHEMA))))
    db.session.commit()
    return jsonify(r.to_dict())


@bp.delete("/racks/<int:rack_id>")
@require("infra.manage")
def delete_rack(rack_id):
    r = _get(Rack, rack_id, "Rack")
    if r.equipment.count():
        raise ApiError(409, "Cannot delete: equipment is still mounted in this rack.", "in_use")
    audit.record("DELETE", "rack", r.id, r.name)
    db.session.delete(r)
    db.session.commit()
    return "", 204


# ---- equipment categories ------------------------------------------------------------------
TYPE_SCHEMA = {
    "code": F("str", required=True, max_len=32, upper=True,
              check=lambda v: None if v.replace("_", "").isalnum() else "Use letters, digits and '_' only."),
    "name": F("str", required=True, max_len=64),
    "domain": F("enum", required=True, choices=EQUIPMENT_DOMAINS),
    "description": F("str", max_len=255),
    "color": F("str", max_len=9, check=lambda v: None if v.startswith("#") else "Use a hex colour like #3b82f6."),
    "sort_order": F("int", min=0, max=1000),
}


@bp.get("/equipment-types")
@require("infra.view")
def list_types():
    return jsonify([t.to_dict() for t in EquipmentType.query.order_by(EquipmentType.sort_order, EquipmentType.name)])


@bp.post("/equipment-types")
@require("settings.manage")
def create_type():
    v = validate(json_body(), TYPE_SCHEMA)
    t = EquipmentType(**{k: val for k, val in v.items() if val is not None})
    db.session.add(t)
    db.session.flush()
    audit.record("CREATE", "equipment_type", t.id, t.name, v)
    db.session.commit()
    return jsonify(t.to_dict()), 201


@bp.put("/equipment-types/<int:type_id>")
@require("settings.manage")
def update_type(type_id):
    t = _get(EquipmentType, type_id, "Equipment category")
    v = validate(json_body(), TYPE_SCHEMA, partial=True)
    if t.is_system and "code" in v and v["code"] != t.code:
        raise ApiError(403, "The code of a built-in category cannot be changed.", "protected")
    before = audit.snapshot(t, list(TYPE_SCHEMA))
    for k, val in v.items():
        setattr(t, k, val)
    audit.record("UPDATE", "equipment_type", t.id, t.name, audit.diff(before, audit.snapshot(t, list(TYPE_SCHEMA))))
    db.session.commit()
    return jsonify(t.to_dict())


@bp.delete("/equipment-types/<int:type_id>")
@require("settings.manage")
def delete_type(type_id):
    t = _get(EquipmentType, type_id, "Equipment category")
    if t.is_system:
        raise ApiError(403, "Built-in categories cannot be deleted.", "protected")
    if Equipment.query.filter_by(equipment_type_id=t.id).count():
        raise ApiError(409, "Cannot delete: equipment still uses this category.", "in_use")
    audit.record("DELETE", "equipment_type", t.id, t.name)
    db.session.delete(t)
    db.session.commit()
    return "", 204


# ---- vendors (manufacturers, suppliers, integrators) -----------------------------------------
MFR_SCHEMA = {
    "name": F("str", required=True, max_len=100),
    "kind": F("enum", choices=VENDOR_KINDS),
    "website": F("str", max_len=255),
    "account_number": F("str", max_len=100),
    "contact_name": F("str", max_len=128),
    "contact_email": F("str", max_len=255, check=lambda v: None if "@" in v else "Must be a valid e-mail address."),
    "contact_phone": F("str", max_len=40),
    "support_phone": F("str", max_len=40),
    "support_email": F("str", max_len=255, check=lambda v: None if "@" in v else "Must be a valid e-mail address."),
    "support_portal": F("str", max_len=255),
    "escalation_notes": F("text", max_len=5000),
    "notes": F("text", max_len=5000),
}


def _vendor_stats(ids):
    from datetime import date, timedelta

    from sqlalchemy import func

    soon = date.today() + timedelta(days=90)
    counts = dict(db.session.query(Equipment.manufacturer_id, func.count()).filter(Equipment.manufacturer_id.in_(ids or [0]))
                  .group_by(Equipment.manufacturer_id).all())
    expiring = dict(db.session.query(Equipment.manufacturer_id, func.count()).filter(
        Equipment.manufacturer_id.in_(ids or [0]), Equipment.support_expiration.isnot(None),
        Equipment.support_expiration <= soon).group_by(Equipment.manufacturer_id).all())
    return counts, expiring


@bp.get("/manufacturers")
@require("infra.view")
def list_mfrs():
    q = Manufacturer.query
    if s := request.args.get("q", "").strip():
        q = q.filter(Manufacturer.name.ilike(f"%{s}%"))
    if k := request.args.get("kind"):
        q = q.filter(Manufacturer.kind == k)
    items = q.order_by(Manufacturer.name).all()
    counts, expiring = _vendor_stats([m.id for m in items])
    return jsonify([m.to_dict({"equipment_count": counts.get(m.id, 0), "support_expiring": expiring.get(m.id, 0)}) for m in items])


@bp.get("/manufacturers/<int:mid>")
@require("infra.view")
def get_mfr(mid):
    m = _get(Manufacturer, mid, "Vendor")
    eqs = Equipment.query.filter_by(manufacturer_id=m.id).order_by(Equipment.name).all()
    models = {}
    for e in eqs:
        models[e.model or "—"] = models.get(e.model or "—", 0) + 1
    counts, expiring = _vendor_stats([m.id])
    return jsonify(m.to_dict({
        "equipment_count": counts.get(m.id, 0), "support_expiring": expiring.get(m.id, 0),
        "models": [{"model": k, "count": v} for k, v in sorted(models.items(), key=lambda x: -x[1])],
        "equipment": [{"id": e.id, "name": e.name, "model": e.model, "type": e.equipment_type.code, "site": e.site.code,
                       "status": e.status, "serial_number": e.serial_number,
                       "support_contract_ref": e.support_contract_ref,
                       "support_expiration": e.support_expiration.isoformat() if e.support_expiration else None,
                       "warranty_expiration": e.warranty_expiration.isoformat() if e.warranty_expiration else None}
                      for e in eqs],
    }))


@bp.post("/manufacturers")
@require("infra.manage")
def create_mfr():
    v = validate(json_body(), MFR_SCHEMA)
    if Manufacturer.query.filter(Manufacturer.name == v["name"]).first():
        raise ValidationError({"name": "A vendor with this name already exists."})
    m = Manufacturer(**{k: val for k, val in v.items() if val is not None})
    db.session.add(m)
    db.session.flush()
    audit.record("CREATE", "manufacturer", m.id, m.name, v)
    db.session.commit()
    return jsonify(m.to_dict()), 201


@bp.put("/manufacturers/<int:mid>")
@require("infra.manage")
def update_mfr(mid):
    m = _get(Manufacturer, mid, "Vendor")
    v = validate(json_body(), MFR_SCHEMA, partial=True)
    if v.get("name") and Manufacturer.query.filter(Manufacturer.name == v["name"], Manufacturer.id != m.id).first():
        raise ValidationError({"name": "A vendor with this name already exists."})
    before = audit.snapshot(m, list(MFR_SCHEMA))
    for k, val in v.items():
        if k in ("name", "kind") and val is None:
            continue
        setattr(m, k, val)
    audit.record("UPDATE", "manufacturer", m.id, m.name, audit.diff(before, audit.snapshot(m, list(MFR_SCHEMA))))
    db.session.commit()
    return jsonify(m.to_dict())


@bp.delete("/manufacturers/<int:mid>")
@require("infra.manage")
def delete_mfr(mid):
    m = _get(Manufacturer, mid, "Vendor")
    if Equipment.query.filter_by(manufacturer_id=m.id).count():
        raise ApiError(409, "Cannot delete: equipment references this vendor.", "in_use")
    audit.record("DELETE", "manufacturer", m.id, m.name)
    db.session.delete(m)
    db.session.commit()
    return "", 204
