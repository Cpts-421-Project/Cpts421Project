"""
Unit tests for database seeder (seed_db.py).
Tests Normal, Edge, and Extraordinary scenarios using in-memory SQLite and mocks.
Strictly adheres to AAA pattern.
"""

from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import sys
import os

# Add backend and backend/src to path
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "src"))

from seed_db import (
    resolve_database_url,
    find_default_sql_file,
    execute_sql_file,
    seed_admin_users,
    get_database_summary,
    run_seeder,
    update_legacy_image_urls,
)
from src.models import Base, Object, Source, Tag, Image, User


@pytest.fixture
def sqlite_test_engine(tmp_path):
    """Create an isolated SQLite database with Base metadata tables created."""
    engine = create_engine(
        f"sqlite:///{tmp_path}/test_seed.db",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture
def sample_sql_file(tmp_path):
    """Create a sample valid SQL seed file compatible with SQLite syntax."""
    sql_path = tmp_path / "sample_seed.sql"
    sql_content = """
    INSERT INTO sources (citation_text) VALUES ('Met Museum Test Citation');

    INSERT INTO objects (object_type, inventory_number, description, date_display, date_start, date_end, review_status)
    VALUES ('Terracotta Oil Lamp', 'TEST-INV-001', 'Test Lamp description: details', 'c. 300 AD', 200, 400, 'accepted');

    INSERT INTO tags (tag_name) VALUES ('Roman');

    INSERT INTO images (object_id, source_id, image_type, view_type, file_url)
    VALUES (1, 1, 'Photograph', 'Front', 'https://example.com/test-lamp.jpg');

    INSERT INTO image_tags (image_id, tag_id) VALUES (1, 1);
    """
    sql_path.write_text(sql_content, encoding="utf-8")
    return sql_path


# =====================================================================
# 1. Normal Cases (The Happy Path)
# =====================================================================

def test_resolveDatabaseUrl_withPostgresScheme_normalizesToPostgresql():
    # Arrange
    raw_url = "postgres://user:pass@host:5432/dbname"

    # Act
    normalized_url = resolve_database_url(raw_url)

    # Assert
    assert normalized_url == "postgresql://user:pass@host:5432/dbname"


def test_executeSqlFile_validScript_insertsRecords(sqlite_test_engine, sample_sql_file):
    # Arrange
    engine = sqlite_test_engine

    # Act
    execute_sql_file(engine, sample_sql_file)
    summary = get_database_summary(engine)

    # Assert
    assert summary["total_sources"] == 1
    assert summary["total_objects"] == 1
    assert summary["accepted_objects"] == 1
    assert summary["total_images"] == 1
    assert summary["total_tags"] == 1
    assert summary["total_image_tags"] == 1


def test_seedAdminUsers_freshDb_createsAdmins(sqlite_test_engine):
    # Arrange
    engine = sqlite_test_engine

    # Act
    seed_admin_users(engine)
    summary = get_database_summary(engine)

    # Assert
    assert summary["total_users"] == 3
    by_username = {u["username"]: u for u in summary["users"]}
    assert by_username["halliemeredith"]["role"] == "super_admin"
    assert by_username["asafKedar"]["role"] == "super_admin"
    assert by_username["keagen"]["role"] == "admin"


def test_seedAdminUsers_existingLegacyAdmin_upgradesRoleToSuperAdminPreservingHash(sqlite_test_engine):
    # Arrange: insert founder with legacy 'admin' role and known password_hash
    engine = sqlite_test_engine
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add(
        User(
            email="Hallie.Meredith@lincoln.oxon.org",
            username="halliemeredith",
            password_hash="legacy-hash-preserved",
            is_admin=True,
            role="admin",
        )
    )
    session.commit()
    session.close()

    # Act
    seed_admin_users(engine)

    # Assert: upgraded to super_admin without overwriting existing password_hash
    session = Session()
    hallie = session.query(User).filter(User.username == "halliemeredith").one()
    asaf = session.query(User).filter(User.username == "asafKedar").one()
    assert hallie.role == "super_admin"
    assert hallie.is_admin is True
    assert hallie.password_hash == "legacy-hash-preserved"
    assert asaf.role == "super_admin"
    session.close()


# =====================================================================
# 2. Edge Cases (Boundary Conditions & Idempotency)
# =====================================================================

def test_seedAdminUsers_calledTwice_isIdempotent(sqlite_test_engine):
    # Arrange
    engine = sqlite_test_engine
    seed_admin_users(engine)

    # Act: run a second time
    seed_admin_users(engine)
    summary = get_database_summary(engine)

    # Assert: no duplicate admins created
    assert summary["total_users"] == 3


def test_runSeeder_verifyOnly_doesNotMutateDatabase(sqlite_test_engine, sample_sql_file):
    # Arrange
    engine = sqlite_test_engine
    db_url = str(engine.url)

    # Act
    summary = run_seeder(
        database_url=db_url,
        sql_file_path=sample_sql_file,
        seed_admins=True,
        verify_only=True,
    )

    # Assert: verify_only should see 0 records because seeding was skipped
    assert summary["total_objects"] == 0
    assert summary["total_users"] == 0


def test_findDefaultSqlFile_returnsExistingOrResolvedPath():
    # Act
    path = find_default_sql_file()

    # Assert
    assert path is not None
    assert isinstance(path, Path)
    assert path.name == "filtered_small.sql"


# =====================================================================
# 3. Extraordinary Cases (Sad Path & Fault Handling)
# =====================================================================

def test_executeSqlFile_nonExistentPath_throwsFileNotFoundError(sqlite_test_engine, tmp_path):
    # Arrange
    missing_file = tmp_path / "does_not_exist.sql"

    # Act & Assert
    with pytest.raises(FileNotFoundError):
        execute_sql_file(sqlite_test_engine, missing_file)


def test_resolveDatabaseUrl_noEnvOrParam_throwsValueError(monkeypatch):
    # Arrange: clear DATABASE_URL and mock non-existent .env
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(Path, "is_file", lambda self: False)

    # Act & Assert
    with pytest.raises(ValueError) as exc_info:
        resolve_database_url(None)
    assert "Database URL not found" in str(exc_info.value)


def test_executeSqlFile_invalidSqlSyntax_rollsBackAndThrows(sqlite_test_engine, tmp_path):
    # Arrange
    invalid_sql = tmp_path / "bad.sql"
    invalid_sql.write_text("THIS IS NOT VALID SQL STATEMENT;", encoding="utf-8")

    # Act & Assert
    with pytest.raises(Exception):
        execute_sql_file(sqlite_test_engine, invalid_sql)


# =====================================================================
# 4. Image Migration to Bucket Tests
# =====================================================================

def test_migrateExternalImagesToBucket_normalLocalFile_migratesSuccessfully(sqlite_test_engine, sample_sql_file, tmp_path):
    # Arrange: Seed database with sample containing 1 external image
    engine = sqlite_test_engine
    execute_sql_file(engine, sample_sql_file)

    # Create dummy local image file
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    local_img = images_dir / "met_TEST_INV_001.jpg"
    local_img.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 20)

    from unittest.mock import patch
    with patch("src.services.s3_service.upload_bytes_to_minio") as mock_upload:
        mock_upload.return_value = "http://test:9000/uploads/met_TEST_INV_001.jpg"

        # Act
        from seed_db import migrate_external_images_to_bucket
        stats = migrate_external_images_to_bucket(engine, images_dir=images_dir)

        # Assert
        assert stats["total"] == 1
        assert stats["migrated"] == 1
        assert stats["failed"] == 0

        # Verify DB updated
        Session = sessionmaker(bind=engine)
        session = Session()
        img = session.query(Image).first()
        assert img.file_url == "http://test:9000/uploads/met_TEST_INV_001.jpg"
        session.close()


