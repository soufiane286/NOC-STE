"""System administration: single-file backup and restore."""
import io

from flask import Blueprint, Response, g, jsonify, request

from .. import audit
from ..auth import require
from ..backup import APP_NAME, BackupError, create_backup, read_manifest, restore_backup, schema_revision
from ..errors import ApiError, ValidationError
from ..extensions import db
from ..models import utcnow

bp = Blueprint("system", __name__, url_prefix="/api/system")


@bp.get("/info")
@require("settings.manage")
def info():
    return jsonify({"app": APP_NAME, "schema_revision": schema_revision()})


@bp.get("/backup")
@require("settings.manage")
def backup():
    content, manifest = create_backup()
    audit.record("BACKUP_EXPORT", "system", None, "Full backup downloaded",
                 {"rows": sum(manifest["tables"].values()), "documents": manifest["documents"]})
    db.session.commit()
    name = f"noc-ste-backup-{utcnow():%Y%m%d-%H%M}.noc-ste"
    return Response(content, mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@bp.post("/backup/inspect")
@require("settings.manage")
def inspect():
    f = request.files.get("file")
    if not f:
        raise ValidationError({"file": "Choose a backup file."})
    try:
        m = read_manifest(io.BytesIO(f.read()))
    except BackupError as e:
        raise ValidationError({"file": str(e)})
    m["compatible"] = m.get("app") == APP_NAME and m.get("schema_revision") == schema_revision()
    return jsonify(m)


@bp.post("/restore")
@require("settings.manage")
def restore():
    if request.form.get("confirm") != "RESTORE":
        raise ValidationError({"confirm": "Type RESTORE to confirm."})
    f = request.files.get("file")
    if not f:
        raise ValidationError({"file": "Choose a backup file."})
    who = g.user.username
    try:
        result = restore_backup(io.BytesIO(f.read()))
    except BackupError as e:
        raise ApiError(422, str(e), "invalid_backup")
    audit.record("BACKUP_RESTORE", "system", None, "Full restore from backup",
                 {"by": who, "backup_created_at": result["backup_created_at"]}, user=None)
    db.session.commit()
    return jsonify(result | {"signed_out": True})
