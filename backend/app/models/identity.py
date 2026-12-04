from datetime import datetime

from ..extensions import db
from .base import TimestampMixin, utcnow


class Role(db.Model):
    """Exactly three roles exist: ADMIN, MANAGER, USER (seeded by migration)."""

    __tablename__ = "roles"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), nullable=False, unique=True)
    name = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(255))


class User(TimestampMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), nullable=False, unique=True)
    email = db.Column(db.String(255), unique=True)
    full_name = db.Column(db.String(128), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_primary_admin = db.Column(db.Boolean, nullable=False, default=False)
    # Break-glass account created only from the host (root) with a limited lifetime
    is_emergency = db.Column(db.Boolean, nullable=False, default=False)
    emergency_expires_at = db.Column(db.DateTime)
    must_change_password = db.Column(db.Boolean, nullable=False, default=False)
    failed_login_count = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime)
    last_login_at = db.Column(db.DateTime)
    preferences = db.Column(db.JSON)  # per-user UI settings (dashboard layout, ...)

    role = db.relationship("Role", lazy="joined")

    @property
    def emergency_expired(self) -> bool:
        return bool(self.is_emergency and (not self.emergency_expires_at or self.emergency_expires_at <= utcnow()))

    @property
    def role_code(self) -> str:
        return self.role.code

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role.code,
            "is_active": self.is_active,
            "is_primary_admin": self.is_primary_admin,
            "is_emergency": self.is_emergency,
            "emergency_expires_at": _iso(self.emergency_expires_at),
            "must_change_password": self.must_change_password,
            "locked": bool(self.locked_until and self.locked_until > datetime.utcnow()),
            "last_login_at": _iso(self.last_login_at),
            "created_at": _iso(self.created_at),
        }


class UserSession(db.Model):
    __tablename__ = "user_sessions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_seen_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    revoked_at = db.Column(db.DateTime)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(255))

    user = db.relationship("User", lazy="joined")


class ApiToken(db.Model):
    """Personal access token for API / MCP clients. Only a hash is stored; the token is shown once."""

    __tablename__ = "api_tokens"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    prefix = db.Column(db.String(16), nullable=False)
    read_only = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime)
    last_used_at = db.Column(db.DateTime)
    revoked_at = db.Column(db.DateTime)

    user = db.relationship("User", lazy="joined")

    def to_dict(self):
        return {"id": self.id, "name": self.name, "prefix": self.prefix, "read_only": self.read_only,
                "created_at": _iso(self.created_at), "expires_at": _iso(self.expires_at),
                "last_used_at": _iso(self.last_used_at), "revoked": self.revoked_at is not None,
                "user": {"id": self.user.id, "username": self.user.username}}


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    username = db.Column(db.String(64))  # denormalised so history survives user changes
    action = db.Column(db.String(40), nullable=False)  # CREATE, UPDATE, DELETE, LOGIN, STATUS_CHANGE...
    entity_type = db.Column(db.String(40), nullable=False)
    entity_id = db.Column(db.Integer)
    entity_label = db.Column(db.String(255))
    changes = db.Column(db.JSON)
    ip_address = db.Column(db.String(45))

    __table_args__ = (db.Index("ix_audit_entity", "entity_type", "entity_id"),)

    def to_dict(self):
        return {
            "id": self.id,
            "created_at": _iso(self.created_at),
            "user_id": self.user_id,
            "username": self.username,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "entity_label": self.entity_label,
            "changes": self.changes,
        }


class Notification(db.Model):
    """Table created now so later phases (approvals) can use it without schema redesign."""

    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    kind = db.Column(db.String(40), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    body = db.Column(db.Text)
    link = db.Column(db.String(255))
    read_at = db.Column(db.DateTime)

    def to_dict(self):
        return {
            "id": self.id,
            "created_at": _iso(self.created_at),
            "kind": self.kind,
            "title": self.title,
            "body": self.body,
            "link": self.link,
            "read": self.read_at is not None,
        }


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None