def test_migrateExternalImagesToBucket_edgeAlreadyInBucket_skipsMigration(sqlite_test_engine, tmp_path):
    # Arrange: Create an image that is already in bucket
    engine = sqlite_test_engine
    Session = sessionmaker(bind=engine)
    session = Session()
    bucket_url = "http://test:9000/uploads/already_there.jpg"
    img = Image(file_url=bucket_url)
    session.add(img)
    session.commit()
    session.close()

    # Act
    from seed_db import migrate_external_images_to_bucket
    stats = migrate_external_images_to_bucket(engine, images_dir=tmp_path)

    # Assert
    assert stats["total"] == 0
    assert stats["migrated"] == 0


def test_migrateExternalImagesToBucket_extraordinaryMissingCredentials_gracefullySkips(sqlite_test_engine, tmp_path):
    # Arrange
    engine = sqlite_test_engine
    from unittest.mock import patch
    from src.config import config

    with patch.object(config, "MINIO_ACCESS_KEY", ""):
        # Act
        from seed_db import migrate_external_images_to_bucket
        stats = migrate_external_images_to_bucket(engine, images_dir=tmp_path)

        # Assert: Gracefully skips without raising
        assert stats["total"] == 0
        assert stats["migrated"] == 0


def test_updateLegacyImageUrls_normalMetUrl_updatesToInternalBucketEndpoint(sqlite_test_engine):
    # Arrange
    engine = sqlite_test_engine
    Session = sessionmaker(bind=engine)
    session = Session()

    obj = Object(
        object_type="Terracotta Flask",
        inventory_number="241793",
        date_display="c. 100 AD",
        date_start=50,
        date_end=150,
        review_status="accepted",
    )
    session.add(obj)
    session.commit()
    session.refresh(obj)

    img = Image(
        object_id=obj.id,
        image_type="Photograph",
        view_type="Front",
        file_url="https://collectionapi.metmuseum.org/api/collection/v1/iiif/241793/2090712/main-image",
    )
    session.add(img)
    session.commit()
    target_obj_id = obj.id
    session.close()

    # Act
    updated = update_legacy_image_urls(engine)

    # Assert
    assert updated == 1
    session = Session()
    db_img = session.query(Image).filter(Image.object_id == target_obj_id).first()
    assert db_img.file_url == "/api/images/met_241793.jpg"
    session.close()


