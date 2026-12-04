"""Phase 5/6 — incidents, maintenance, legacy import staging."""
from ..extensions import db
from .base import TimestampMixin, utcnow
from .identity import _iso

PRIORITIES = ("P1", "P2", "P3", "P4")
INCIDENT_STATUSES = ("OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED")


class Incident(TimestampMixin, db.Model):
    __tablename__ = "incidents"
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(24), nullable=False, unique=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    priority = db.Column(db.Enum(*PRIORITIES, name="incident_priority"), nullable=False, default="P3", index=True)
    status = db.Column(db.Enum(*INCIDENT_STATUSES, name="incident_status"), nullable=False, default="OPEN", index=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="SET NULL"), index=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="SET NULL"), index=True)
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    opened_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    opened_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime)
    resolution = db.Column(db.Text)

    site = db.relationship("Site")
    equipment = db.relationship("Equipment")
    client = db.relationship("Client")
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
    opened_by = db.relationship("User", foreign_keys=[opened_by_id])

    def to_dict(self, full=False):
        d = {
            "id": self.id, "reference": self.reference, "title": self.title, "description": self.description,
            "priority": self.priority, "status": self.status,
            "site": {"id": self.site.id, "code": self.site.code} if self.site else None,
            "equipment": {"id": self.equipment.id, "name": self.equipment.name} if self.equipment else None,
            "client": {"id": self.client.id, "name": self.client.name} if self.client else None,
            "assigned_to": {"id": self.assigned_to.id, "full_name": self.assigned_to.full_name} if self.assigned_to else None,
            "opened_by": self.opened_by.username if self.opened_by else None,
            "opened_at": _iso(self.opened_at), "resolved_at": _iso(self.resolved_at), "resolution": self.resolution,
            "updated_at": _iso(self.updated_at),
        }
        if full:
            d["comments"] = [c.to_dict() for c in self.comments.order_by(IncidentComment.id)]
        return d


class IncidentComment(db.Model):
    __tablename__ = "incident_comments"
    id = db.Column(db.Integer, primary_key=True)
    incident_id = db.Column(db.Integer, db.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    username = db.Column(db.String(64))
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    incident = db.relationship("Incident", backref=db.backref("comments", lazy="dynamic", cascade="all, delete-orphan"))

    def to_dict(self):
        return {"id": self.id, "username": self.username, "body": self.body, "created_at": _iso(self.created_at)}


MAINT_KINDS = ("PREVENTIVE", "CORRECTIVE", "UPGRADE", "INSPECTION", "OTHER")
MAINT_STATUSES = ("SCHEDULED", "IN_PROGRESS", "COMPLETED", "CANCELLED")


class MaintenanceRecord(TimestampMixin, db.Model):
    __tablename__ = "maintenance_records"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.Enum(*MAINT_KINDS, name="maintenance_kind"), nullable=False, default="PREVENTIVE")
    status = db.Column(db.Enum(*MAINT_STATUSES, name="maintenance_status"), nullable=False, default="SCHEDULED", index=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"), index=True)
    equipment_id = db.Column(db.Integer, db.ForeignKey("equipment.id", ondelete="SET NULL"), index=True)
    incident_id = db.Column(db.Integer, db.ForeignKey("incidents.id", ondelete="SET NULL"), index=True)
    technician_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    technician_name = db.Column(db.String(128))  # external technician
    scheduled_start = db.Column(db.DateTime, index=True)
    scheduled_end = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    description = db.Column(db.Text)
    outcome = db.Column(db.Text)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))

    site = db.relationship("Site")
    equipment = db.relationship("Equipment")
    technician = db.relationship("User", foreign_keys=[technician_id])

    def to_dict(self):
        return {
            "id": self.id, "title": self.title, "kind": self.kind, "status": self.status,
            "site": {"id": self.site.id, "code": self.site.code} if self.site else None,
            "equipment": {"id": self.equipment.id, "name": self.equipment.name} if self.equipment else None,
            "incident_id": self.incident_id,
            "technician": {"id": self.technician.id, "full_name": self.technician.full_name} if self.technician else None,
            "technician_name": self.technician_name,
            "scheduled_start": _iso(self.scheduled_start), "scheduled_end": _iso(self.scheduled_end),
            "completed_at": _iso(self.completed_at), "description": self.description, "outcome": self.outcome,
        }


# ---------------------------------------------------------------- legacy import

IMPORT_STATUSES = ("STAGED", "VALIDATED", "COMMITTED", "CANCELLED")
RECORD_STATUSES = ("PENDING", "VALID", "WARNING", "ERROR", "DUPLICATE", "IMPORTED", "SKIPPED")


class ImportBatch(TimestampMixin, db.Model):
    __tablename__ = "import_batches"
    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(30), nullable=False)
    source_file = db.Column(db.String(255), nullable=False)
    source_sheet = db.Column(db.String(128))
    source_kind = db.Column(db.String(20), nullable=False)  # CSV, XLSX, GRIST_CSV
    columns = db.Column(db.JSON, nullable=False)
    status = db.Column(db.Enum(*IMPORT_STATUSES, name="import_status"), nullable=False, default="STAGED")
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    committed_at = db.Column(db.DateTime)
    summary = db.Column(db.JSON)
    created_by = db.relationship("User")

    def to_dict(self):
        return {"id": self.id, "entity_type": self.entity_type, "source_file": self.source_file,
                "source_sheet": self.source_sheet, "source_kind": self.source_kind, "columns": self.columns,
                "status": self.status, "created_by": self.created_by.username if self.created_by else None,
                "created_at": _iso(self.created_at), "committed_at": _iso(self.committed_at), "summary": self.summary}


class ImportFieldMapping(db.Model):
    __tablename__ = "import_field_mappings"
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("import_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    source_column = db.Column(db.String(255), nullable=False)
    target_field = db.Column(db.String(64), nullable=False)
    __table_args__ = (db.UniqueConstraint("batch_id", "target_field", name="uq_import_field_mappings_target"),)


class ImportStagingRecord(db.Model):
    __tablename__ = "import_staging_records"
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("import_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    row_number = db.Column(db.Integer, nullable=False)  # original row in the source sheet (1 = header)
    raw = db.Column(db.JSON, nullable=False)  # untouched original values
    overrides = db.Column(db.JSON)  # manual corrections by the Administrator
    mapped = db.Column(db.JSON)
    status = db.Column(db.Enum(*RECORD_STATUSES, name="import_record_status"), nullable=False, default="PENDING", index=True)
    target_type = db.Column(db.String(30))
    target_id = db.Column(db.Integer)

    def to_dict(self, errors=None):
        return {"id": self.id, "row_number": self.row_number, "raw": self.raw, "overrides": self.overrides or {},
                "mapped": self.mapped, "status": self.status, "target_type": self.target_type,
                "target_id": self.target_id, "errors": errors or []}


class ImportError_(db.Model):
    __tablename__ = "import_errors"
    id = db.Column(db.Integer, primary_key=True)
    record_id = db.Column(db.Integer, db.ForeignKey("import_staging_records.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("import_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    severity = db.Column(db.String(10), nullable=False)  # ERROR, WARNING
    field = db.Column(db.String(64))
    code = db.Column(db.String(40))
    message = db.Column(db.String(500), nullable=False)

    def to_dict(self):
        return {"severity": self.severity, "field": self.field, "code": self.code, "message": self.message}
