"""Single-file backup / restore (.noc-ste).

The file is a zip archive containing:
  manifest.json   application, format version, schema revision, creation time, row counts
  data.json       every table (except sessions and migration bookkeeping) as lists of rows
  documents/...   uploaded documents (equipment & incident attachments)

Restore replaces all data in one database transaction. It only accepts a file produced by the same
database schema revision, so a backup can never be loaded into an incompatible structure.
"""
import io
import json
import os
import shutil
import tempfile
import zipfile
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from flask import current_app

from .extensions import db
from .models import Document, utcnow

APP_NAME = "NOC-STE"
FORMAT_VERSION = 1
EXCLUDED_TABLES = {"user_sessions", "alembic_version"}


class BackupError(Exception):
    pass


def schema_revision() -> str | None:
    try:
        return db.session.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        db.session.rollback()
        return None


def _tables():
    return [t for t in db.metadata.sorted_tables if t.name not in EXCLUDED_TABLES]


def _encode(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def _decode(col: sa.Column, v):
    if v is None:
        return None
    t = col.type
    if isinstance(t, sa.DateTime):
        return datetime.fromisoformat(v)
    if isinstance(t, sa.Date):
        return date.fromisoformat(v)
    if isinstance(t, sa.Numeric) and not isinstance(t, (sa.Float, sa.Integer)):
        return Decimal(v)
    return v


def create_backup() -> tuple[bytes, dict]:
    data, counts = {}, {}
    for t in _tables():
        rows = db.session.execute(sa.select(t)).mappings().all()
        data[t.name] = [{k: _encode(v) for k, v in r.items()} for r in rows]
        counts[t.name] = len(rows)
    upload_dir = current_app.config["UPLOAD_DIR"]
    files, missing = [], 0
    for d in Document.query.all():
        path = os.path.join(upload_dir, d.stored_name)
        if os.path.exists(path):
            files.append((path, d.stored_name))
        else:
            missing += 1
    manifest = {
        "app": APP_NAME, "format": FORMAT_VERSION, "schema_revision": schema_revision(),
        "created_at": utcnow().isoformat() + "Z", "tables": counts, "documents": len(files),
        "missing_documents": missing,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("data.json", json.dumps(data, separators=(",", ":")))
        for path, name in files:
            z.write(path, f"documents/{name}")
    return buf.getvalue(), manifest


def read_manifest(fileobj) -> dict:
    try:
        with zipfile.ZipFile(fileobj) as z:
            return json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError):
        raise BackupError("This is not a NOC-STE backup file.")


def restore_backup(fileobj) -> dict:
    try:
        z = zipfile.ZipFile(fileobj)
        manifest = json.loads(z.read("manifest.json"))
        data = json.loads(z.read("data.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError):
        raise BackupError("This is not a NOC-STE backup file.")
    if manifest.get("app") != APP_NAME or manifest.get("format") != FORMAT_VERSION:
        raise BackupError("Unsupported backup file (different application or format).")
    current = schema_revision()
    if manifest.get("schema_revision") != current:
        raise BackupError(f"The backup was made with database revision {manifest.get('schema_revision')}; "
                          f"this installation is at {current}. Restore it on the same version of NOC-STE.")
    tables = {t.name: t for t in _tables()}
    unknown = set(data) - set(tables)
    if unknown:
        raise BackupError(f"Unknown tables in backup: {', '.join(sorted(unknown))}")
    if not data.get("users") or not any(u.get("is_primary_admin") for u in data["users"]):
        raise BackupError("The backup contains no primary Administrator; refusing to restore.")

    # Unpack documents first (into a temporary folder) so a bad archive can't leave a half-restored state.
    stage = tempfile.mkdtemp(prefix="noc-ste-restore-")
    try:
        for name in z.namelist():
            if name.startswith("documents/") and not name.endswith("/"):
                base = os.path.basename(name)
                if base and "/" not in base and ".." not in base:
                    with open(os.path.join(stage, base), "wb") as out:
                        out.write(z.read(name))

        conn = db.session.connection()
        is_mysql = conn.dialect.name in ("mysql", "mariadb")
        conn.execute(sa.text("SET FOREIGN_KEY_CHECKS=0" if is_mysql else "PRAGMA foreign_keys=OFF"))
        try:
            for t in reversed(list(tables.values())):
                conn.execute(t.delete())
            conn.execute(db.metadata.tables["user_sessions"].delete())  # everyone signs in again
            counts = {}
            for name, t in tables.items():
                rows = data.get(name) or []
                cols = {c.name: c for c in t.columns}
                clean = [{k: _decode(cols[k], v) for k, v in r.items() if k in cols} for r in rows]
                if clean:
                    conn.execute(t.insert(), clean)
                counts[name] = len(clean)
        finally:
            conn.execute(sa.text("SET FOREIGN_KEY_CHECKS=1" if is_mysql else "PRAGMA foreign_keys=ON"))
        db.session.commit()
    except Exception:
        db.session.rollback()
        shutil.rmtree(stage, ignore_errors=True)
        raise

    upload_dir = current_app.config["UPLOAD_DIR"]
    os.makedirs(upload_dir, exist_ok=True)
    for f in os.listdir(upload_dir):
        try:
            os.remove(os.path.join(upload_dir, f))
        except OSError:
            pass
    for f in os.listdir(stage):
        shutil.move(os.path.join(stage, f), os.path.join(upload_dir, f))
    shutil.rmtree(stage, ignore_errors=True)
    return {"tables": counts, "backup_created_at": manifest.get("created_at")}

