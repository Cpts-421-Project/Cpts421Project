import os
from typing import Mapping, Optional
from urllib.parse import urlparse


def _strtobool(val: str) -> bool:
    """Convert truthy/falsy environment string values to bool without distutils."""
    return str(val).strip().lower() in {"1", "true", "t", "yes", "y", "on"}


def validate_public_app_url(raw_url: str, is_production: bool) -> str:
    """Validate PUBLIC_APP_URL scheme and host; production requires strictly https://."""
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    allowed_schemes = {"https"} if is_production else {"http", "https"}
    if parsed.scheme.lower() not in allowed_schemes or not parsed.netloc:
        expected = "https://" if is_production else "http:// or https://"
        raise RuntimeError(f"CRITICAL: PUBLIC_APP_URL must use {expected} and include a valid host.")
    return cleaned


def resolve_storage_bucket(env: Optional[Mapping[str, str]] = None) -> str:
    """Resolve the S3/MinIO/Railway bucket name from environment variables."""
    source = env if env is not None else os.environ
    return (
        source.get("MINIO_BUCKET")
        or source.get("MINIO_BUCKET_NAME")
        or source.get("AWS_S3_BUCKET_NAME")
        or source.get("AWS_BUCKET_NAME")
        or source.get("AWS_STORAGE_BUCKET_NAME")
        or source.get("AWS_BUCKET")
        or source.get("BUCKET_NAME")
        or source.get("BUCKET")
        or source.get("RAILWAY_BUCKET_NAME")
        or source.get("AWS_S3_BUCKET")
        or "uploads"
    )


