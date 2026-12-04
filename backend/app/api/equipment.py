import hashlib
import os
import uuid

from flask import Blueprint, current_app, jsonify, request, send_file
from sqlalchemy import or_

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import (
    OPERATIONAL_STATUSES, Document, Equipment, EquipmentType, Location, Manufacturer, Rack, Site, utcnow,
)
from ..validation import F, json_body, paginated, validate
from .sites import _check_version

bp = Blueprint("equipment", __name__, url_prefix="/api/equipment")

SCHEMA = {
    "name": F("str", required=True, max_len=128),
    "hostname": F("str", max_len=128),
    "asset_ref": F("str", max_len=64),
    "equipment_type_id": F("fk", required=True),
    "manufacturer_id": F("fk"),
    "model": F("str", max_len=100),
    "serial_number": F("str", max_len=100),
    "hardware_version": F("str", max_len=64),
    "software_version": F("str", max_len=64),
    "management_ip": F("ip"),
    "mac_address": F("mac"),
    "site_id": F("fk", required=True),
    "location_id": F("fk"),
    "rack_id": F("fk"),
    "rack_position": F("int", min=1, max=60),
    "rack_units": F("int", min=1, max=60),
    "installation_date": F("date"),
    "warranty_expiration": F("date"),
    "support_contract_ref": F("str", max_len=100),
    "support_expiration": F("date"),
    "description": F("text", max_len=10000),
}
FIELDS = list(SCHEMA)
STATUS_SCHEMA = {"status": F("enum", required=True, choices=OPERATIONAL_STATUSES), "status_note": F("str", max_len=255)}


def get_eq(eq_id) -> Equipment:
    e = db.session.get(Equipment, eq_id)
    if not e:
        raise ApiError(404, "Equipment not found.", "not_found")
    return e


def _label(e):
    return f"{e.name}" + (f" ({e.hostname})" if e.hostname else "")


def _resolve_and_check(values: dict, current: Equipment | None):
    """Validate references, uniqueness and rack placement. Locks the rack row to serialise placements."""
    merged = {f: getattr(current, f) for f in FIELDS} if current else {}
    merged.update(values)
    errors = {}

    if not db.session.get(Site, merged["site_id"]):
        errors["site_id"] = "Unknown site."
    if not db.session.get(EquipmentType, merged["equipment_type_id"]):
        errors["equipment_type_id"] = "Unknown equipment category."
    if merged.get("manufacturer_id") and not db.session.get(Manufacturer, merged["manufacturer_id"]):
        errors["manufacturer_id"] = "Unknown manufacturer."

    rack = None
    if merged.get("rack_id"):
        rack = db.session.query(Rack).filter_by(id=merged["rack_id"]).with_for_update().first()
        if not rack:
            errors["rack_id"] = "Unknown rack."
        elif rack.location.site_id != merged["site_id"]:
            errors["rack_id"] = "This rack belongs to another site."
        else:
            if merged.get("location_id") and merged["location_id"] != rack.location_id:
                errors["location_id"] = "The rack is in a different location."
            values["location_id"] = merged["location_id"] = rack.location_id
    elif merged.get("rack_position"):
        errors["rack_position"] = "Select a rack before setting a rack position."
    if merged.get("location_id") and "location_id" not in errors:
        loc = db.session.get(Location, merged["location_id"])
        if not loc or loc.site_id != merged["site_id"]:
            errors["location_id"] = "This location belongs to another site."

    units = merged.get("rack_units") or 1
    if not current or "rack_units" in values:
        values["rack_units"] = units
    pos = merged.get("rack_position")
    if rack and pos:
        top = pos + units - 1
        if top > rack.height_u:
            errors["rack_position"] = f"U{pos}–U{top} exceeds the rack height ({rack.height_u}U)."
        else:
            q = Equipment.query.filter(Equipment.rack_id == rack.id, Equipment.rack_position.isnot(None))
            if current:
                q = q.filter(Equipment.id != current.id)
            for other in q:
                o_top = other.rack_position + other.rack_units - 1
                if other.rack_position <= top and pos <= o_top:
                    errors["rack_position"] = (
                        f"Overlaps {other.name} at U{other.rack_position}–U{o_top}."
                    )
                    break

    for field, col in (("hostname", Equipment.hostname), ("asset_ref", Equipment.asset_ref),
                       ("serial_number", Equipment.serial_number), ("management_ip", Equipment.management_ip)):
        val = values.get(field)
        if val:
            q = Equipment.query.filter(col == val)
            if current:
                q = q.filter(Equipment.id != current.id)
            if dup := q.first():
                errors[field] = f"Already used by {dup.name}."
    if errors:
        raise ValidationError(errors)


