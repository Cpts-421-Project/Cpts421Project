"""
Database Seeding Script for Academic Artifact Research Database.
Seeds initial sources, objects, images, tags, image_tags, and default admin users.

Idempotent: Safe to run multiple times without duplicating records.
Supports:
  - Local PostgreSQL / Docker Compose
  - Remote / Production PostgreSQL (Railway)
  - SQLite (testing / verification)
"""

import argparse
import logging
import os
import sys
from pathlib import Path
import secrets
from typing import Dict, Any, Optional, List, Set
from urllib.parse import urlparse

import bcrypt
from sqlalchemy import create_engine, text, func
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

# Setup structured logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("seed_db")


def get_default_admins() -> List[Dict[str, str]]:
    """
    Retrieve admin account specifications with passwords loaded from environment variables.
    Avoids storing plaintext credentials in version control.
    Env Vars:
      - Admin 1: ADMIN_HALLIE_PASSWORD or ADMIN_PASSWORD_1
      - Admin 2: ADMIN_ASAF_PASSWORD or ADMIN_PASSWORD_2 or ADMIN_PASSWORD
    """
    is_production = os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("ENVIRONMENT") == "production"

    hallie_pw = os.environ.get("ADMIN_HALLIE_PASSWORD") or os.environ.get("ADMIN_PASSWORD_1")
    if not hallie_pw:
        if is_production:
            hallie_pw = secrets.token_urlsafe(18)
            logger.warning(
                "No password in env for halliemeredith. Generated temporary random admin password: %s",
                hallie_pw
            )
        else:
            hallie_pw = os.environ.get("DEFAULT_ADMIN_PASSWORD", "DevAdminPass!2026")

    asaf_pw = (
        os.environ.get("ADMIN_ASAF_PASSWORD")
        or os.environ.get("ADMIN_PASSWORD_2")
        or os.environ.get("ADMIN_PASSWORD")
    )
    if not asaf_pw:
        if is_production:
            asaf_pw = secrets.token_urlsafe(18)
            logger.warning(
                "No password in env for asafKedar. Generated temporary random admin password: %s",
                asaf_pw
            )
        else:
            asaf_pw = os.environ.get("DEFAULT_ADMIN_PASSWORD", "DevAdminPass!2026")
    
    keagen_pw = os.environ.get("ADMIN_KEAGEN_PASSWORD") or os.environ.get("ADMIN_PASSWORD_3")
    if not keagen_pw:
        if is_production:
            keagen_pw = secrets.token_urlsafe(18)
            logger.warning(
                "No password in env for keagen. Generated temporary random admin password: %s",
                keagen_pw
            )
        else:
            keagen_pw = os.environ.get("DEFAULT_ADMIN_PASSWORD", "DevAdminPass!2026")

    return [
        {
            "email": "Hallie.Meredith@lincoln.oxon.org",
            "username": "halliemeredith",
            "password": hallie_pw,
            "role": "super_admin",
        },
        {
            "email": "asaf.kedar1@gmail.com",
            "username": "asafKedar",
            "password": asaf_pw,
            "role": "super_admin",
        },
        {
            "email": "keagen@tarmori.com",
            "username": "keagen",
            "password": keagen_pw,
            "role": "admin",
        },
    ]


DEFAULT_ADMINS = get_default_admins()


def resolve_database_url(cli_url: Optional[str] = None) -> str:
    """
    Resolve and normalize the database connection URL.
    Checks CLI arg -> DATABASE_URL env var -> deployment/.env fallback.
    Normalizes 'postgres://' to 'postgresql://' for SQLAlchemy compatibility.
    """
    url = cli_url or os.environ.get("DATABASE_URL")

    if not url:
        # Check deployment/.env if present
        env_path = Path(__file__).resolve().parent.parent.parent / "deployment" / ".env"
        if env_path.is_file():
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("DATABASE_URL="):
                            url = line.split("=", 1)[1].strip().strip('"').strip("'")
                            break
            except Exception as e:
                logger.warning("Failed to parse %s: %s", env_path, e)

    if not url:
        raise ValueError(
            "Database URL not found. Pass --database-url or set the DATABASE_URL environment variable."
        )

    # Normalize Railway/Heroku URL scheme
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)

    return url


