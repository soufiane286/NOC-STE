import hashlib
import secrets
from datetime import timedelta
from functools import wraps

from flask import current_app, g, request

from .errors import ApiError
from .extensions import db
from .models import User, UserSession, utcnow
from .permissions import has_permission


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip() -> str | None:
    fwd = request.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() if fwd else request.remote_addr) or None


def create_session(user: User) -> tuple[str, UserSession]:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    cfg = current_app.config
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(minutes=min(cfg["SESSION_IDLE_MINUTES"], cfg["SESSION_MAX_MINUTES"])),
        ip_address=client_ip(),
        user_agent=(request.headers.get("User-Agent") or "")[:255],
    )
    db.session.add(sess)
    return token, sess


TOKEN_PREFIX = "nst_"
# API tokens never reach account, user, system and import administration.
TOKEN_BLOCKED_PREFIXES = ("/api/auth/change-password", "/api/auth/tokens", "/api/auth/logout", "/api/users",
                          "/api/system", "/api/imports")


class TokenSession:
    """Request context for an API-token call (looks like a session to the rest of the code)."""

    def __init__(self, token):
        self.id = None
        self.user = token.user
        self.api_token = token


def load_api_token(raw: str):
    from .models import ApiToken

    t = ApiToken.query.filter_by(token_hash=hash_token(raw)).first()
    now = utcnow()
    if not t or t.revoked_at or (t.expires_at and t.expires_at <= now):
        return None
    if not t.user.is_active or t.user.emergency_expired or t.user.must_change_password:
        return None
    if not t.last_used_at or (now - t.last_used_at).total_seconds() > 60:
        t.last_used_at = now
        db.session.commit()
    return t


def _load_session():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    raw = header[7:].strip()
    if raw.startswith(TOKEN_PREFIX):
        t = load_api_token(raw)
        return TokenSession(t) if t else None
    sess = UserSession.query.filter_by(token_hash=hash_token(header[7:].strip())).first()
    if not sess or sess.revoked_at:
        return None
    now = utcnow()
    if sess.expires_at <= now or not sess.user.is_active or sess.user.emergency_expired:
        return None
    # sliding idle expiry, capped by absolute lifetime
    cfg = current_app.config
    hard_limit = sess.created_at + timedelta(minutes=cfg["SESSION_MAX_MINUTES"])
    sess.last_seen_at = now
    sess.expires_at = min(now + timedelta(minutes=cfg["SESSION_IDLE_MINUTES"]), hard_limit)
    db.session.commit()
    return sess


def login_required(fn=None, *, allow_password_change=False):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            sess = _load_session()
            if not sess:
                raise ApiError(401, "Authentication required or session expired.", "unauthenticated")
            g.session = sess
            g.user = sess.user
            token = getattr(sess, "api_token", None)
            if token is not None:
                if request.path.startswith(TOKEN_BLOCKED_PREFIXES):
                    raise ApiError(403, "API tokens cannot be used for account or system administration.", "forbidden")
                if token.read_only and request.method not in ("GET", "HEAD", "OPTIONS"):
                    raise ApiError(403, "This API token is read-only.", "read_only_token")
            if sess.user.must_change_password and not allow_password_change:
                raise ApiError(403, "You must change your password before continuing.", "password_change_required")
            return f(*args, **kwargs)

        return wrapper

    return deco(fn) if fn else deco


def require(perm: str):
    """Login + permission check. Backend-enforced; the UI only mirrors it."""

    def deco(f):
        @login_required
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not has_permission(g.user.role_code, perm):
                raise ApiError(403, "You do not have permission to perform this action.", "forbidden")
            return f(*args, **kwargs)

        return wrapper

    return deco
