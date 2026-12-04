"""Incidents & maintenance (lightweight operational records)."""
import hashlib
import os
import uuid

from flask import Blueprint, current_app, g, jsonify, request, send_file
from sqlalchemy import or_

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import (
    INCIDENT_STATUSES, MAINT_KINDS, MAINT_STATUSES, PRIORITIES, Client, Document, Equipment, Incident,
    IncidentComment, MaintenanceRecord, Site, User, utcnow,
)
from ..notify import notify
from ..permissions import has_permission
from ..validation import F, json_body, paginated, validate

bp = Blueprint("operations", __name__, url_prefix="/api")

INC_SCHEMA = {
    "title": F("str", required=True, max_len=200),
    "description": F("text", max_len=20000),
    "priority": F("enum", required=True, choices=PRIORITIES),
    "site_id": F("fk"),
    "equipment_id": F("fk"),
    "client_id": F("fk"),
    "assigned_to_id": F("fk"),
}


def _refs(v):
    errors = {}
    for key, model in (("site_id", Site), ("equipment_id", Equipment), ("client_id", Client), ("assigned_to_id", User),
                       ("technician_id", User)):
        if v.get(key) and not db.session.get(model, v[key]):
            errors[key] = "Unknown reference."
    if v.get("equipment_id") and not v.get("site_id") and "equipment_id" not in errors:
        v["site_id"] = db.session.get(Equipment, v["equipment_id"]).site_id
    if errors:
        raise ValidationError(errors)


def get_incident(iid) -> Incident:
    i = db.session.get(Incident, iid)
    if not i:
        raise ApiError(404, "Incident not found.", "not_found")
    return i


@bp.get("/incidents")
@require("infra.view")
def list_incidents():
    q = Incident.query
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(Incident.title.ilike(like), Incident.reference.ilike(like)))
    for key in ("status", "priority"):
        if v := request.args.get(key):
            q = q.filter(getattr(Incident, key).in_(v.split(",")))
    for key in ("site_id", "equipment_id", "client_id", "assigned_to_id"):
        if v := request.args.get(key, type=int):
            q = q.filter(getattr(Incident, key) == v)
    if request.args.get("open") == "1":
        q = q.filter(Incident.status.in_(("OPEN", "IN_PROGRESS")))
    return jsonify(paginated(q.order_by(Incident.status, Incident.priority, Incident.opened_at.desc()), lambda i: i.to_dict()))


@bp.get("/incidents/<int:iid>")
@require("infra.view")
def get_one(iid):
    i = get_incident(iid)
    docs = Document.query.filter_by(incident_id=i.id).order_by(Document.uploaded_at.desc()).all()
    return jsonify(i.to_dict(full=True) | {"documents": [d.to_dict() for d in docs],
                                           "maintenance": [m.to_dict() for m in MaintenanceRecord.query.filter_by(incident_id=i.id)]})


@bp.post("/incidents")
@require("ops.create")
def create_incident():
    v = validate(json_body(), INC_SCHEMA)
    if v.get("assigned_to_id") and not has_permission(g.user.role_code, "ops.manage"):
        v["assigned_to_id"] = None
    _refs(v)
    i = Incident(reference=f"TMP-{uuid.uuid4().hex[:18]}", opened_by_id=g.user.id, **v)
    db.session.add(i)
    db.session.flush()
    i.reference = f"INC-{utcnow():%y%m%d}-{i.id:04d}"
    if i.assigned_to:
        notify([i.assigned_to], "incident_assigned", f"{i.reference} assigned to you: {i.title}", None, f"/incidents/{i.id}", g.user.id)
    audit.record("CREATE", "incident", i.id, f"{i.reference} {i.title}", {"priority": i.priority})
    db.session.commit()
    return jsonify(i.to_dict(full=True)), 201


