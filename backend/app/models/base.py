from datetime import datetime, timezone

from ..extensions import db


def utcnow():
    # Stored as naive UTC in MySQL DATETIME columns
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


# Operational status values shared by sites and equipment (and later interfaces/links)
OPERATIONAL_STATUSES = ("OPERATIONAL", "DEGRADED", "DOWN", "MAINTENANCE", "UNKNOWN")
# MANUAL = entered by a person; AUTOMATIC reserved for the future monitoring phase
STATUS_SOURCES = ("MANUAL", "AUTOMATIC")


class OperationalStatusMixin:
    status = db.Column(
        db.Enum(*OPERATIONAL_STATUSES, name="operational_status"), nullable=False, default="UNKNOWN", index=True
    )
    status_source = db.Column(db.Enum(*STATUS_SOURCES, name="status_source"), nullable=False, default="MANUAL")
    status_updated_at = db.Column(db.DateTime)
    status_note = db.Column(db.String(255))

    def status_dict(self):
        return {
            "status": self.status,
            "status_source": self.status_source,
            "status_updated_at": self.status_updated_at.isoformat() + "Z" if self.status_updated_at else None,
            "status_note": self.status_note,
        }
