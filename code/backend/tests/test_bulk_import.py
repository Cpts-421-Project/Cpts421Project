"""
Tests for Excel bulk artifact import service and /objects/bulk-import endpoint.
Covers Normal, Edge, and Extraordinary cases following AAA pattern with isolated DB & mocked storage.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-12345678901234567890")
os.environ.setdefault("MINIO_ENDPOINT", "http://localhost:9000")
os.environ.setdefault("MINIO_ACCESS_KEY", "minioadmin")
os.environ.setdefault("MINIO_SECRET_KEY", "minioadmin")
os.environ.setdefault("MINIO_BUCKET_NAME", "artifacts")

import io
import zipfile
from unittest.mock import patch

import bcrypt
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import src.main as main_module
from src.bot_defense import reset_bot_defense_state
from src.database import get_db
from src.main import app, _rate_limit_store
from src.models import Base, Image, Object, Source, User
from src.services import bulk_import_service

SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
test_engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_database():
    """Create isolated schema with admin and viewer users for each test."""
    reset_bot_defense_state()
    _rate_limit_store.clear()
    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()
    try:
        existing_obj = Object(
            object_type="Existing Lamp",
            date_display="200 CE",
            date_start=200,
            date_end=200,
            inventory_number="EXISTING-001",
            review_status="accepted",
        )
        db.add(existing_obj)

        admin_hash = bcrypt.hashpw("TestAdminPass!2026".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        viewer_hash = bcrypt.hashpw("TestViewerPass!2026".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        admin = User(
            email="admin@example.com",
            username="bulkAdmin",
            password_hash=admin_hash,
            role="admin",
        )
        viewer = User(
            email="viewer@example.com",
            username="bulkViewer",
            password_hash=viewer_hash,
            role="viewer",
        )
        db.add_all([admin, viewer])
        db.commit()
    finally:
        db.close()

    yield

    Base.metadata.drop_all(bind=test_engine)
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> None:
    res = client.post("/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200


def _build_xlsx_bytes(headers, rows, sheet_title="Artifacts") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


BASE_HEADERS = [
    "Object Type*",
    "Material",
    "Display Date*",
    "Start Date Range*",
    "End Date Range*",
    "Inventory Number",
    "Latitude",
    "Longitude",
    "Height",
    "Unit",
    "Weight",
    "Inscription Present?",
    "Image URL",
    "Image Source",
    "Image Type",
    "View Type",
    "Source Identifier #",
]


class TestBulkImportNormal:
    """Normal happy-path tests for dry-run validation, real import, and normalization."""

    def test_bulkImport_validDryRun_returnsPreviewWithoutPersisting(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        xlsx_bytes = _build_xlsx_bytes(
            BASE_HEADERS,
            [
                [
                    "Glass Beaker",
                    "Glass",
                    "1st century CE",
                    1,
                    100,
                    "BULK-001",
                    41.9,
                    12.5,
                    10.5,
                    "cm",
                    "120 g",
                    "Yes",
                    "https://images.metmuseum.org/CRDImages/gr/original/DP123.jpg",
                    "Metropolitan Museum of Art, 2026.",
                    "Photograph",
                    "Front",
                    "MET-123",
                ]
            ],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("import.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

        # Assert
        assert res.status_code == 200
        payload = res.json()
        assert payload["dry_run"] is True
        assert payload["objects_count"] == 1
        assert payload["images_count"] == 1
        assert payload["new_sources_count"] == 1
        assert payload["errors"] == []
        assert payload["created_count"] == 0
        assert payload["created_ids"] == []
        assert payload["preview"][0]["object_type"] == "Glass Beaker"

        db = TestingSessionLocal()
        try:
            assert db.query(Object).filter(Object.inventory_number == "BULK-001").first() is None
        finally:
            db.close()

    def test_bulkImport_validCommit_createsPendingObjectsAtomicSourcesAndImages(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        shared_citation = "Smith, J. 2025. Ancient Workshops."
        xlsx_bytes = _build_xlsx_bytes(
            BASE_HEADERS,
            [
                [
                    "Terracotta Lamp",
                    "Terracotta",
                    "c. 150 CE",
                    100,
                    200,
                    "BULK-101",
                    None,
                    None,
                    None,
                    None,
                    None,
                    "No",
                    "https://images.metmuseum.org/CRDImages/gr/original/a.jpg; https://images.metmuseum.org/CRDImages/gr/original/b.jpg",
                    shared_citation,
                    "Photograph",
                    "Front; Back",
                    "ID-1; ID-2",
                ],
                [
                    "Bronze Chisel",
                    "Bronze",
                    "0–50 CE",
                    0,
                    50,
                    "BULK-102",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    "https://media.britishmuseum.org/media/Repository/Documents/c.jpg",
                    shared_citation,
                    None,
                    None,
                    None,
                ],
            ],
        )

        # Act
        with patch(
            "src.services.bulk_import_service.download_and_store_image",
            side_effect=lambda url, **kwargs: f"/api/images/cached_{url.rsplit('/', 1)[-1]}",
        ) as mock_store:
            res = client.post(
                "/objects/bulk-import",
                data={"dry_run": "false"},
                files={"file": ("import.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )

        # Assert
        assert res.status_code == 200
        payload = res.json()
        assert payload["dry_run"] is False
        assert payload["objects_count"] == 2
        assert payload["created_count"] == 2
        assert len(payload["created_ids"]) == 2
        assert payload["failed"] == []
        assert mock_store.call_count == 3

        db = TestingSessionLocal()
        try:
            obj1 = db.query(Object).filter(Object.inventory_number == "BULK-101").first()
            obj2 = db.query(Object).filter(Object.inventory_number == "BULK-102").first()
            assert obj1 is not None and obj1.review_status == "pending"
            assert obj2 is not None and obj2.review_status == "pending"
            assert obj2.date_start == 0
            assert len(obj1.images) == 2
            assert {img.view_type for img in obj1.images} == {"Front", "Back"}
            assert obj1.images[0].source_id == obj2.images[0].source_id
            assert db.query(Source).filter(Source.citation_text == shared_citation).count() == 1
        finally:
            db.close()

    def test_bulkImport_headerHintsAndZeroCeBce_normalizesCorrectly(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        headers = [
            "Object Type* (e.g. Ring)",
            "Display Date* (text)",
            "Start Date Range* (negative for BC)",
            "End Date Range* (year)",
            "Height (cm)",
            "Extra Unmapped Column",
        ]
        xlsx_bytes = _build_xlsx_bytes(
            headers,
            [["Gold Ring", "50 BCE – 0 CE", -50, 0, "12,5", "ignored"]],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("hints.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        payload = res.json()
        assert payload["errors"] == []
        assert any("Unrecognized column(s) ignored" in w["message"] for w in payload["warnings"])
        assert payload["preview"][0]["date_start"] == -50
        assert payload["preview"][0]["date_end"] == 0


class TestBulkImportEdge:
    """Edge and boundary condition tests."""

    def test_bulkImport_emptyRowsIgnoredAndBoundaryLatLon_accepted(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        xlsx_bytes = _build_xlsx_bytes(
            BASE_HEADERS,
            [
                [None] * len(BASE_HEADERS),
                ["Boundary Vase", "Clay", "100 CE", 100, 100, "BND-1", -90, 180, 0, "cm", None, None, None, None, None, None, None],
                ["Boundary Bowl", "Clay", "100 CE", 100, 100, "BND-2", 90, -180, 0, "cm", None, None, None, None, None, None, None],
            ],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("bounds.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        payload = res.json()
        assert payload["objects_count"] == 2
        assert payload["errors"] == []

    def test_bulkImport_maxImportRowsBoundary_acceptsAtLimitRejectsAbove(self, client, monkeypatch):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        monkeypatch.setattr(bulk_import_service, "MAX_IMPORT_ROWS", 2)
        headers = ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*"]
        at_limit = _build_xlsx_bytes(headers, [["A", "100 CE", 100, 100], ["B", "100 CE", 100, 100]])
        over_limit = _build_xlsx_bytes(
            headers,
            [["A", "100 CE", 100, 100], ["B", "100 CE", 100, 100], ["C", "100 CE", 100, 100]],
        )

        # Act
        res_ok = client.post("/objects/bulk-import", data={"dry_run": "true"}, files={"file": ("ok.xlsx", at_limit, "application/octet-stream")})
        res_over = client.post("/objects/bulk-import", data={"dry_run": "true"}, files={"file": ("over.xlsx", over_limit, "application/octet-stream")})

        # Assert
        assert res_ok.status_code == 200
        assert res_over.status_code == 400
        assert "exceeds maximum of 2 rows" in res_over.json()["detail"]

    def test_bulkImport_maxUploadBytesStreamingAbort_returns400(self, client, monkeypatch):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        monkeypatch.setattr(main_module, "MAX_UPLOAD_BYTES", 200)
        xlsx_bytes = _build_xlsx_bytes(
            ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*"],
            [["Pot", "100 CE", 100, 100]],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("large.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 400
        assert "File too large" in res.json()["detail"]

    def test_bulkImport_dbColumnLengthLimits_reportsRowErrors(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        xlsx_bytes = _build_xlsx_bytes(
            BASE_HEADERS,
            [
                [
                    "Pot",
                    "Clay",
                    "100 CE",
                    100,
                    100,
                    "LEN-001",
                    None,
                    None,
                    None,
                    "u" * 21,
                    "w" * 101,
                    None,
                    "https://images.metmuseum.org/CRDImages/gr/original/a.jpg",
                    None,
                    "t" * 51,
                    "Front",
                    None,
                ]
            ],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("lengths.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        messages = [e["message"] for e in res.json()["errors"]]
        assert any("unit exceeds 20 characters" in m for m in messages)
        assert any("weight exceeds 100 characters" in m for m in messages)
        assert any("image type exceeds 50 characters" in m for m in messages)

    def test_bulkImport_duplicateInventoryNumbers_reportsWithActualSheetTitle(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        headers = ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*", "Inventory Number"]
        xlsx_bytes = _build_xlsx_bytes(
            headers,
            [
                ["Lamp 1", "100 CE", 100, 100, "DUP-1"],
                ["Lamp 2", "100 CE", 100, 100, "DUP-1"],
                ["Lamp 3", "100 CE", 100, 100, "EXISTING-001"],
            ],
            sheet_title="Catalog2026",
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("dups.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        errors = res.json()["errors"]
        assert len(errors) == 2
        assert all(e["sheet"] == "Catalog2026" for e in errors)
        assert any("row 2" in e["message"] for e in errors)
        assert any("already exists in the database" in e["message"] for e in errors)

    def test_bulkImport_perImageMetadataMismatch_reportsRowError(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        headers = ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*", "Image URL", "Image Type"]
        xlsx_bytes = _build_xlsx_bytes(
            headers,
            [
                [
                    "Vase",
                    "100 CE",
                    100,
                    100,
                    "https://images.metmuseum.org/CRDImages/gr/original/a.jpg; https://images.metmuseum.org/CRDImages/gr/original/b.jpg",
                    "Photo; Drawing; Scan",
                ]
            ],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("mismatch.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        assert any("Image Type has 3 values" in e["message"] for e in res.json()["errors"])


class TestBulkImportExtraordinary:
    """Security, auth, malformed payload, SSRF, and mid-run failure tests."""

    def test_bulkImport_unauthenticated_returns401(self, client):
        # Arrange
        xlsx_bytes = _build_xlsx_bytes(["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*"], [["Pot", "100 CE", 100, 100]])

        # Act
        res = client.post("/objects/bulk-import", files={"file": ("a.xlsx", xlsx_bytes, "application/octet-stream")})

        # Assert
        assert res.status_code == 401

    def test_bulkImport_nonAdminViewer_returns403(self, client):
        # Arrange
        _login(client, "bulkViewer", "TestViewerPass!2026")
        xlsx_bytes = _build_xlsx_bytes(["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*"], [["Pot", "100 CE", 100, 100]])

        # Act
        res = client.post("/objects/bulk-import", files={"file": ("a.xlsx", xlsx_bytes, "application/octet-stream")})

        # Assert
        assert res.status_code == 403

    def test_bulkImport_nonXlsxExtensionAndSpoofedMagicBytes_return400(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")

        # Act
        res_csv = client.post("/objects/bulk-import", files={"file": ("data.csv", b"a,b,c", "text/csv")})
        res_spoof = client.post("/objects/bulk-import", files={"file": ("fake.xlsx", b"NOT_A_ZIP_FILE", "application/octet-stream")})

        # Assert
        assert res_csv.status_code == 400
        assert res_spoof.status_code == 400

    def test_bulkImport_corruptZipAndMissingWorkbookXml_return400(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        corrupt_zip = b"PK\x03\x04corrupt_zip_payload"
        zip_without_xl = io.BytesIO()
        with zipfile.ZipFile(zip_without_xl, "w") as zf:
            zf.writestr("hello.txt", "world")

        # Act
        res_corrupt = client.post("/objects/bulk-import", files={"file": ("corrupt.xlsx", corrupt_zip, "application/octet-stream")})
        res_no_xl = client.post("/objects/bulk-import", files={"file": ("notxl.xlsx", zip_without_xl.getvalue(), "application/octet-stream")})

        # Assert
        assert res_corrupt.status_code == 400
        assert res_no_xl.status_code == 400

    def test_bulkImport_zipBombExceedingUncompressedLimit_returns400(self, client, monkeypatch):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        monkeypatch.setattr(bulk_import_service, "MAX_UNCOMPRESSED_ZIP_BYTES", 500)
        xlsx_bytes = _build_xlsx_bytes(
            ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*"],
            [["Pot", "100 CE", 100, 100]],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            files={"file": ("bomb.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 400
        assert "uncompressed size exceeds safety limit" in res.json()["detail"]

    def test_bulkImport_ssrfAndBucketBypassUrls_rejectedWhileValidProxyAllowed(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        headers = ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*", "Image URL"]
        xlsx_bytes = _build_xlsx_bytes(
            headers,
            [
                ["Row 1", "100 CE", 100, 100, "http://images.metmuseum.org/x.jpg"],
                ["Row 2", "100 CE", 100, 100, "https://evil.com/x.jpg"],
                ["Row 3", "100 CE", 100, 100, "http://evil.com/artifacts/x.jpg"],
                ["Row 4", "100 CE", 100, 100, "/api/images/../../etc/passwd"],
                ["Row 5", "100 CE", 100, 100, "/api/images/met_valid.jpg"],
            ],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("ssrf.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        errors = res.json()["errors"]
        error_rows = {e["row"] for e in errors}
        assert error_rows == {2, 3, 4, 5}
        assert 6 not in error_rows

    def test_bulkImport_negativeDimensionsAndInvertedDates_reportsErrors(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        headers = ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*", "Height", "Latitude", "Longitude"]
        xlsx_bytes = _build_xlsx_bytes(
            headers,
            [["Pot", "200–100 CE", 200, 100, -5, 95, -185]],
        )

        # Act
        res = client.post(
            "/objects/bulk-import",
            data={"dry_run": "true"},
            files={"file": ("invalid.xlsx", xlsx_bytes, "application/octet-stream")},
        )

        # Assert
        assert res.status_code == 200
        messages = [e["message"] for e in res.json()["errors"]]
        assert any("height cannot be negative" in m for m in messages)
        assert any("Start Date Range is after End Date Range" in m for m in messages)
        assert any("Latitude must be between -90 and 90" in m for m in messages)
        assert any("Longitude must be between -180 and 180" in m for m in messages)

    def test_bulkImport_midRunDownloadFailureAndExceptionMasking_reportsSafely(self, client):
        # Arrange
        _login(client, "bulkAdmin", "TestAdminPass!2026")
        headers = ["Object Type*", "Display Date*", "Start Date Range*", "End Date Range*", "Inventory Number", "Image URL"]
        xlsx_bytes = _build_xlsx_bytes(
            headers,
            [
                ["Row Good", "100 CE", 100, 100, "MID-1", "https://images.metmuseum.org/CRDImages/gr/original/good.jpg"],
                ["Row Bad Img", "100 CE", 100, 100, "MID-2", "https://images.metmuseum.org/CRDImages/gr/original/bad.jpg"],
                ["Row Crash", "100 CE", 100, 100, "MID-3", "https://images.metmuseum.org/CRDImages/gr/original/crash.jpg"],
            ],
        )

        def fake_store(url, **kwargs):
            if "bad.jpg" in url:
                return None
            return f"/api/images/cached_{url.rsplit('/', 1)[-1]}"

        original_create = bulk_import_service.ObjectService.create_object

        def flaky_create(self, data):
            if data.get("inventory_number") == "MID-3":
                raise RuntimeError("INTERNAL_SQL_SECRET_LEAK")
            return original_create(self, data)

        # Act
        with patch("src.services.bulk_import_service.download_and_store_image", side_effect=fake_store), \
             patch.object(bulk_import_service.ObjectService, "create_object", flaky_create):
            res = client.post(
                "/objects/bulk-import",
                data={"dry_run": "false"},
                files={"file": ("midrun.xlsx", xlsx_bytes, "application/octet-stream")},
            )

        # Assert
        assert res.status_code == 200
        payload = res.json()
        assert payload["created_count"] == 1
        assert len(payload["failed"]) == 2
        assert payload["failed"][0]["row"] == 3
        assert "Could not download image" in payload["failed"][0]["message"]
        assert payload["failed"][1]["row"] == 4
        assert payload["failed"][1]["message"] == "Failed to import row due to an internal error."
        assert "INTERNAL_SQL_SECRET_LEAK" not in payload["failed"][1]["message"]