@bp.put("/incidents/<int:iid>")
@require("ops.manage")
def update_incident(iid):
    i = get_incident(iid)
    data = json_body()
    v = validate(data, INC_SCHEMA | {"status": F("enum", choices=INCIDENT_STATUSES), "resolution": F("text", max_len=20000)},
                 partial=True)
    _refs(v)
    if v.get("status") in ("RESOLVED", "CLOSED") and not (v.get("resolution") or i.resolution):
        raise ValidationError({"resolution": "Describe the resolution before resolving or closing."})
    fields = list(INC_SCHEMA) + ["status", "resolution"]
    before = audit.snapshot(i, fields)
    prev_assignee = i.assigned_to_id
    for k, val in v.items():
        if k in ("status", "priority", "title") and val is None:
            continue
        setattr(i, k, val)
    if i.status in ("RESOLVED", "CLOSED") and not i.resolved_at:
        i.resolved_at = utcnow()
    if i.status in ("OPEN", "IN_PROGRESS"):
        i.resolved_at = None
    db.session.flush()
    if i.assigned_to_id and i.assigned_to_id != prev_assignee:
        notify([i.assigned_to], "incident_assigned", f"{i.reference} assigned to you: {i.title}", None, f"/incidents/{i.id}", g.user.id)
    if ch := audit.diff(before, audit.snapshot(i, fields)):
        audit.record("UPDATE", "incident", i.id, f"{i.reference} {i.title}", ch)
    db.session.commit()
    return jsonify(i.to_dict(full=True))


@bp.post("/incidents/<int:iid>/comments")
@require("ops.create")
def comment(iid):
    i = get_incident(iid)
    body = (json_body().get("body") or "").strip()
    if not body:
        raise ValidationError({"body": "Write a comment."})
    db.session.add(IncidentComment(incident_id=i.id, user_id=g.user.id, username=g.user.username, body=body[:10000]))
    i.updated_at = utcnow()
    if i.assigned_to:
        notify([i.assigned_to], "incident_comment", f"New comment on {i.reference}", body[:200], f"/incidents/{i.id}", g.user.id)
    db.session.commit()
    return jsonify(i.to_dict(full=True)), 201


@bp.delete("/incidents/<int:iid>")
@require("infra.manage")
def delete_incident(iid):
    i = get_incident(iid)
    files = [d.stored_name for d in Document.query.filter_by(incident_id=i.id)]
    audit.record("DELETE", "incident", i.id, f"{i.reference} {i.title}")
    Document.query.filter_by(incident_id=i.id).delete()
    db.session.delete(i)
    db.session.commit()
    for f in files:
        try:
            os.remove(os.path.join(current_app.config["UPLOAD_DIR"], f))
        except FileNotFoundError:
            pass
    return "", 204


@bp.post("/incidents/<int:iid>/documents")
@require("ops.create")
def attach(iid):
    i = get_incident(iid)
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
    os.makedirs(current_app.config["UPLOAD_DIR"], exist_ok=True)
    with open(os.path.join(current_app.config["UPLOAD_DIR"], stored), "wb") as out:
        out.write(content)
    d = Document(incident_id=i.id, original_name=name, stored_name=stored, content_type=f.mimetype, size_bytes=len(content),
                 sha256=hashlib.sha256(content).hexdigest(), uploaded_by_id=g.user.id)
    db.session.add(d)
    audit.record("UPLOAD", "incident", i.id, i.reference, {"document": name})
    db.session.commit()
    return jsonify(d.to_dict()), 201


@bp.get("/incidents/<int:iid>/documents/<int:doc_id>")
@require("infra.view")
def download(iid, doc_id):
    d = Document.query.filter_by(id=doc_id, incident_id=iid).first()
    if not d:
        raise ApiError(404, "Document not found.", "not_found")
    path = os.path.join(current_app.config["UPLOAD_DIR"], d.stored_name)
    if not os.path.exists(path):
        raise ApiError(410, "The stored file is missing.", "gone")
    return send_file(path, as_attachment=True, download_name=d.original_name)


# ---------------------------------------------------------------- maintenance

