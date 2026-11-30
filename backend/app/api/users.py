import secrets

from flask import Blueprint, g, jsonify, request
from sqlalchemy import or_
from werkzeug.security import generate_password_hash

from .. import audit
from ..auth import require
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import Role, User, UserSession, utcnow
from ..permissions import MANAGER, USER
from ..validation import F, json_body, paginated, validate
from .auth import check_password_policy

bp = Blueprint("users", __name__, url_prefix="/api/users")

ASSIGNABLE_ROLES = (MANAGER, USER)  # the Administrator role is never assignable through the API

SCHEMA = {
    "username": F("str", required=True, max_len=64,
                  check=lambda v: None if v.replace(".", "").replace("_", "").replace("-", "").isalnum()
                  else "Use letters, digits, '.', '_' or '-' only."),
    "full_name": F("str", required=True, max_len=128),
    "email": F("str", max_len=255, check=lambda v: None if "@" in v else "Must be a valid e-mail address."),
    "role": F("enum", required=True, choices=ASSIGNABLE_ROLES),
    "is_active": F("bool"),
}


def _role(code):
    return Role.query.filter_by(code=code).one()


def _get(user_id) -> User:
    u = db.session.get(User, user_id)
    if not u:
        raise ApiError(404, "User not found.", "not_found")
    return u


def _protect_primary(u: User):
    if u.is_primary_admin:
        raise ApiError(403, "The primary Administrator account cannot be modified here.", "protected_account")


@bp.get("")
@require("users.manage")
def list_users():
    q = User.query
    if s := request.args.get("q", "").strip():
        like = f"%{s}%"
        q = q.filter(or_(User.username.ilike(like), User.full_name.ilike(like), User.email.ilike(like)))
    if role := request.args.get("role"):
        q = q.join(Role).filter(Role.code == role.upper())
    return jsonify(paginated(q.order_by(User.is_primary_admin.desc(), User.username), lambda u: u.to_dict()))


@bp.post("")
@require("users.manage")
def create_user():
    data = json_body()
    v = validate(data, SCHEMA)
    password = data.get("password") or ""
    check_password_policy(password)
    u = User(
        username=v["username"],
        full_name=v["full_name"],
        email=v.get("email"),
        role=_role(v["role"]),
        is_active=v.get("is_active", True) is not False,
        password_hash=generate_password_hash(password),
        must_change_password=True,
    )
    db.session.add(u)
    db.session.flush()
    audit.record("CREATE", "user", u.id, u.username, {"role": v["role"]})
    db.session.commit()
    return jsonify(u.to_dict()), 201


@bp.patch("/<int:user_id>")
@require("users.manage")
def update_user(user_id):
    u = _get(user_id)
    v = validate(json_body(), {k: s for k, s in SCHEMA.items() if k != "username"}, partial=True)
    if u.is_emergency and (set(v) - {"is_active"} or v.get("is_active") is True):
        raise ApiError(403, "The emergency account can only be disabled here; it is created from the server.", "protected_account")
    if u.is_primary_admin and ("role" in v or v.get("is_active") is False):
        raise ApiError(403, "The primary Administrator cannot be demoted or disabled.", "protected_account")
    if u.id == g.user.id and v.get("is_active") is False:
        raise ApiError(400, "You cannot disable your own account.", "bad_request")
    before = {"full_name": u.full_name, "email": u.email, "role": u.role_code, "is_active": u.is_active}
    if "full_name" in v:
        if not v["full_name"]:
            raise ValidationError({"full_name": "This field is required."})
        u.full_name = v["full_name"]
    if "email" in v:
        u.email = v["email"]
    if "role" in v:
        u.role = _role(v["role"])
    if "is_active" in v and v["is_active"] is not None:
        u.is_active = v["is_active"]
        if not u.is_active:
            _revoke_sessions(u)
    after = {"full_name": u.full_name, "email": u.email, "role": u.role_code, "is_active": u.is_active}
    if changes := audit.diff(before, after):
        audit.record("UPDATE", "user", u.id, u.username, changes)
    db.session.commit()
    return jsonify(u.to_dict())


@bp.post("/<int:user_id>/reset-password")
@require("users.manage")
def reset_password(user_id):
    """Administrator-driven reset: sets a one-time temporary password the user must change at next login."""
    u = _get(user_id)
    # The emergency account exists precisely to recover the primary Administrator.
    if u.is_primary_admin and u.id != g.user.id and not g.user.is_emergency:
        _protect_primary(u)
    if u.is_emergency:
        raise ApiError(403, "Emergency access is managed from the server only.", "protected_account")
    data = request.get_json(silent=True) or {}
    temp = data.get("password") or (secrets.token_urlsafe(9) + "7!")
    check_password_policy(temp)
    u.password_hash = generate_password_hash(temp)
    u.must_change_password = True
    u.failed_login_count = 0
    u.locked_until = None
    _revoke_sessions(u)
    audit.record("PASSWORD_RESET", "user", u.id, u.username)
    db.session.commit()
    # The temporary password is returned once, only to the Administrator who requested it.
    return jsonify({"user": u.to_dict(), "temporary_password": temp})


@bp.post("/<int:user_id>/unlock")
@require("users.manage")
def unlock(user_id):
    u = _get(user_id)
    u.locked_until = None
    u.failed_login_count = 0
    audit.record("UNLOCK", "user", u.id, u.username)
    db.session.commit()
    return jsonify(u.to_dict())


def _revoke_sessions(u: User):
    now = utcnow()
    for s in UserSession.query.filter_by(user_id=u.id, revoked_at=None):
        s.revoked_at = now