@bp.get("")
@require("infra.view")
def list_equipment():
    q = Equipment.query.join(Site).join(EquipmentType)
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(
            Equipment.name.ilike(like), Equipment.hostname.ilike(like), Equipment.management_ip.ilike(like),
            Equipment.serial_number.ilike(like), Equipment.asset_ref.ilike(like), Equipment.model.ilike(like),
        ))
    if sid := request.args.get("site_id", type=int):
        q = q.filter(Equipment.site_id == sid)
    if tid := request.args.get("type_id", type=int):
        q = q.filter(Equipment.equipment_type_id == tid)
    if code := request.args.get("type"):
        q = q.filter(EquipmentType.code.in_(code.upper().split(",")))
    if st := request.args.get("status"):
        q = q.filter(Equipment.status == st)
    if mid := request.args.get("manufacturer_id", type=int):
        q = q.filter(Equipment.manufacturer_id == mid)
    if rid := request.args.get("rack_id", type=int):
        q = q.filter(Equipment.rack_id == rid)
    sort = request.args.get("sort", "name")
    col = {"name": Equipment.name, "hostname": Equipment.hostname, "site": Site.name,
           "type": EquipmentType.sort_order, "status": Equipment.status,
           "updated": Equipment.updated_at.desc()}.get(sort, Equipment.name)
    return jsonify(paginated(q.order_by(col, Equipment.id), lambda e: e.to_dict()))


@bp.get("/<int:eq_id>")
@require("infra.view")
def get_one(eq_id):
    e = get_eq(eq_id)
    return jsonify(e.to_dict() | {"documents": [d.to_dict() for d in _docs(e)]})


@bp.post("")
@require("infra.manage")
def create():
    v = validate(json_body(), SCHEMA)
    _resolve_and_check(v, None)
    e = Equipment(**v, status="UNKNOWN", status_source="MANUAL")
    db.session.add(e)
    db.session.flush()
    audit.record("CREATE", "equipment", e.id, _label(e), audit.snapshot(e, FIELDS))
    db.session.commit()
    return jsonify(e.to_dict()), 201


@bp.put("/<int:eq_id>")
@require("infra.manage")
def update(eq_id):
    data = json_body()
    e = get_eq(eq_id)
    _check_version(e, data)
    v = validate(data, SCHEMA, partial=True)
    for req in ("name", "site_id", "equipment_type_id"):
        if req in v and v[req] is None:
            raise ValidationError({req: "This field is required."})
    if "rack_id" in v and v["rack_id"] is None:
        v.setdefault("rack_position", None)  # unmounting clears the position
    _resolve_and_check(v, e)
    before = audit.snapshot(e, FIELDS)
    for k, val in v.items():
        setattr(e, k, val)
    db.session.flush()
    if changes := audit.diff(before, audit.snapshot(e, FIELDS)):
        audit.record("UPDATE", "equipment", e.id, _label(e), changes)
    db.session.commit()
    return jsonify(e.to_dict())


@bp.patch("/<int:eq_id>/status")
@require("infra.status")
def update_status(eq_id):
    e = get_eq(eq_id)
    v = validate(json_body(), STATUS_SCHEMA)
    before = {"status": e.status}
    e.status, e.status_note = v["status"], v.get("status_note")
    e.status_source, e.status_updated_at = "MANUAL", utcnow()
    audit.record("STATUS_CHANGE", "equipment", e.id, _label(e),
                 audit.diff(before, {"status": e.status}) | ({"note": v["status_note"]} if v.get("status_note") else {}))
    db.session.commit()
    return jsonify(e.to_dict())