def test_updateLegacyImageUrls_edgeAlreadyInternal_skipsUpdate(sqlite_test_engine):
    # Arrange
    engine = sqlite_test_engine
    Session = sessionmaker(bind=engine)
    session = Session()

    obj = Object(
        object_type="Terracotta Flask",
        inventory_number="241793",
        date_display="c. 100 AD",
        date_start=50,
        date_end=150,
        review_status="accepted",
    )
    session.add(obj)
    session.commit()
    session.refresh(obj)

    img = Image(
        object_id=obj.id,
        image_type="Photograph",
        view_type="Front",
        file_url="/api/images/met_241793.jpg",
    )
    session.add(img)
    session.commit()
    session.close()

    # Act
    updated = update_legacy_image_urls(engine)

    # Assert: zero rows updated
    assert updated == 0


def test_executeSqlFile_productionSeedExecutedTwice_isIdempotentAndPopulatesVerifiedMetadata(sqlite_test_engine):
    # Arrange
    from sqlalchemy import text

    engine = sqlite_test_engine
    sql_path = find_default_sql_file()
    assert sql_path == BACKEND_DIR / "data" / "filtered_small.sql"

    # Act: run production seed SQL twice
    execute_sql_file(engine, sql_path)
    execute_sql_file(engine, sql_path)

    # Assert: exact totals and verified field completeness without fabrication
    with engine.connect() as conn:
        total_objs = conn.execute(text("SELECT COUNT(*) FROM objects")).scalar()
        total_imgs = conn.execute(text("SELECT COUNT(*) FROM images")).scalar()
        unk_dates = conn.execute(text("SELECT COUNT(*) FROM objects WHERE date_display = 'Unknown'")).scalar()
        mat_count = conn.execute(text("SELECT COUNT(*) FROM objects WHERE material IS NOT NULL")).scalar()
        loc_count = conn.execute(text("SELECT COUNT(*) FROM objects WHERE present_location IS NOT NULL")).scalar()
        basis_count = conn.execute(text("SELECT COUNT(*) FROM objects WHERE date_basis IS NOT NULL")).scalar()
        dims_count = conn.execute(text("SELECT COUNT(*) FROM objects WHERE dimensions_display IS NOT NULL")).scalar()
        met_urls = conn.execute(
            text("SELECT COUNT(*) FROM objects WHERE external_url LIKE 'https://www.metmuseum.org/art/collection/search/%'")
        ).scalar()
        kg_weights = conn.execute(text("SELECT COUNT(*) FROM objects WHERE weight LIKE '% kg'")).scalar()
        null_seq = conn.execute(text("SELECT COUNT(*) FROM images WHERE image_sequence IS NULL")).scalar()
        src_ident_count = conn.execute(text("SELECT COUNT(*) FROM images WHERE source_identifier IS NOT NULL")).scalar()

        assert total_objs == 61
        assert total_imgs == 63
        assert unk_dates == 0
        assert mat_count == 61
        assert loc_count == 61
        assert basis_count == 61
        assert dims_count == 61
        assert met_urls == 39
        assert kg_weights == 7
        assert null_seq == 0
        assert src_ident_count == 62

        # Verify unverified fields stay NULL (never fabricated)
        lamp = conn.execute(text("SELECT findspot, latitude, longitude FROM objects WHERE inventory_number = '241792'")).mappings().one()
        assert lamp["findspot"] is None
        assert lamp["latitude"] is None
        assert lamp["longitude"] is None

        vatican = conn.execute(
            text("SELECT material, findspot, production_location, weight, dimensions_display FROM objects WHERE inventory_number = '60788'")
        ).mappings().one()
        assert vatican["material"] == "Glass, gold leaf (gold-glass)"
        assert vatican["findspot"] == "Catacomb of San Saturnino (Via Salaria), Rome"
        assert vatican["production_location"] is None
        assert vatican["weight"] is None
        assert vatican["dimensions_display"] == "Diam. 16.0 cm (160 mm)"

        bm_stele = conn.execute(
            text("SELECT inscription_present, inscription_1, publications, external_url FROM objects WHERE inventory_number = '1805,0703.183'")
        ).mappings().one()
        assert bool(bm_stele["inscription_present"]) is True
        assert bm_stele["inscription_1"] == "Ξάνθιππος"
        assert "IG I³ 1282bis" in bm_stele["publications"]
        assert bm_stele["external_url"] is None