def resolve_storage_endpoint(env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Resolve the S3/MinIO/Railway bucket endpoint URL from environment variables."""
    source = env if env is not None else os.environ
    return (
        source.get("MINIO_ENDPOINT")
        or source.get("AWS_ENDPOINT_URL")
        or source.get("AWS_S3_ENDPOINT_URL")
        or source.get("AWS_ENDPOINT_URL_S3")
        or source.get("S3_ENDPOINT")
        or source.get("ENDPOINT")
        or source.get("TIGRIS_URI")
    )


def resolve_s3_addressing_style(
    endpoint: Optional[str],
    env: Optional[Mapping[str, str]] = None,
) -> str:
    """Resolve S3 addressing style ('virtual' for Railway/Tigris buckets, 'path' for MinIO)."""
    source = env if env is not None else os.environ
    override = (source.get("S3_ADDRESSING_STYLE") or "").strip().lower()
    if override in {"path", "virtual", "auto"}:
        return override

    hostname = (urlparse((endpoint or "").strip()).hostname or "").lower()
    if (
        hostname == "storageapi.dev"
        or hostname.endswith(".storageapi.dev")
        or hostname == "storage.railway.app"
        or hostname.endswith(".storage.railway.app")
    ):
        return "virtual"
    return "path"


def resolve_storage_region(env: Optional[Mapping[str, str]] = None) -> str:
    """Resolve the S3/Tigris/Railway bucket region from environment variables."""
    source = env if env is not None else os.environ
    return (
        source.get("AWS_REGION")
        or source.get("AWS_DEFAULT_REGION")
        or source.get("REGION")
        or "auto"
    )


class Config:
    """Environment configuration manager."""

    # Database
    DATABASE_URL = os.environ.get('DATABASE_URL')
    if not DATABASE_URL:
        POSTGRES_USER = os.environ.get("POSTGRES_USER")
        POSTGRES_PASSWORD = os.environ.get("POSTGRES_PASSWORD")
        POSTGRES_DB = os.environ.get("POSTGRES_DB")
        POSTGRES_HOST = os.environ.get("POSTGRES_HOST", "localhost")
        POSTGRES_PORT = os.environ.get("POSTGRES_PORT", "5432")

        if not all([POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB]):
            raise RuntimeError(
                "CRITICAL: Database credentials not configured. "
                "Set DATABASE_URL or POSTGRES_USER, POSTGRES_PASSWORD, and POSTGRES_DB."
            )
        DATABASE_URL = f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
    
    # Railway/Heroku provide postgres:// which SQLAlchemy 1.4+ rejects
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    
    # DB Pool Config
    DB_POOL_SIZE = int(os.environ.get("DB_POOL_SIZE", "15"))
    DB_MAX_OVERFLOW = int(os.environ.get("DB_MAX_OVERFLOW", "5"))

    # Auth
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY")
    if not JWT_SECRET_KEY:
        # Fails loudly in production if secret isn't set
        raise RuntimeError("CRITICAL: JWT_SECRET_KEY environment variable is missing.")
    
    # S3 / MinIO / Railway Storage Bucket
    MINIO_ENDPOINT = resolve_storage_endpoint()
    if not MINIO_ENDPOINT:
        raise RuntimeError("CRITICAL: Storage endpoint is missing. Set MINIO_ENDPOINT or AWS_ENDPOINT_URL.")

    MINIO_ACCESS_KEY = (
        os.environ.get("MINIO_ACCESS_KEY")
        or os.environ.get("AWS_ACCESS_KEY_ID")
        or os.environ.get("ACCESS_KEY_ID")
        or os.environ.get("S3_ACCESS_KEY")
    )
    if not MINIO_ACCESS_KEY:
        raise RuntimeError("CRITICAL: Storage access key is missing. Set MINIO_ACCESS_KEY or AWS_ACCESS_KEY_ID.")

    MINIO_SECRET_KEY = (
        os.environ.get("MINIO_SECRET_KEY")
        or os.environ.get("AWS_SECRET_ACCESS_KEY")
        or os.environ.get("SECRET_ACCESS_KEY")
        or os.environ.get("S3_SECRET_KEY")
    )
    if not MINIO_SECRET_KEY:
        raise RuntimeError("CRITICAL: Storage secret key is missing. Set MINIO_SECRET_KEY or AWS_SECRET_ACCESS_KEY.")

    MINIO_BUCKET = resolve_storage_bucket()
    MINIO_PUBLIC_URL = (
        os.environ.get("MINIO_PUBLIC_URL")
        or os.environ.get("S3_PUBLIC_URL")
        or "/api/images"
    )
    AWS_REGION = resolve_storage_region()
    S3_ADDRESSING_STYLE = resolve_s3_addressing_style(MINIO_ENDPOINT)
    
    # App General
    DEBUG = _strtobool(os.environ.get("DEBUG", "False"))
    IS_PRODUCTION = bool(
        os.environ.get("RAILWAY_ENVIRONMENT")
        or os.environ.get("ENVIRONMENT") == "production"
    )

    # Password Reset & Outbound Email (never derived from untrusted Host headers)
    PASSWORD_RESET_EXPIRE_MINUTES = max(1, int(os.environ.get("PASSWORD_RESET_EXPIRE_MINUTES", "15")))
    _RAW_PUBLIC_APP_URL = os.environ.get("PUBLIC_APP_URL")
    if _RAW_PUBLIC_APP_URL is not None:
        PUBLIC_APP_URL = validate_public_app_url(_RAW_PUBLIC_APP_URL, IS_PRODUCTION)
    else:
        PUBLIC_APP_URL = "" if IS_PRODUCTION else "http://localhost:3000"

    SMTP_HOST = (os.environ.get("SMTP_HOST") or "").strip()
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = (os.environ.get("SMTP_USERNAME") or "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD") or ""
    SMTP_FROM_EMAIL = (os.environ.get("SMTP_FROM_EMAIL") or "").strip()
    SMTP_USE_TLS = _strtobool(os.environ.get("SMTP_USE_TLS", "True"))
    SMTP_USE_SSL = _strtobool(os.environ.get("SMTP_USE_SSL", "False"))
    SMTP_TIMEOUT_SECONDS = max(1, int(os.environ.get("SMTP_TIMEOUT_SECONDS", "10")))
    RESEND_API_KEY = (os.environ.get("RESEND_API_KEY") or "").strip()

    # CORS — comma-separated origins; defaults cover local dev
    ALLOWED_ORIGINS = [
        origin.strip()
        for origin in os.environ.get(
            "ALLOWED_ORIGINS",
            "http://localhost:3000,http://localhost:5173,http://127.0.0.1:3000,http://127.0.0.1:5173"
        ).split(",")
        if origin.strip()
    ]

config = Config()