def find_default_sql_file() -> Path:
    """Find default filtered_small.sql path relative to backend or repo."""
    candidates = [
        Path(__file__).resolve().parent / "data" / "filtered_small.sql",
        Path("/app/data/filtered_small.sql"),
        Path(__file__).resolve().parent.parent.parent / "data" / "reduced_dataset" / "filtered_small.sql",
        Path("data/reduced_dataset/filtered_small.sql"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def execute_sql_file(engine: Engine, sql_file_path: Path) -> None:
    """
    Execute SQL script using raw DBAPI connection to avoid SQLAlchemy
    bind-parameter parsing issues with colons in URLs or text.
    """
    if not sql_file_path.is_file():
        raise FileNotFoundError(f"SQL file not found at: {sql_file_path}")

    logger.info("Reading SQL seed file from %s...", sql_file_path)
    with open(sql_file_path, "r", encoding="utf-8") as f:
        sql_content = f.read()

    logger.info("Executing SQL statements...")
    raw_conn = engine.raw_connection()
    try:
        cursor = raw_conn.cursor()
        if hasattr(cursor, "executescript"):
            # SQLite support
            cursor.executescript(sql_content)
        else:
            # PostgreSQL (psycopg2) supports multi-statement strings.
            # Enabling autocommit allows the SQL file's BEGIN...COMMIT to govern transactions cleanly.
            if hasattr(raw_conn, "autocommit"):
                raw_conn.autocommit = True
            cursor.execute(sql_content)
        cursor.close()
        logger.info("SQL seed executed and committed successfully.")
    except Exception as exc:
        try:
            if hasattr(raw_conn, "rollback"):
                raw_conn.rollback()
        except Exception:
            pass
        logger.error("Failed to execute SQL seed: %s", exc)
        raise
    finally:
        raw_conn.close()


def seed_admin_users(engine: Engine) -> None:
    """Seed initial administrator accounts if they do not already exist."""
    # Import models safely
    backend_src = str(Path(__file__).resolve().parent / "src")
    if backend_src not in sys.path:
        sys.path.insert(0, backend_src)

    from src.models import User

    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        for admin in get_default_admins():
            existing = session.query(User).filter(User.email == admin["email"]).first()
            target_role = admin.get("role", "admin")
            if not existing:
                password_bytes = admin["password"].encode("utf-8")
                hashed_pw = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")
                new_user = User(
                    email=admin["email"],
                    username=admin["username"],
                    password_hash=hashed_pw,
                    is_admin=True,
                    role=target_role,
                )
                session.add(new_user)
                session.commit()
                logger.info("Created %s user: %s (%s)", target_role, admin["username"], admin["email"])
            else:
                needs_super_upgrade = target_role == "super_admin" and (existing.role != "super_admin" or not existing.is_admin)
                needs_admin_repair = existing.role not in ("admin", "super_admin") or not existing.is_admin
                if needs_super_upgrade:
                    existing.role = "super_admin"
                    existing.is_admin = True
                    session.commit()
                    logger.info("Upgraded existing admin user to super_admin: %s (%s)", admin["username"], admin["email"])
                elif needs_admin_repair:
                    existing.role = target_role if existing.role not in ("admin", "super_admin") else existing.role
                    existing.is_admin = True
                    session.commit()
                    logger.info("Repaired existing admin user role (%s): %s (%s)", existing.role, admin["username"], admin["email"])
                else:
                    logger.info("Admin user already exists: %s (%s)", admin["username"], admin["email"])
    except Exception as exc:
        session.rollback()
        logger.error("Error seeding admin users: %s", exc)
        raise
    finally:
        session.close()


def find_default_images_dir() -> Optional[Path]:
    """Find default directory containing pre-downloaded seed images."""
    candidates = [
        Path(__file__).resolve().parent / "data" / "images",
        Path(__file__).resolve().parent.parent.parent / "data" / "reduced_dataset" / "images",
        Path("/app/data/images"),
        Path("data/reduced_dataset/images"),
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def update_legacy_image_urls(engine: Engine) -> int:
    """
    Idempotently updates any existing image records containing legacy external
    Met Museum URLs to our internal bucket proxy endpoint: /api/images/met_<inventory_number>.jpg.
    Works independently of S3 connectivity so the frontend immediately stops calling the Met.
    """
    backend_src = str(Path(__file__).resolve().parent / "src")
    if backend_src not in sys.path:
        sys.path.insert(0, backend_src)

    from src.models import Image, Object
    from sqlalchemy import or_

    Session = sessionmaker(bind=engine)
    session = Session()
    updated_count = 0
    try:
        legacy_images = (
            session.query(Image)
            .join(Object, Image.object_id == Object.id)
            .filter(
                or_(
                    Image.file_url.like("%metmuseum%"),
                    Image.file_url.like("%collectionapi%")
                )
            )
            .all()
        )
        for img in legacy_images:
            if img.object and img.object.inventory_number:
                safe_inv = "".join(c if c.isalnum() else "_" for c in str(img.object.inventory_number))
                img.file_url = f"/api/images/met_{safe_inv}.jpg"
                updated_count += 1
        if updated_count > 0:
            session.commit()
            logger.info("Successfully updated %d legacy image URLs to /api/images/met_<inv>.jpg", updated_count)
    except Exception as exc:
        session.rollback()
        logger.warning("Failed updating legacy image URLs: %s", exc)
    finally:
        session.close()

    return updated_count


ALLOWED_SEED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def sync_local_images_to_bucket(
    images_dir: Optional[Path] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, int]:
    """
    Ensure every bundled seed image in `images_dir` exists in the configured S3 bucket.
    Lists existing bucket keys once and uploads only missing image files.
    """
    backend_src = str(Path(__file__).resolve().parent / "src")
    if backend_src not in sys.path:
        sys.path.insert(0, backend_src)

    from src.config import config
    from src.exceptions import StorageError
    from src.services.s3_service import list_bucket_keys, upload_bytes_to_minio

    stats = {"uploaded": 0, "already_in_bucket": 0, "failed": 0}
    if not config.MINIO_ACCESS_KEY or not config.MINIO_ENDPOINT:
        logger.warning("Storage bucket credentials not configured. Skipping seed image sync.")
        return stats

    resolved_images_dir = images_dir or find_default_images_dir()
    if not resolved_images_dir or not resolved_images_dir.is_dir():
        logger.info("No local seed images directory found; skipping seed image sync.")
        return stats

    skip_keys_set = set(skip_keys or ())
    image_files = [
        path
        for path in sorted(resolved_images_dir.iterdir())
        if path.is_file()
        and not path.name.startswith(".")
        and path.suffix.lower() in ALLOWED_SEED_IMAGE_EXTENSIONS
    ]
    candidate_files = [path for path in image_files if path.name not in skip_keys_set]
    if not candidate_files:
        logger.info("No un-synced local seed images to upload.")
        return stats

    endpoint_host = urlparse(config.MINIO_ENDPOINT).netloc or config.MINIO_ENDPOINT
    logger.info(
        "Syncing local seed images to bucket=%s endpoint=%s addressing_style=%s",
        config.MINIO_BUCKET,
        endpoint_host,
        getattr(config, "S3_ADDRESSING_STYLE", "path"),
    )

    try:
        existing_keys = list_bucket_keys(raise_on_error=True) | skip_keys_set
    except StorageError as exc:
        logger.warning("Storage bucket unreachable during seed image sync; skipping: %s", exc)
        return stats

    consecutive_failures = 0
    for local_path in candidate_files:
        if local_path.name in existing_keys:
            stats["already_in_bucket"] += 1
            continue
        try:
            content = local_path.read_bytes()
            upload_bytes_to_minio(content=content, file_name=local_path.name)
            existing_keys.add(local_path.name)
            stats["uploaded"] += 1
            consecutive_failures = 0
        except Exception as exc:
            stats["failed"] += 1
            consecutive_failures += 1
            logger.warning("Failed syncing local seed image %s to bucket: %s", local_path.name, exc)
            if consecutive_failures >= 3:
                logger.warning("Aborting seed image sync after %d consecutive upload failures.", consecutive_failures)
                break

    logger.info(
        "Seed image bucket sync complete: %d uploaded, %d already in bucket, %d failed.",
        stats["uploaded"],
        stats["already_in_bucket"],
        stats["failed"],
    )
    return stats


def migrate_external_images_to_bucket(
    engine: Engine,
    images_dir: Optional[Path] = None
) -> Dict[str, Any]:
    """
    Scans the database for any Image records with external URLs, migrates them
    into our storage bucket, and ensures all bundled seed images are uploaded to
    the bucket so it is never left empty.
    """
    backend_src = str(Path(__file__).resolve().parent / "src")
    if backend_src not in sys.path:
        sys.path.insert(0, backend_src)

    from src.models import Image, Object
    from src.services.s3_service import is_bucket_url, upload_bytes_to_minio, download_and_store_image
    from src.config import config

    # Check if S3 credentials are configured
    if not config.MINIO_ACCESS_KEY or not config.MINIO_ENDPOINT:
        logger.warning(
            "Storage bucket credentials not configured. Skipping external image migration."
        )
        return {
            "total": 0,
            "migrated": 0,
            "failed": 0,
            "skipped": 0,
            "seed_uploaded": 0,
            "seed_already_in_bucket": 0,
            "seed_failed": 0,
        }

    resolved_images_dir = images_dir or find_default_images_dir()
    Session = sessionmaker(bind=engine)
    session = Session()

    stats: Dict[str, Any] = {
        "total": 0,
        "migrated": 0,
        "failed": 0,
        "skipped": 0,
        "seed_uploaded": 0,
        "seed_already_in_bucket": 0,
        "seed_failed": 0,
    }
    uploaded_keys: Set[str] = set()
    try:
        images = session.query(Image).all()
        external_images = [img for img in images if img.file_url and not is_bucket_url(img.file_url)]
        stats["total"] = len(external_images)

        if not external_images:
            logger.info("All %d image records already reference bucket proxy URLs.", len(images))
        else:
            logger.info("Found %d external images to migrate into our storage bucket...", len(external_images))

            for img in external_images:
                obj = session.query(Object).filter(Object.id == img.object_id).first() if img.object_id else None
                inv_num = obj.inventory_number if obj else str(img.id)
                safe_inv = "".join(c if c.isalnum() else "_" for c in str(inv_num))
                target_filename = f"met_{safe_inv}.jpg"

                bucket_url = None

                # 1. Try local cached image file first (zero network overhead, instant & offline safe)
                if resolved_images_dir:
                    local_path = resolved_images_dir / target_filename
                    if local_path.is_file():
                        try:
                            with open(local_path, "rb") as f:
                                content = f.read()
                            bucket_url = upload_bytes_to_minio(
                                content=content,
                                content_type="image/jpeg",
                                file_name=target_filename
                            )
                            uploaded_keys.add(target_filename)
                            logger.info("Uploaded local seed image %s to bucket", target_filename)
                        except Exception as e:
                            logger.warning("Failed uploading local file %s to bucket: %s", local_path, e)

                # 2. If not local or local upload failed, try download from external URL
                if not bucket_url and img.file_url and img.file_url.startswith("http"):
                    try:
                        bucket_url = download_and_store_image(
                            image_url=img.file_url,
                            object_identifier=inv_num,
                            prefix="obj",
                            custom_filename=f"obj_{safe_inv}_{img.id}"
                        )
                    except Exception as e:
                        logger.warning("Failed downloading external image %s: %s", img.file_url, e)

                # 3. If successfully stored in bucket, update the record
                if bucket_url:
                    old_url = img.file_url
                    img.file_url = bucket_url
                    stats["migrated"] += 1
                    logger.info("Migrated photo for object %s: %s -> %s", inv_num, old_url, bucket_url)
                else:
                    stats["failed"] += 1
                    logger.warning("Could not migrate image for object %s (%s)", inv_num, img.file_url)

            session.commit()
            logger.info(
                "Image migration complete: %d migrated, %d failed out of %d total external images.",
                stats["migrated"], stats["failed"], stats["total"]
            )
    except Exception as exc:
        session.rollback()
        logger.error("Error during image migration to bucket: %s", exc)
        raise
    finally:
        session.close()

    sync_stats = sync_local_images_to_bucket(images_dir=resolved_images_dir, skip_keys=uploaded_keys)
    stats["seed_uploaded"] = sync_stats["uploaded"]
    stats["seed_already_in_bucket"] = sync_stats["already_in_bucket"]
    stats["seed_failed"] = sync_stats["failed"]
    return stats


def get_database_summary(engine: Engine) -> Dict[str, Any]:
    """Retrieve row counts across key tables for verification."""
    backend_src = str(Path(__file__).resolve().parent / "src")
    if backend_src not in sys.path:
        sys.path.insert(0, backend_src)

    from src.models import Object, Image, Source, Tag, User, image_tags
    from src.services.s3_service import is_bucket_url

    Session = sessionmaker(bind=engine)
    session = Session()
    summary = {}
    try:
        summary["total_objects"] = session.query(func.count(Object.id)).scalar() or 0
        summary["accepted_objects"] = (
            session.query(func.count(Object.id)).filter(Object.review_status == "accepted").scalar() or 0
        )
        summary["pending_objects"] = (
            session.query(func.count(Object.id)).filter(Object.review_status != "accepted").scalar() or 0
        )
        summary["total_images"] = session.query(func.count(Image.id)).scalar() or 0
        
        all_images = session.query(Image.file_url).all()
        summary["bucket_images"] = sum(1 for (url,) in all_images if url and is_bucket_url(url))
        summary["external_images"] = summary["total_images"] - summary["bucket_images"]

        summary["total_sources"] = session.query(func.count(Source.id)).scalar() or 0
        summary["total_tags"] = session.query(func.count(Tag.id)).scalar() or 0
        summary["total_image_tags"] = session.query(func.count()).select_from(image_tags).scalar() or 0
        summary["total_users"] = session.query(func.count(User.id)).scalar() or 0
        
        users = session.query(User.username, User.email, User.is_admin, User.role).all()
        summary["users"] = [
            {"username": u[0], "email": u[1], "is_admin": u[2], "role": u[3]}
            for u in users
        ]
    finally:
        session.close()

    return summary


def run_seeder(
    database_url: str,
    sql_file_path: Optional[Path] = None,
    seed_admins: bool = True,
    verify_only: bool = False,
    migrate_images: bool = True,
    images_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Main seeder orchestration function."""
    engine = create_engine(database_url, pool_pre_ping=True)

    if not verify_only:
        sql_path = sql_file_path or find_default_sql_file()
        logger.info("Target database: %s", database_url.split("@")[-1] if "@" in database_url else database_url)
        execute_sql_file(engine, sql_path)

        # Immediately normalize any existing or newly inserted legacy external image URLs
        try:
            update_legacy_image_urls(engine)
        except Exception as e:
            logger.warning("Non-fatal error updating legacy image URLs: %s", e)

        if seed_admins:
            seed_admin_users(engine)

        if migrate_images:
            try:
                migrate_external_images_to_bucket(engine, images_dir=images_dir)
            except Exception as e:
                logger.warning("Non-fatal error during image migration: %s", e)

    summary = get_database_summary(engine)
    logger.info("=== Database Verification Summary ===")
    logger.info("Total Objects:    %d (Accepted: %d, Pending: %d)",
                summary["total_objects"], summary["accepted_objects"], summary["pending_objects"])
    logger.info("Total Images:     %d (Bucket: %d, External: %d)",
                summary["total_images"], summary.get("bucket_images", 0), summary.get("external_images", 0))
    logger.info("Total Sources:    %d", summary["total_sources"])
    logger.info("Total Tags:       %d", summary["total_tags"])
    logger.info("Total Image Tags: %d", summary["total_image_tags"])
    logger.info("Total Users:      %d", summary["total_users"])
    for u in summary.get("users", []):
        logger.info("  - User: %s <%s> (admin=%s)", u["username"], u["email"], u["is_admin"])
    logger.info("=====================================")

    return summary


def main():
    parser = argparse.ArgumentParser(description="Seed database with artifacts and initial admin accounts.")
    parser.add_argument(
        "--database-url",
        "-d",
        type=str,
        default=None,
        help="Target database connection URL (defaults to DATABASE_URL env var).",
    )
    parser.add_argument(
        "--sql-file",
        "-f",
        type=Path,
        default=None,
        help="Path to SQL seed file (defaults to data/reduced_dataset/filtered_small.sql).",
    )
    parser.add_argument(
        "--skip-admins",
        action="store_true",
        help="Skip seeding default administrator accounts.",
    )
    parser.add_argument(
        "--skip-images",
        action="store_true",
        help="Skip migrating external images to storage bucket.",
    )
    parser.add_argument(
        "--migrate-images-only",
        action="store_true",
        help="Only run the image migration to bucket without executing SQL seeds.",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=None,
        help="Path to directory containing local seed images.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Do not seed data; only query and print existing database statistics.",
    )

    args = parser.parse_args()

    try:
        db_url = resolve_database_url(args.database_url)
        if args.migrate_images_only:
            engine = create_engine(db_url, pool_pre_ping=True)
            migrate_external_images_to_bucket(engine, images_dir=args.images_dir)
            get_database_summary(engine)
            return

        run_seeder(
            database_url=db_url,
            sql_file_path=args.sql_file,
            seed_admins=not args.skip_admins,
            verify_only=args.verify_only,
            migrate_images=not args.skip_images,
            images_dir=args.images_dir,
        )
    except Exception as exc:
        logger.error("Seeding operation failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
