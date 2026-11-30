from flask import jsonify
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import HTTPException

from .extensions import db


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = "error", fields: dict | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.fields = fields or {}


class ValidationError(ApiError):
    def __init__(self, fields: dict, message: str = "Validation failed"):
        super().__init__(422, message, "validation_error", fields)


def register_error_handlers(app):
    def payload(status, code, message, fields=None):
        body = {"error": {"code": code, "message": message}}
        if fields:
            body["error"]["fields"] = fields
        return jsonify(body), status

    @app.errorhandler(ApiError)
    def _api(e: ApiError):
        db.session.rollback()
        return payload(e.status, e.code, e.message, e.fields)

    @app.errorhandler(StaleDataError)
    def _stale(e):
        db.session.rollback()
        return payload(409, "stale_record", "This record was modified by someone else. Reload and try again.")

    @app.errorhandler(IntegrityError)
    def _integrity(e: IntegrityError):
        db.session.rollback()
        msg = str(e.orig) if e.orig else str(e)
        if "Duplicate entry" in msg or "UNIQUE" in msg:
            return payload(409, "duplicate", "A record with the same unique value already exists.")
        if "foreign key" in msg.lower():
            return payload(409, "in_use", "This record is referenced by other records.")
        return payload(409, "integrity_error", "The operation violates a data integrity rule.")

    @app.errorhandler(OperationalError)
    def _operational(e: OperationalError):
        db.session.rollback()
        code = getattr(e.orig, "args", [None])[0]
        if code in (1205, 1213):  # lock wait timeout / deadlock: a concurrent change won
            return payload(409, "conflict", "Another user changed these resources at the same moment. Reload and try again.")
        app.logger.exception("Database error")
        return payload(503, "database_error", "The database is temporarily unavailable.")

    @app.errorhandler(HTTPException)
    def _http(e: HTTPException):
        return payload(e.code or 500, e.name.lower().replace(" ", "_"), e.description or e.name)

    @app.errorhandler(Exception)
    def _unhandled(e):
        db.session.rollback()
        app.logger.exception("Unhandled error")
        return payload(500, "server_error", "Unexpected server error.")
