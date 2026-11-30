from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from .. import audit
from ..auth import create_session, login_required
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import User, utcnow
from ..permissions import permissions_for
from ..validation import json_body

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

_DUMMY_HASH = generate_password_hash("timing-equaliser")


def check_password_policy(pw: str):
    min_len = current_app.config["MIN_PASSWORD_LENGTH"]
    if not isinstance(pw, str) or len(pw) < min_len:
        raise ValidationError({"new_password": f"Password must be at least {min_len} characters."})
    if pw.isalpha() or pw.isdigit():
        raise ValidationError({"new_password": "Password must mix letters with digits or symbols."})


def me_payload(user: User):
    return {"user": user.to_dict(), "permissions": permissions_for(user.role_code)}


@bp.post("/login")
def login():
    data = json_body()
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or not password:
        raise ValidationError({"username": "Username and password are required."})

    user = User.query.filter_by(username=username).first()
    now = utcnow()
    generic = ApiError(401, "Invalid username or password.", "invalid_credentials")
    if not user:
        check_password_hash(_DUMMY_HASH, password)
        raise generic
    if user.locked_until and user.locked_until > now:
        raise ApiError(423, "Account temporarily locked after repeated failed logins. Try again later.", "locked")
    if not check_password_hash(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= current_app.config["MAX_FAILED_LOGINS"]:
            user.locked_until = now + timedelta(minutes=current_app.config["LOCKOUT_MINUTES"])
            user.failed_login_count = 0
            audit.record("LOCKOUT", "user", user.id, user.username, user=user)
        db.session.commit()
        raise generic
    if not user.is_active:
        raise ApiError(403, "This account is disabled.", "disabled")
    if user.emergency_expired:
        raise ApiError(403, "This emergency access has expired. Create a new one from the server.", "disabled")

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    token, sess = create_session(user)
    audit.record("LOGIN", "user", user.id, user.username, user=user)
    db.session.commit()
    return jsonify({"token": token, "expires_at": sess.expires_at.isoformat() + "Z", **me_payload(user)})


@bp.post("/logout")
@login_required(allow_password_change=True)
def logout():
    g.session.revoked_at = utcnow()
    db.session.commit()
    return jsonify({"ok": True})


@bp.get("/me")
@login_required(allow_password_change=True)
def me():
    return jsonify(me_payload(g.user))


@bp.post("/change-password")
@login_required(allow_password_change=True)
def change_password():
    data = json_body()
    user = g.user
    if not check_password_hash(user.password_hash, str(data.get("current_password", ""))):
        raise ValidationError({"current_password": "Current password is incorrect."})
    new = data.get("new_password", "")
    check_password_policy(new)
    if check_password_hash(user.password_hash, new):
        raise ValidationError({"new_password": "New password must differ from the current one."})
    user.password_hash = generate_password_hash(new)
    user.must_change_password = False
    # revoke all other sessions
    for s in user_sessions_except(user, g.session.id):
        s.revoked_at = utcnow()
    audit.record("PASSWORD_CHANGE", "user", user.id, user.username)
    db.session.commit()
    return jsonify(me_payload(user))


def user_sessions_except(user, keep_id):
    from ..models import UserSession

    return UserSession.query.filter(
        UserSession.user_id == user.id, UserSession.id != keep_id, UserSession.revoked_at.is_(None)
    ).all()


# ---------------------------------------------------------------- personal API / MCP tokens

@bp.get("/tokens")
@login_required
def list_tokens():
    from ..models import ApiToken
    from ..permissions import has_permission

    q = ApiToken.query.filter(ApiToken.revoked_at.is_(None))
    if not (request.args.get("all") == "1" and has_permission(g.user.role_code, "users.manage")):
        q = q.filter(ApiToken.user_id == g.user.id)
    return jsonify([t.to_dict() for t in q.order_by(ApiToken.created_at.desc())])


@bp.post("/tokens")
@login_required
def create_token():
    import secrets as _secrets

    from ..auth import TOKEN_PREFIX, hash_token
    from ..models import ApiToken

    data = json_body()
    name = str(data.get("name") or "").strip()[:100]
    if not name:
        raise ValidationError({"name": "Give the token a name (e.g. 'Claude Desktop on my laptop')."})
    days = data.get("expires_in_days")
    try:
        days = int(days) if days not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        raise ValidationError({"expires_in_days": "Must be a number of days."})
    if days is not None and not 1 <= days <= 365:
        raise ValidationError({"expires_in_days": "Between 1 and 365 days, or empty for no expiry."})
    if ApiToken.query.filter_by(user_id=g.user.id, revoked_at=None).count() >= 20:
        raise ValidationError({"name": "You already have 20 active tokens; revoke one first."})
    raw = TOKEN_PREFIX + _secrets.token_urlsafe(32)
    t = ApiToken(user_id=g.user.id, name=name, token_hash=hash_token(raw), prefix=raw[:10],
                 read_only=data.get("read_only", True) is not False,
                 expires_at=utcnow() + timedelta(days=days) if days else None)
    db.session.add(t)
    db.session.flush()
    audit.record("TOKEN_CREATE", "user", g.user.id, g.user.username, {"token": name, "read_only": t.read_only})
    db.session.commit()
    return jsonify(t.to_dict() | {"token": raw}), 201


@bp.delete("/tokens/<int:tid>")
@login_required
def revoke_token(tid):
    from ..models import ApiToken
    from ..permissions import has_permission

    t = db.session.get(ApiToken, tid)
    if not t or (t.user_id != g.user.id and not has_permission(g.user.role_code, "users.manage")):
        raise ApiError(404, "Token not found.", "not_found")
    t.revoked_at = utcnow()
    audit.record("TOKEN_REVOKE", "user", t.user_id, t.user.username, {"token": t.name})
    db.session.commit()
    return "", 204


# ---------------------------------------------------------------- UI preferences (dashboard layout, ...)

@bp.get("/preferences")
@login_required
def get_preferences():
    return jsonify(g.user.preferences or {})


@bp.put("/preferences")
@login_required
def put_preferences():
    import json as _json

    data = json_body()
    if len(_json.dumps(data)) > 20000:
        raise ValidationError({"preferences": "Preferences are too large."})
    prefs = dict(g.user.preferences or {})
    for key in ("dashboard",):
        if key in data:
            prefs[key] = data[key]
    g.user.preferences = prefs
    db.session.commit()
    return jsonify(prefs)