def test_executeSqlFile_preservesAdminCustomMetadataOnReseed(sqlite_test_engine):
    # Arrange
    from sqlalchemy import text

    engine = sqlite_test_engine
    sql_path = find_default_sql_file()
    execute_sql_file(engine, sql_path)

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE objects SET material = 'Admin Edited Material', publications = 'Custom Study 2026' WHERE inventory_number = '241792'")
        )

    # Act: re-run production seed SQL
    execute_sql_file(engine, sql_path)

    # Assert: COALESCE guards preserve admin edits on existing records
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT material, publications FROM objects WHERE inventory_number = '241792'")
        ).mappings().one()
        assert row["material"] == "Admin Edited Material"
        assert row["publications"] == "Custom Study 2026"


def test_executeSqlFile_preservesPendingAndRejectedReviewQueueItemsOnReseed(sqlite_test_engine):
    # Arrange: run initial production seed
    from sqlalchemy import text

    engine = sqlite_test_engine
    sql_path = find_default_sql_file()
    execute_sql_file(engine, sql_path)

    with engine.begin() as conn:
        # Discovered pending item, rejected item, legacy pending_date_check item, and admin-demoted seed items
        conn.execute(
            text(
                """
                INSERT INTO objects (object_type, inventory_number, date_display, date_start, date_end, review_status)
                VALUES
                    ('Discovered Glass Cup', 'CMA-9999', '300 CE', 300, 300, 'pending'),
                    ('Rejected Shard', 'REJ-9999', '250 CE', 250, 250, 'rejected'),
                    ('Legacy Scraper Lamp', 'LEGACY-9999', '200 CE', 200, 200, 'pending_date_check')
                """
            )
        )
        conn.execute(
            text(
                "UPDATE objects SET review_status = 'pending' WHERE inventory_number IN ('20.3.11', '60788')"
            )
        )
        conn.execute(
            text(
                "UPDATE objects SET review_status = 'rejected' WHERE inventory_number = 'EA37976'"
            )
        )

    # Act: simulate system update / container restart re-running filtered_small.sql
    execute_sql_file(engine, sql_path)

    # Assert: pending & rejected items stay in their review states; only legacy pending_date_check upgrades
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT inventory_number, review_status
                FROM objects
                WHERE inventory_number IN ('CMA-9999', 'REJ-9999', 'LEGACY-9999', '20.3.11', 'EA37976', '60788')
                """
            )
        ).mappings().all()
        status_by_inv = {r["inventory_number"]: r["review_status"] for r in rows}

        assert status_by_inv["CMA-9999"] == "pending"
        assert status_by_inv["REJ-9999"] == "rejected"
        assert status_by_inv["20.3.11"] == "pending"
        assert status_by_inv["60788"] == "pending"
        assert status_by_inv["EA37976"] == "rejected"
        assert status_by_inv["LEGACY-9999"] == "accepted"


def test_seedSqlFiles_neverUseWildcardPendingAutoAccept():
    # Arrange
    repo_root = BACKEND_DIR.parent.parent
    sql_files = [
        BACKEND_DIR / "data" / "filtered_small.sql",
        BACKEND_DIR / "data" / "met_ancient_workers.sql",
        BACKEND_DIR / "data" / "bm_ancient_workers.sql",
        repo_root / "data" / "reduced_dataset" / "filtered_small.sql",
    ]

    # Act & Assert
    for sql_file in sql_files:
        content = sql_file.read_text(encoding="utf-8")
        lowered = content.lower()
        assert "like 'pending%'" not in lowered, f"Wildcard pending auto-accept found in {sql_file}"
        assert "review_status = excluded.review_status" not in lowered, (
            f"Unconditional review_status overwrite found in {sql_file}"
        )


def test_syncLocalImagesToBucket_normalMissingImages_uploadsOnlyMissing(tmp_path):
    # Arrange
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    (images_dir / "met_1.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)
    (images_dir / "bm_2.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)
    (images_dir / ".DS_Store").write_bytes(b"ignored")

    from unittest.mock import patch
    from seed_db import sync_local_images_to_bucket

    with patch("src.services.s3_service.list_bucket_keys", return_value={"met_1.jpg"}), \
         patch("src.services.s3_service.upload_bytes_to_minio", return_value="/api/images/bm_2.jpg") as mock_upload:
        # Act
        stats = sync_local_images_to_bucket(images_dir=images_dir)

        # Assert
        assert stats["uploaded"] == 1
        assert stats["already_in_bucket"] == 1
        assert stats["failed"] == 0
        mock_upload.assert_called_once()
        assert mock_upload.call_args.kwargs["file_name"] == "bm_2.jpg"


def test_migrateExternalImagesToBucket_edgeProxyUrlsInDb_stillSyncsLocalSeedImages(sqlite_test_engine, tmp_path):
    # Arrange: DB already has /api/images/... proxy URLs (like filtered_small.sql), but bucket is empty
    engine = sqlite_test_engine
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add(Image(file_url="/api/images/bm_2.jpg"))
    session.commit()
    session.close()

    images_dir = tmp_path / "images"
    images_dir.mkdir()
    (images_dir / "bm_2.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)

    from unittest.mock import patch
    from seed_db import migrate_external_images_to_bucket

    with patch("src.services.s3_service.list_bucket_keys", return_value=set()), \
         patch("src.services.s3_service.upload_bytes_to_minio", return_value="/api/images/bm_2.jpg"):
        # Act
        stats = migrate_external_images_to_bucket(engine, images_dir=images_dir)

        # Assert
        assert stats["total"] == 0
        assert stats["migrated"] == 0
        assert stats["seed_uploaded"] == 1
        assert stats["seed_failed"] == 0


def test_syncLocalImagesToBucket_extraordinaryUploadError_countsFailureGracefully(tmp_path):
    # Arrange
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    (images_dir / "bad_img.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)

    from unittest.mock import patch
    from seed_db import sync_local_images_to_bucket

    with patch("src.services.s3_service.list_bucket_keys", return_value=set()), \
         patch("src.services.s3_service.upload_bytes_to_minio", side_effect=RuntimeError("S3 unavailable")):
        # Act
        stats = sync_local_images_to_bucket(images_dir=images_dir)

        # Assert
        assert stats["uploaded"] == 0
        assert stats["failed"] == 1


def test_syncLocalImagesToBucket_extraordinaryBucketUnreachable_abortsWithoutUploading(tmp_path):
    # Arrange
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    (images_dir / "met_1.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)

    from unittest.mock import patch
    from src.exceptions import StorageError
    from seed_db import sync_local_images_to_bucket

    with patch("src.services.s3_service.list_bucket_keys", side_effect=StorageError("Unreachable")), \
         patch("src.services.s3_service.upload_bytes_to_minio") as mock_upload:
        # Act
        stats = sync_local_images_to_bucket(images_dir=images_dir)

        # Assert
        assert stats == {"uploaded": 0, "already_in_bucket": 0, "failed": 0}
        mock_upload.assert_not_called()


def test_migrateExternalImagesToBucket_multipleExternalImagesSameObject_usesUniqueKeys(sqlite_test_engine, tmp_path):
    # Arrange: 1 Object with 2 external Image URLs (multi-view museum record)
    engine = sqlite_test_engine
    Session = sessionmaker(bind=engine)
    session = Session()
    obj = Object(
        object_type="Bowl",
        inventory_number="1943.395",
        date_display="3rd century",
        date_start=200,
        date_end=299,
        review_status="accepted",
    )
    session.add(obj)
    session.flush()
    img1 = Image(object_id=obj.id, file_url="https://openaccess-cdn.clevelandart.org/1943.395/1943.395_web.jpg")
    img2 = Image(object_id=obj.id, file_url="https://openaccess-cdn.clevelandart.org/1943.395/1943.395_alt0_web.jpg")
    session.add_all([img1, img2])
    session.commit()
    id1, id2 = img1.id, img2.id
    session.close()

    from unittest.mock import patch
    from seed_db import migrate_external_images_to_bucket

    def fake_download(image_url, object_identifier=None, prefix="obj", custom_filename=None):
        return f"/api/images/{custom_filename}.jpg"

    with patch("src.services.s3_service.download_and_store_image", side_effect=fake_download) as mock_dl:
        # Act
        stats = migrate_external_images_to_bucket(engine, images_dir=tmp_path)

    # Assert
    assert stats["total"] == 2
    assert stats["migrated"] == 2
    assert stats["failed"] == 0
    assert [call.kwargs["custom_filename"] for call in mock_dl.call_args_list] == [
        f"obj_1943_395_{id1}",
        f"obj_1943_395_{id2}",
    ]
    verify_session = Session()
    urls = [row.file_url for row in verify_session.query(Image).order_by(Image.id.asc()).all()]
    verify_session.close()
    assert urls == [
        f"/api/images/obj_1943_395_{id1}.jpg",
        f"/api/images/obj_1943_395_{id2}.jpg",
    ]



