from flask import Blueprint, g, jsonify

from ..auth import login_required
from ..extensions import db
from ..models import Notification, utcnow

bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@bp.get("")
@login_required
def mine():
    q = Notification.query.filter_by(user_id=g.user.id)
    items = q.order_by(Notification.read_at.isnot(None), Notification.created_at.desc()).limit(50).all()
    return jsonify({"items": [n.to_dict() for n in items], "unread": q.filter(Notification.read_at.is_(None)).count()})


@bp.post("/<int:nid>/read")
@login_required
def read_one(nid):
    n = Notification.query.filter_by(id=nid, user_id=g.user.id).first()
    if n and not n.read_at:
        n.read_at = utcnow()
        db.session.commit()
    return jsonify({"ok": True})


@bp.post("/read-all")
@login_required
def read_all():
    Notification.query.filter_by(user_id=g.user.id, read_at=None).update({"read_at": utcnow()})
    db.session.commit()
    return jsonify({"ok": True})