MAINT_SCHEMA = {
    "title": F("str", required=True, max_len=200),
    "kind": F("enum", required=True, choices=MAINT_KINDS),
    "status": F("enum", choices=MAINT_STATUSES),
    "site_id": F("fk"),
    "equipment_id": F("fk"),
    "incident_id": F("fk"),
    "technician_id": F("fk"),
    "technician_name": F("str", max_len=128),
    "scheduled_start": F("str", max_len=30),
    "scheduled_end": F("str", max_len=30),
    "description": F("text", max_len=20000),
    "outcome": F("text", max_len=20000),
}


def _dt(v, key):
    from datetime import datetime

    if v.get(key):
        try:
            v[key] = datetime.fromisoformat(v[key].replace("Z", "")[:19])
        except ValueError:
            raise ValidationError({key: "Use a date and time (YYYY-MM-DDTHH:MM)."})


def _clean_maint(v):
    _refs(v)
    _dt(v, "scheduled_start")
    _dt(v, "scheduled_end")
    if v.get("scheduled_start") and v.get("scheduled_end") and v["scheduled_end"] < v["scheduled_start"]:
        raise ValidationError({"scheduled_end": "End must be after start."})
    if v.get("incident_id") and not db.session.get(Incident, v["incident_id"]):
        raise ValidationError({"incident_id": "Unknown incident."})


@bp.get("/maintenance")
@require("infra.view")
def list_maintenance():
    q = MaintenanceRecord.query
    for key in ("site_id", "equipment_id", "technician_id", "incident_id"):
        if v := request.args.get(key, type=int):
            q = q.filter(getattr(MaintenanceRecord, key) == v)
    if st := request.args.get("status"):
        q = q.filter(MaintenanceRecord.status.in_(st.split(",")))
    if s := request.args.get("q", "").strip():
        q = q.filter(MaintenanceRecord.title.ilike(f"%{s}%"))
    return jsonify(paginated(q.order_by(MaintenanceRecord.scheduled_start.desc(), MaintenanceRecord.id.desc()),
                             lambda m: m.to_dict()))


@bp.post("/maintenance")
@require("ops.manage")
def create_maintenance():
    v = validate(json_body(), MAINT_SCHEMA)
    _clean_maint(v)
    m = MaintenanceRecord(created_by_id=g.user.id, **{k: val for k, val in v.items() if val is not None})
    db.session.add(m)
    db.session.flush()
    if m.technician:
        notify([m.technician], "maintenance_assigned", f"Maintenance scheduled: {m.title}", None, "/incidents?tab=maintenance", g.user.id)
    audit.record("CREATE", "maintenance", m.id, m.title, {"kind": m.kind, "equipment_id": m.equipment_id})
    db.session.commit()
    return jsonify(m.to_dict()), 201


@bp.put("/maintenance/<int:mid>")
@require("ops.manage")
def update_maintenance(mid):
    m = db.session.get(MaintenanceRecord, mid)
    if not m:
        raise ApiError(404, "Maintenance record not found.", "not_found")
    v = validate(json_body(), MAINT_SCHEMA, partial=True)
    _clean_maint(v)
    before = audit.snapshot(m, list(MAINT_SCHEMA))
    for k, val in v.items():
        if k in ("status", "kind", "title") and val is None:
            continue
        setattr(m, k, val)
    if m.status == "COMPLETED" and not m.completed_at:
        m.completed_at = utcnow()
    audit.record("UPDATE", "maintenance", m.id, m.title, audit.diff(before, audit.snapshot(m, list(MAINT_SCHEMA))))
    db.session.commit()
    return jsonify(m.to_dict())


@bp.delete("/maintenance/<int:mid>")
@require("infra.manage")
def delete_maintenance(mid):
    m = db.session.get(MaintenanceRecord, mid)
    if not m:
        raise ApiError(404, "Maintenance record not found.", "not_found")
    audit.record("DELETE", "maintenance", m.id, m.title)
    db.session.delete(m)
    db.session.commit()
    return "", 204


@bp.get("/users/directory")
@require("infra.view")
def directory():
    """Minimal user list for assignment pickers (no sensitive fields)."""
    return jsonify([{"id": u.id, "full_name": u.full_name, "role": u.role_code}
                    for u in User.query.filter_by(is_active=True).order_by(User.full_name)])
