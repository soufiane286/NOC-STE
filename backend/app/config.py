import os


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "mysql+pymysql://nocste:nocste@localhost:3306/nocste?charset=utf8mb4"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Sessions: idle timeout (sliding) and absolute lifetime, in minutes
    SESSION_IDLE_MINUTES = _env_int("SESSION_IDLE_MINUTES", 30)
    SESSION_MAX_MINUTES = _env_int("SESSION_MAX_MINUTES", 12 * 60)

    # Login protection
    MAX_FAILED_LOGINS = _env_int("MAX_FAILED_LOGINS", 5)
    LOCKOUT_MINUTES = _env_int("LOCKOUT_MINUTES", 15)
    MCP_ENABLED = os.environ.get("MCP_ENABLED", "true").lower() in ("1", "true", "yes")
    MCP_ALLOWED_ORIGINS = [o for o in os.environ.get("MCP_ALLOWED_ORIGINS", "").split(",") if o]
    RESERVATION_HOLD_DAYS = _env_int("RESERVATION_HOLD_DAYS", 7)
    MIN_PASSWORD_LENGTH = _env_int("MIN_PASSWORD_LENGTH", 10)

    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(os.getcwd(), "uploads"))
    MAX_UPLOAD_BYTES = _env_int("MAX_UPLOAD_MB", 25) * 1024 * 1024          # per document
    MAX_CONTENT_LENGTH = _env_int("MAX_RESTORE_MB", 1024) * 1024 * 1024     # largest request (backup restore)
    STATIC_DIR = os.environ.get("STATIC_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "static"))
    ALLOWED_UPLOAD_EXT = {
        "pdf", "txt", "csv", "xlsx", "xls", "docx", "doc", "png", "jpg", "jpeg",
        "cfg", "conf", "log", "zip", "vsdx", "drawio",
    }

    CORS_ORIGINS = [o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o]
