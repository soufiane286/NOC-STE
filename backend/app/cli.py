import os

import click
from werkzeug.security import generate_password_hash

from .extensions import db
from .models import EquipmentType, Role, User, UserSession, utcnow

ROLES = [
    ("ADMIN", "Administrator", "Infrastructure owner: sole authority over infrastructure, settings and users."),
    ("MANAGER", "Manager", "Operational supervisor: client access operations and approval of User submissions."),
    ("USER", "User", "Operational contributor: client access requests and reservations."),
]

# Configuration (not operational data): the initial, editable equipment categories.
DEFAULT_TYPES = [
    ("PE", "PE", "TELECOM", "Provider Edge router", "#3b82f6"),
    ("AGG", "AGG", "TELECOM", "Aggregation equipment", "#8b5cf6"),
    ("ITN", "ITN", "TELECOM", "ITN access/transport node", "#06b6d4"),
    ("RAX", "RAX", "TELECOM", "RAX equipment", "#14b8a6"),
    ("ROUTER", "Router", "TELECOM", "Generic router", "#6366f1"),
    ("SWITCH", "Switch", "TELECOM", "Ethernet switch", "#22c55e"),
    ("FIREWALL", "Firewall", "IT", "Firewall / security appliance", "#ef4444"),
    ("SERVER", "Server", "IT", "Physical or virtual server", "#f59e0b"),
    ("MSAN", "MSAN", "TELECOM", "Multi-Service Access Node", "#ec4899"),
    ("OPTICAL", "Optical transmission", "TELECOM", "SDH/DWDM/OTN transmission equipment", "#a855f7"),
    ("OTHER_TELECOM", "Other telecom", "TELECOM", "Other telecom equipment", "#64748b"),
    ("OTHER_IT", "Other IT", "IT", "Other IT equipment", "#94a3b8"),
]


def seed_reference_data():
    for code, name, desc in ROLES:
        if not Role.query.filter_by(code=code).first():
            db.session.add(Role(code=code, name=name, description=desc))
    for i, (code, name, domain, desc, color) in enumerate(DEFAULT_TYPES):
        if not EquipmentType.query.filter_by(code=code).first():
            db.session.add(EquipmentType(code=code, name=name, domain=domain, description=desc, color=color,
                                         sort_order=(i + 1) * 10, is_system=True))
    db.session.commit()


def ensure_primary_admin(username, password, full_name="Administrator", email=None):
    existing = User.query.filter_by(is_primary_admin=True).first()
    if existing:
        return existing, False
    admin_role = Role.query.filter_by(code="ADMIN").one()
    u = User(username=username, full_name=full_name, email=email, role=admin_role, is_primary_admin=True,
             password_hash=generate_password_hash(password), must_change_password=True)
    db.session.add(u)
    db.session.commit()
    return u, True