@bp.delete("/<int:eq_id>")
@require("infra.manage")
def delete(eq_id):
    e = get_eq(eq_id)
    from ..models import ClientAccess, Reservation

    if ClientAccess.query.filter_by(equipment_id=e.id).count() or Reservation.query.filter_by(equipment_id=e.id).count():
        raise ApiError(409, "Cannot delete: client accesses or reservations reference this equipment.", "in_use")
    from ..models import VlanScope

    if VlanScope.query.filter_by(equipment_id=e.id).count():
        raise ApiError(409, "Cannot delete: a VLAN scope is attached to this equipment.", "in_use")
    files = [d.stored_name for d in _docs(e)]
    audit.record("DELETE", "equipment", e.id, _label(e), audit.snapshot(e, FIELDS))
    Document.query.filter_by(equipment_id=e.id).delete()
    db.session.delete(e)
    db.session.commit()
    for name in files:
        _remove_file(name)
    return "", 204


# ---- documents -----------------------------------------------------------------------------

def _docs(e):
    return Document.query.filter_by(equipment_id=e.id).order_by(Document.uploaded_at.desc()).all()


def _upload_dir():
    path = current_app.config["UPLOAD_DIR"]
    os.makedirs(path, exist_ok=True)
    return path


def _remove_file(stored_name):
    try:
        os.remove(os.path.join(_upload_dir(), stored_name))
    except FileNotFoundError:
        pass


@bp.post("/<int:eq_id>/documents")
@require("infra.manage")
def upload_document(eq_id):
    e = get_eq(eq_id)
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValidationError({"file": "Choose a file to upload."})
    name = os.path.basename(f.filename.replace("\\", "/"))[:255]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in current_app.config["ALLOWED_UPLOAD_EXT"]:
        raise ValidationError({"file": f"File type .{ext or '?'} is not allowed."})
    content = f.read()
    if len(content) > current_app.config["MAX_UPLOAD_BYTES"]:
        raise ValidationError({"file": f"File is larger than {current_app.config['MAX_UPLOAD_BYTES'] // 1048576} MB."})
    stored = f"{uuid.uuid4().hex}.{ext}"
    with open(os.path.join(_upload_dir(), stored), "wb") as out:
        out.write(content)
    from flask import g

    doc = Document(
        equipment_id=e.id, original_name=name, stored_name=stored, content_type=f.mimetype,
        size_bytes=len(content), sha256=hashlib.sha256(content).hexdigest(),
        description=(request.form.get("description") or "")[:255] or None, uploaded_by_id=g.user.id,
    )
    db.session.add(doc)
    db.session.flush()
    audit.record("UPLOAD", "equipment", e.id, _label(e), {"document": name})
    db.session.commit()
    return jsonify(doc.to_dict()), 201


@bp.get("/<int:eq_id>/documents/<int:doc_id>")
@require("infra.view")
def download_document(eq_id, doc_id):
    doc = Document.query.filter_by(id=doc_id, equipment_id=eq_id).first()
    if not doc:
        raise ApiError(404, "Document not found.", "not_found")
    path = os.path.join(_upload_dir(), doc.stored_name)
    if not os.path.exists(path):
        raise ApiError(410, "The stored file is missing.", "gone")
    return send_file(path, as_attachment=True, download_name=doc.original_name,
                     mimetype=doc.content_type or "application/octet-stream")


@bp.delete("/<int:eq_id>/documents/<int:doc_id>")
@require("infra.manage")
def delete_document(eq_id, doc_id):
    doc = Document.query.filter_by(id=doc_id, equipment_id=eq_id).first()
    if not doc:
        raise ApiError(404, "Document not found.", "not_found")
    e = get_eq(eq_id)
    audit.record("DELETE_DOCUMENT", "equipment", e.id, _label(e), {"document": doc.original_name})
    stored = doc.stored_name
    db.session.delete(doc)
    db.session.commit()
    _remove_file(stored)
    return "", 204
