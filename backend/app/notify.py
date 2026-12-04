from .extensions import db
from .models import Notification, Role, User


def notify(users, kind, title, body=None, link=None, exclude_id=None):
    seen = set()
    for u in users:
        if u is None or u.id in seen or u.id == exclude_id or not u.is_active:
            continue
        seen.add(u.id)
        db.session.add(Notification(user_id=u.id, kind=kind, title=title[:255], body=body, link=link))


def users_with_roles(*codes):
    return User.query.join(Role).filter(Role.code.in_(codes), User.is_active.is_(True)).all()