def register_cli(app):
    @app.cli.command("bootstrap")
    def bootstrap():
        """Seed roles/categories and create the primary Administrator (idempotent)."""
        seed_reference_data()
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        if not User.query.filter_by(is_primary_admin=True).first():
            if not password:
                raise click.ClickException("Set ADMIN_PASSWORD to create the primary Administrator.")
            ensure_primary_admin(username, password, os.environ.get("ADMIN_FULL_NAME", "Administrator"),
                                 os.environ.get("ADMIN_EMAIL") or None)
            click.echo(f"Primary Administrator '{username}' created (password change required at first login).")
        else:
            click.echo("Primary Administrator already exists.")

    @app.cli.command("reset-admin-password")
    @click.argument("password")
    def reset_admin_password(password):
        """Emergency reset of the primary Administrator password (server console only)."""
        u = User.query.filter_by(is_primary_admin=True).first()
        if not u:
            raise click.ClickException("No primary Administrator; run 'flask bootstrap' first.")
        u.password_hash = generate_password_hash(password)
        u.must_change_password = True
        u.locked_until = None
        u.failed_login_count = 0
        u.is_active = True
        db.session.commit()
        click.echo(f"Password reset for '{u.username}'.")

    @app.cli.command("emergency-admin")
    @click.option("--hours", default=24, show_default=True, help="Lifetime of the emergency access.")
    @click.option("--disable", is_flag=True, help="Disable the emergency account now.")
    def emergency_admin(hours, disable):
        """Break-glass Administrator, usable only from the host. Logged and notified to Administrators."""
        import secrets
        from datetime import timedelta

        from . import audit
        from .models import Notification

        u = User.query.filter_by(is_emergency=True).first()
        if disable:
            if u:
                u.is_active = False
                u.emergency_expires_at = utcnow()
                UserSession.query.filter_by(user_id=u.id, revoked_at=None).update({"revoked_at": utcnow()})
                audit.record("EMERGENCY_DISABLE", "user", u.id, u.username)
                db.session.commit()
            click.echo("Emergency access disabled.")
            return
        hours = max(1, min(int(hours), 72))
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
        password = "".join(secrets.choice(alphabet) for _ in range(18))
        if not u:
            u = User(username="emergency-admin", full_name="Emergency Administrator", is_emergency=True,
                     role=Role.query.filter_by(code="ADMIN").one(), password_hash="")
            db.session.add(u)
        u.password_hash = generate_password_hash(password)
        u.is_active, u.must_change_password = True, False
        u.failed_login_count, u.locked_until = 0, None
        u.emergency_expires_at = utcnow() + timedelta(hours=hours)
        db.session.flush()
        audit.record("EMERGENCY_ACCESS", "user", u.id, u.username, {"valid_hours": hours, "by": "host root"})
        for admin in User.query.filter_by(is_primary_admin=True).all():
            db.session.add(Notification(user_id=admin.id, kind="security", title="Emergency Administrator access was created",
                                        body=f"Created from the server; valid for {hours} h. Disable it under User Management if unexpected.",
                                        link="/users"))
        db.session.commit()
        click.echo("")
        click.echo("  Emergency Administrator access (break-glass)")
        click.echo(f"  Username : {u.username}")
        click.echo(f"  Password : {password}")
        click.echo(f"  Expires  : {u.emergency_expires_at:%Y-%m-%d %H:%M} UTC ({hours} h)")
        click.echo("  This action is recorded in the audit log and the primary Administrator is notified.")
        click.echo("")

    @app.cli.command("backup-file")
    @click.argument("path")
    def backup_file(path):
        """Write a full .noc-ste backup (data, settings, documents) to PATH."""
        from .backup import create_backup

        content, manifest = create_backup()
        with open(path, "wb") as f:
            f.write(content)
        click.echo(f"Backup written: {path} ({len(content) // 1024} KB, {sum(manifest['tables'].values())} rows, "
                   f"{manifest['documents']} documents)")

    @app.cli.command("restore-file")
    @click.argument("path")
    @click.option("--yes", is_flag=True, help="Do not ask for confirmation.")
    def restore_file(path, yes):
        """Replace ALL data with the content of a .noc-ste backup."""
        from .backup import BackupError, read_manifest, restore_backup

        with open(path, "rb") as f:
            m = read_manifest(f)
        click.echo(f"Backup from {m.get('created_at')} — {sum(m.get('tables', {}).values())} rows.")
        if not yes and not click.confirm("This replaces ALL current data. Continue?"):
            raise click.Abort()
        try:
            with open(path, "rb") as f:
                restore_backup(f)
        except BackupError as e:
            raise click.ClickException(str(e))
        click.echo("Restore complete. All users must sign in again.")

    @app.cli.command("expire-reservations")
    def expire_reservations():
        """Release resources of reservations whose hold period elapsed (also runs automatically on use)."""
        from .api.reservations import expire_overdue

        click.echo(f"Expired {expire_overdue()} reservation(s).")

    @app.cli.command("purge-sessions")
    def purge_sessions():
        """Delete expired or revoked sessions."""
        n = UserSession.query.filter(
            (UserSession.expires_at < utcnow()) | UserSession.revoked_at.isnot(None)
        ).delete(synchronize_session=False)
        db.session.commit()
        click.echo(f"Removed {n} sessions.")
