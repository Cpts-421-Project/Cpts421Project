"""
Tests for admin predefined museum discovery & duplicate-safe import pipeline.
Covers Normal, Edge, and Extraordinary cases following AAA pattern with mocked HTTP & S3.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-12345678901234567890")
os.environ.setdefault("MINIO_ENDPOINT", "http://localhost:9000")
os.environ.setdefault("MINIO_ACCESS_KEY", "minioadmin")
os.environ.setdefault("MINIO_SECRET_KEY", "minioadmin")
os.environ.setdefault("MINIO_BUCKET_NAME", "artifacts")

import json
import threading
from unittest.mock import MagicMock, patch
import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.main import app, _rate_limit_store
from src.database import get_db
from src.models import Base, Object, Image, Source, Tag, User
from src.bot_defense import reset_bot_defense_state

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
    """Create isolated schema, seed admin user and existing objects for dedup testing."""
    reset_bot_defense_state()
    _rate_limit_store.clear()
    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()
    try:
        existing_met = Object(
            object_type="Terracotta oil lamp",
            present_location="The Metropolitan Museum of Art, New York",
            findspot="Cyprus",
            date_display="c. 200 CE",
            date_start=200,
            date_end=200,
            inventory_number="241792",
            external_url="https://www.metmuseum.org/art/collection/search/241792",
            review_status="accepted",
        )
        existing_cma = Object(
            object_type="Ribbed Glass Bowl",
            present_location="The Cleveland Museum of Art, Cleveland",
            date_display="1–100 CE",
            date_start=1,
            date_end=100,
            inventory_number="2009.474",
            external_url="https://clevelandart.org/art/2009.474",
            review_status="accepted",
        )
        existing_bm = Object(
            object_type="Gold-Glass Medallion",
            present_location="The British Museum, London",
            date_display="4th century CE",
            date_start=301,
            date_end=400,
            inventory_number="1958,1202.1",
            external_url="https://www.britishmuseum.org/collection/object/G_1958-1202-1",
            review_status="accepted",
        )
        db.add_all([existing_met, existing_cma, existing_bm])

        import bcrypt
        hashed_pw = bcrypt.hashpw("TestAdminPass!2026".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        admin = User(
            email="asaf.kedar1@gmail.com",
            username="asafKedar",
            password_hash=hashed_pw,
            is_admin=True,
        )
        db.add(admin)
        db.commit()
    finally:
        db.close()

    yield

    Base.metadata.drop_all(bind=test_engine)
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


def _login_admin(client: TestClient) -> None:
    res = client.post("/auth/login", json={"username": "asafKedar", "password": "TestAdminPass!2026"})
    assert res.status_code == 200


def _mock_response(payload: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


class TestDiscoveryAuthAndCatalog:
    """Normal and authorization checks for /admin/discovery/* endpoints."""

    def test_discoveryEndpoints_unauthenticated_return401(self, client):
        # Act & Assert
        assert client.get("/admin/discovery/museums").status_code == 401
        assert client.post("/admin/discovery/search", json={
            "museums": ["met"], "keywords": ["glass"], "date_start": 0, "date_end": 899, "limit_per_museum": 5
        }).status_code == 401
        assert client.post("/admin/discovery/import", json={"candidates": []}).status_code in (401, 422)

    def test_listMuseums_authenticatedAdmin_returnsAllPredefinedMuseums(self, client):
        # Arrange
        _login_admin(client)

        # Act
        res = client.get("/admin/discovery/museums")

        # Assert
        assert res.status_code == 200
        museums = res.json()
        assert [m["id"] for m in museums] == [
            "met",
            "cma",
            "aic",
            "vam",
            "bm",
            "mann",
            "vatican",
            "louvre",
            "ashmolean",
            "capitoline",
            "edh",
            "arachne",
        ]
        bm_entry = next(m for m in museums if m["id"] == "bm")
        assert bm_entry["name"] == "The British Museum"
        assert bm_entry["present_location"] == "The British Museum, London"
        edh_entry = next(m for m in museums if m["id"] == "edh")
        assert edh_entry["name"] == "Epigraphic Database Heidelberg"
        arachne_entry = next(m for m in museums if m["id"] == "arachne")
        assert arachne_entry["name"] == "iDAI.objects Arachne"
        for m in museums:
            assert m["default_date_start"] == 0
            assert m["default_date_end"] == 899
            assert len(m["default_keywords"]) >= 1


class TestMuseumAdaptersAndFullFields:
    """Verify full 2_excel field mapping & deduplication across all 5 museum adapters."""

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_search_allFiveMuseums_extractsFullMetadataAndSkipsDuplicates(self, mock_get, mock_post, client):
        # Arrange
        _login_admin(client)

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "collectionapi.metmuseum.org/public/collection/v1.1/search" in url:
                # 241792 already exists in DB (should be skipped before detail fetch!)
                return _mock_response({"total": 2, "objectIDs": [241792, 555001]})
            if url.endswith("/objects/555001"):
                return _mock_response({
                    "objectID": 555001,
                    "isPublicDomain": True,
                    "accessionNumber": "17.194.100",
                    "title": "Gold-Glass Roundel Fragment",
                    "objectName": "Roundel",
                    "medium": "Glass, gold leaf",
                    "dimensions": "Diam. 9.5 cm",
                    "measurements": [{"elementMeasurements": {"Height": 1.2, "Diameter": 9.5, "Weight": 0.38}}],
                    "objectDate": "4th century CE",
                    "objectBeginDate": 300,
                    "objectEndDate": 399,
                    "culture": "Roman",
                    "period": "Late Imperial",
                    "excavation": "Catacombs",
                    "city": "Rome",
                    "country": "Italy",
                    "department": "Medieval Art",
                    "repository": "The Metropolitan Museum of Art, New York",
                    "creditLine": "Gift of J. P. Morgan, 1917",
                    "objectURL": "https://www.metmuseum.org/art/collection/search/555001",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/md/original/DP123.jpg",
                    "additionalImages": ["https://images.metmuseum.org/CRDImages/md/original/DP124.jpg"],
                    "tags": [{"term": "Craftworkers"}],
                })
            if "openaccess-api.clevelandart.org" in url:
                return _mock_response({
                    "data": [
                        # Duplicate by accession_number 2009.474 -> skipped
                        {
                            "id": 167883,
                            "accession_number": "2009.474",
                            "title": "Ribbed Glass Bowl",
                            "creation_date": "1–100 CE",
                            "creation_date_earliest": 1,
                            "creation_date_latest": 100,
                            "url": "https://clevelandart.org/art/2009.474",
                            "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/2009.474/web.jpg"}},
                        },
                        # New CMA record
                        {
                            "id": 199001,
                            "accession_number": "1985.12",
                            "title": "Blown Glass Unguentarium",
                            "type": "Vessel",
                            "technique": "Free-blown glass",
                            "culture": ["Roman, Syria"],
                            "find_spot": "Syria",
                            "creation_date": "2nd–3rd century CE",
                            "creation_date_earliest": 100,
                            "creation_date_latest": 299,
                            "measurements": "H. 12.0 cm",
                            "dimensions": {"overall": {"height": 0.12, "width": 0.045}},
                            "inscriptions": [{"inscription": "EUTYCHES"}],
                            "citations": [{"citation": "CMA Bulletin 1986, p. 14"}],
                            "description": "<p>Tall blown glass flask.</p>",
                            "collection": "GR - Roman",
                            "url": "https://clevelandart.org/art/1985.12",
                            "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/1985.12/web.jpg"}},
                            "alternate_images": [],
                        },
                    ]
                })
            if "api.vam.ac.uk/v2/objects/search" in url:
                return _mock_response({"records": [{"systemNumber": "O5328", "accessionNumber": "C.58-1963"}]})
            if "api.vam.ac.uk/v2/museumobject/O5328" in url:
                return _mock_response({
                    "record": {
                        "systemNumber": "O5328",
                        "accessionNumber": "C.58-1963",
                        "objectType": "Bowl",
                        "titles": [{"title": "Facet-cut Glass Cup"}],
                        "materialsAndTechniques": "Cut glass",
                        "summaryDescription": "<p>Sasanian wheel-cut glass vessel.</p>",
                        "dimensions": [{"dimension": "Height", "value": "8.2", "unit": "cm"}],
                        "productionDates": [{"date": {"text": "6th–7th century CE", "earliest": "0500-01-01", "latest": "0700-12-31"}, "association": {"text": "made"}}],
                        "placesOfOrigin": [{"place": {"text": "Iran"}, "association": {"text": "made"}}],
                        "marksAndInscriptions": [],
                        "bibliographicReferences": [{"free": "Erdmann 1961, p. 33"}],
                        "collectionCode": "ME",
                        "images": ["2006AF6997"],
                        "categories": [{"text": "Glass"}],
                    }
                })
            if "www.wikidata.org/w/api.php" in url:
                if params.get("list") == "search":
                    assert "haswbstatement:P195=Q6373|P276=Q6373" in params.get("srsearch", "")
                    return _mock_response({
                        "query": {
                            "search": [
                                {"title": "Q900001"},  # Duplicate inv 1958,1202.1
                                {"title": "Q2457011"},  # New BM artifact
                            ]
                        }
                    })
                if params.get("action") == "wbgetentities" and "claims" in params.get("props", ""):
                    return _mock_response({
                        "entities": {
                            "Q900001": {
                                "id": "Q900001",
                                "labels": {"en": {"value": "Gold-Glass Medallion"}},
                                "claims": {
                                    "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q3305213"}}}}],
                                    "P217": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "1958,1202.1"}}}],
                                    "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0400-01-01T00:00:00Z", "precision": 7}}}}],
                                    "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Gold_glass_bm.jpg"}}}],
                                },
                            },
                            "Q2457011": {
                                "id": "Q2457011",
                                "labels": {"en": {"value": "Vindolanda Copper-Alloy Stylus"}},
                                "descriptions": {"en": {"value": "Roman writing stylus found at Vindolanda"}},
                                "claims": {
                                    "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q220659"}}}}],
                                    "P186": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q39782"}}}}],
                                    "P189": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q1775225"}}}}],
                                    "P1071": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q1747689"}}}}],
                                    "P2596": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q1747689"}}}}],
                                    "P2348": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q1747689"}}}}],
                                    "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0200-01-01T00:00:00Z", "precision": 7}}}}],
                                    "P217": [{
                                        "rank": "normal",
                                        "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "1986,1001.15"}},
                                        "qualifiers": {"P195": [{"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q6373"}}}]},
                                    }],
                                    "P2048": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "quantity", "value": {"amount": "+125", "unit": "http://www.wikidata.org/entity/Q174789"}}}}],
                                    "P2049": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "quantity", "value": {"amount": "+0.8", "unit": "http://www.wikidata.org/entity/Q174728"}}}}],
                                    "P2067": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "quantity", "value": {"amount": "+18.5", "unit": "http://www.wikidata.org/entity/Q41803"}}}}],
                                    "P1684": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "monolingualtext", "value": {"text": "ME FECIT", "language": "la"}}}}],
                                    "P1343": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q110001"}}}}],
                                    "P625": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "globecoordinate", "value": {"latitude": 54.9912, "longitude": -2.3607}}}}],
                                    "P973": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "https://www.britishmuseum.org/collection/object/H_1986-1001-15"}}}],
                                    "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Vindolanda_stylus_BM.jpg"}}}],
                                },
                            },
                        }
                    })
                if params.get("action") == "wbgetentities":
                    return _mock_response({
                        "entities": {
                            "Q220659": {"id": "Q220659", "labels": {"en": {"value": "archaeological artifact"}}},
                            "Q39782": {"id": "Q39782", "labels": {"en": {"value": "bronze"}}},
                            "Q1775225": {"id": "Q1775225", "labels": {"en": {"value": "Vindolanda"}}},
                            "Q1747689": {"id": "Q1747689", "labels": {"en": {"value": "Ancient Rome"}}},
                            "Q110001": {"id": "Q110001", "labels": {"en": {"value": "Britannia Roman Catalogue 1990"}}},
                            "Q3305213": {"id": "Q3305213", "labels": {"en": {"value": "medallion"}}},
                        }
                    })
            if "commons.wikimedia.org/w/api.php" in url:
                return _mock_response({
                    "query": {
                        "normalized": [
                            {"from": "File:Vindolanda_stylus_BM.jpg", "to": "File:Vindolanda stylus BM.jpg"},
                        ],
                        "pages": {
                            "101": {
                                "title": "File:Vindolanda stylus BM.jpg",
                                "imageinfo": [{
                                    "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Vindolanda_stylus_BM.jpg",
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Vindolanda_stylus_BM.jpg/1000px-Vindolanda_stylus_BM.jpg",
                                    "extmetadata": {
                                        "ImageDescription": {"value": "<p>Iron and bronze writing stylus from Vindolanda.</p>"},
                                    },
                                }],
                            }
                        },
                    }
                })
            raise AssertionError(f"Unexpected GET URL: {url}")

        def fake_post(url, json=None, headers=None, timeout=10):
            assert "api.artic.edu/api/v1/artworks/search" in url
            return _mock_response({
                "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
                "data": [{
                    "id": 61600,
                    "title": "Roman Glass Beaker",
                    "artwork_type_title": "Vessel",
                    "medium_display": "Mold-blown glass",
                    "dimensions": "10.5 × 8.0 cm",
                    "dimensions_detail": [{"height": 10.5, "width": 8.0, "depth": None}],
                    "date_display": "1st century CE",
                    "date_start": 1,
                    "date_end": 100,
                    "place_of_origin": "Rome",
                    "main_reference_number": "1981.11",
                    "description": "<p>Mold-blown <strong>Roman</strong> beaker.</p>",
                    "inscriptions": "<p>ENNIOS</p>",
                    "publication_history": "AIC Annual Report 1981.",
                    "image_id": "aee665f2-bb63-2a25-832e-260b73c278a8",
                    "alt_image_ids": [],
                    "term_titles": ["glassware", "Roman"],
                    "style_title": "Early Imperial",
                    "is_public_domain": True,
                }],
            })

        mock_get.side_effect = fake_get
        mock_post.side_effect = fake_post

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["met", "cma", "aic", "vam", "bm"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })

        # Assert
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 5
        assert data["total_duplicates_skipped"] == 3  # 241792 + 2009.474 + 1958,1202.1

        by_museum = {c["museum_id"]: c for c in data["candidates"]}
        assert set(by_museum.keys()) == {"met", "cma", "aic", "vam", "bm"}

        # Met assertions
        met = by_museum["met"]
        assert met["completeness"] == "Fragmentary"
        assert met["weight"] == "0.38 kg"
        assert met["height"] == 1.2
        assert met["width"] == 9.5
        assert len(met["images"]) == 2
        assert met["latitude"] is not None

        # CMA meters -> cm conversion & inscriptions
        cma = by_museum["cma"]
        assert cma["height"] == 12.0
        assert cma["width"] == 4.5
        assert cma["inscription_present"] is True
        assert cma["inscription_1"] == "EUTYCHES"
        assert "CMA Bulletin 1986" in cma["publications"]

        # AIC HTML stripping & IIIF URL
        aic = by_museum["aic"]
        assert "<p>" not in aic["description"]
        assert "Mold-blown Roman beaker." in aic["description"]
        assert aic["inscription_1"] == "ENNIOS"
        assert aic["images"][0]["file_url"] == "https://www.artic.edu/iiif/2/aee665f2-bb63-2a25-832e-260b73c278a8/full/843,/0/default.jpg"

        # V&A Framemark IIIF URL & publications
        vam = by_museum["vam"]
        assert vam["height"] == 8.2
        assert vam["publications"] == "Erdmann 1961, p. 33"
        assert vam["images"][0]["file_url"] == "https://framemark.vam.ac.uk/collections/2006AF6997/full/!800,800/0/default.jpg"

        # British Museum (Wikidata + Wikimedia Commons) assertions
        bm = by_museum["bm"]
        assert bm["inventory_number"] == "1986,1001.15"
        assert bm["present_location"] == "The British Museum, London"
        assert bm["date_display"] == "2nd century CE"
        assert bm["date_start"] == 101
        assert bm["date_end"] == 200
        assert bm["material"] == "bronze"
        assert bm["findspot"] == "Vindolanda"
        assert bm["height"] == 12.5
        assert bm["width"] == 0.8
        assert bm["weight"] == "18.5 g"
        assert bm["inscription_present"] is True
        assert bm["inscription_1"] == "ME FECIT"
        assert bm["publications"] == "Britannia Roman Catalogue 1990"
        assert bm["latitude"] == 54.9912
        assert bm["longitude"] == -2.3607
        assert bm["external_url"] == "https://www.britishmuseum.org/collection/object/H_1986-1001-15"
        assert bm["images"][0]["file_url"] == "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Vindolanda_stylus_BM.jpg/1000px-Vindolanda_stylus_BM.jpg"
        assert bm["images"][0]["source_identifier"] == "BM Q2457011 / File:Vindolanda_stylus_BM.jpg"
        assert "Iron and bronze writing stylus from Vindolanda." in bm["description"]

    @patch("src.services.museum_discovery_service.requests.get")
    def test_search_withinBatchCrossKeywordDuplicate_isDeduplicated(self, mock_get, client):
        # Arrange: same CMA record returned for two different keywords
        _login_admin(client)
        mock_get.return_value = _mock_response({
            "data": [{
                "id": 200010,
                "accession_number": "1990.5",
                "title": "Roman Glass Jar",
                "creation_date": "200 CE",
                "creation_date_earliest": 200,
                "creation_date_latest": 200,
                "url": "https://clevelandart.org/art/1990.5",
                "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/1990.5/web.jpg"}},
            }]
        })

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": ["glass", "roman"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 10,
        })

        # Assert: appears once, second keyword hit skipped
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 1
        assert data["total_duplicates_skipped"] == 1


class TestDiscoveryEdgeAndExtraordinaryCases:
    """Edge, partial failure, validation, SSRF, and duplicate-safe import tests."""

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_search_partialMuseumTimeoutAndMet404_handlesGracefully(self, mock_get, mock_post, client):
        # Arrange: Met returns a 404 object ID; CMA times out; AIC succeeds
        _login_admin(client)

        def fake_get(url, params=None, headers=None, timeout=10):
            if "metmuseum.org/public/collection/v1.1/search" in url:
                return _mock_response({"objectIDs": [99999999]})
            if "metmuseum.org/public/collection/v1/objects/99999999" in url:
                return _mock_response({}, status_code=404)
            if "clevelandart.org" in url:
                raise requests.Timeout("CMA timed out")
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = fake_get
        mock_post.return_value = _mock_response({
            "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
            "data": [{
                "id": 777,
                "title": "Byzantine Lamp",
                "date_display": "500 CE",
                "date_start": 500,
                "date_end": 500,
                "main_reference_number": "1950.77",
                "image_id": "img-777",
                "is_public_domain": True,
            }],
        })

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["met", "cma", "aic"],
            "keywords": ["lamp"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })

        # Assert
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 1
        reports = {r["museum_id"]: r for r in data["museum_reports"]}
        assert reports["met"]["error"] is None
        assert "CMA timed out" in reports["cma"]["error"]
        assert reports["aic"]["new_count"] == 1

    def test_search_invalidInputs_return422(self, client):
        # Arrange
        _login_admin(client)

        # Act & Assert: inverted date range, empty keywords, invalid museum
        assert client.post("/admin/discovery/search", json={
            "museums": ["met"], "keywords": ["glass"], "date_start": 900, "date_end": 100
        }).status_code == 422
        assert client.post("/admin/discovery/search", json={
            "museums": ["met"], "keywords": ["   "], "date_start": 0, "date_end": 899
        }).status_code == 422
        assert client.post("/admin/discovery/search", json={
            "museums": ["louvre_invalid"], "keywords": ["glass"], "date_start": 0, "date_end": 899
        }).status_code == 422

    @patch("src.services.museum_discovery_service.download_and_store_image")
    def test_import_stagesPendingObjectsCachesImagesAndPreventsReimport(self, mock_store, client):
        # Arrange
        _login_admin(client)
        mock_store.return_value = "/api/images/cma_1985_12.jpg"

        candidate_payload = {
            "museum_id": "cma",
            "museum_name": "Cleveland Museum of Art",
            "source_record_id": "199001",
            "object_type": "Blown Glass Unguentarium",
            "material": "Free-blown glass",
            "findspot": "Syria",
            "production_location": "Roman, Syria",
            "present_location": "The Cleveland Museum of Art, Cleveland",
            "latitude": 34.8021,
            "longitude": 38.9968,
            "inventory_number": "1985.12",
            "description": "Tall blown glass flask.",
            "date_display": "2nd–3rd century CE",
            "date_start": 100,
            "date_end": 299,
            "height": 12.0,
            "width": 4.5,
            "unit": "cm",
            "inscription_present": True,
            "inscription_1": "EUTYCHES",
            "publications": "CMA Bulletin 1986",
            "external_url": "https://clevelandart.org/art/1985.12",
            "review_status": "accepted",  # Must be ignored; always staged as pending
            "tags": ["Roman", "Glass"],
            "images": [{
                "file_url": "https://openaccess-cdn.clevelandart.org/1985.12/web.jpg",
                "image_type": "Colour photo",
                "view_type": "Front",
                "image_sequence": 1,
                "source_identifier": "CMA 1985.12",
                "source_citation": "The Cleveland Museum of Art. 1985.12.",
            }],
        }

        # Act 1: First import succeeds with review_status="pending"
        res1 = client.post("/admin/discovery/import", json={"candidates": [candidate_payload]})
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["imported_count"] == 1
        assert d1["duplicates_skipped"] == 0
        assert d1["imported_objects"][0]["review_status"] == "pending"

        obj_id = d1["imported_objects"][0]["id"]
        detail = client.get(f"/objects/{obj_id}").json()
        assert detail["review_status"] == "pending"
        assert detail["images"][0]["file_url"] == "/api/images/cma_1985_12.jpg"
        assert detail["tags"] == ["Glass", "Roman"]

        # Act 2: Re-import of same candidate is skipped as duplicate
        res2 = client.post("/admin/discovery/import", json={"candidates": [candidate_payload]})
        assert res2.status_code == 200
        d2 = res2.json()
        assert d2["imported_count"] == 0
        assert d2["duplicates_skipped"] == 1
        assert d2["skipped_inventory_numbers"] == ["1985.12"]

    def test_import_ssrfDisallowedImageUrl_returns422(self, client):
        # Arrange
        _login_admin(client)

        # Act
        res = client.post("/admin/discovery/import", json={
            "candidates": [{
                "museum_id": "cma",
                "museum_name": "Cleveland Museum of Art",
                "source_record_id": "99",
                "object_type": "Bowl",
                "date_display": "100 CE",
                "date_start": 100,
                "date_end": 100,
                "images": [{
                    "file_url": "http://169.254.169.254/latest/meta-data/",
                    "image_sequence": 1,
                }],
            }]
        })

        # Assert
        assert res.status_code == 422


class TestPersistentDiscoveryKeywords:
    """Normal, Edge, and Extraordinary tests for persistent /admin/discovery/keywords."""

    def test_keywords_unauthenticated_return401(self, client):
        # Act & Assert
        assert client.get("/admin/discovery/keywords").status_code == 401
        assert client.post("/admin/discovery/keywords", json={"keyword": "gold-glass"}).status_code == 401
        assert client.delete("/admin/discovery/keywords", params={"keyword": "gold-glass"}).status_code == 401

    @patch("src.services.museum_discovery_service.requests.get")
    def test_keywords_addPersistsAcrossMuseumsListAndSearchAndDeleteRemoves(self, mock_get, client):
        # Arrange
        _login_admin(client)
        mock_get.return_value = _mock_response({"data": []})

        # Act 1 (Normal): Explicitly add a keyword
        add_res = client.post("/admin/discovery/keywords", json={"keyword": "  gold-glass  "})
        assert add_res.status_code == 200
        add_data = add_res.json()
        assert add_data["keyword"] == "gold-glass"
        assert add_data["created"] is True
        assert "gold-glass" in add_data["keywords"]

        # Assert 1: Saved keyword appears in both /keywords and /museums default_keywords
        assert "gold-glass" in client.get("/admin/discovery/keywords").json()
        museums = client.get("/admin/discovery/museums").json()
        assert all("gold-glass" in m["default_keywords"] for m in museums)

        # Act 2 (Edge): Re-adding case-insensitively does not duplicate
        dup_res = client.post("/admin/discovery/keywords", json={"keyword": "  GOLD-GLASS  "})
        assert dup_res.status_code == 200
        assert dup_res.json()["created"] is False
        assert sum(1 for k in dup_res.json()["keywords"] if k.lower() == "gold-glass") == 1

        # Act 3 (Normal): Implicit persistence when running a search with a new keyword
        search_res = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": ["mosaic", "gold-glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })
        assert search_res.status_code == 200
        assert "mosaic" in client.get("/admin/discovery/keywords").json()

        # Act 4 (Normal): Removing a keyword persists removal (HTTP 204)
        del_res = client.delete("/admin/discovery/keywords", params={"keyword": "gold-glass"})
        assert del_res.status_code == 204
        assert "gold-glass" not in client.get("/admin/discovery/keywords").json()
        assert "mosaic" in client.get("/admin/discovery/keywords").json()

    def test_keywords_extraordinaryBlankAndTooLongAndMaxCap_rejected(self, client, monkeypatch):
        # Arrange
        _login_admin(client)
        from src.services import museum_discovery_service

        # Act & Assert: blank, control chars, >80 chars -> 422
        assert client.post("/admin/discovery/keywords", json={"keyword": "   "}).status_code == 422
        assert client.post("/admin/discovery/keywords", json={"keyword": "bad\x00kw"}).status_code == 422
        assert client.post("/admin/discovery/keywords", json={"keyword": "x" * 81}).status_code == 422

        # Act & Assert: exceeding MAX_SAVED_KEYWORDS -> 400 ValidationError
        cap = len(museum_discovery_service.DEFAULT_KEYWORDS)
        monkeypatch.setattr(museum_discovery_service, "MAX_SAVED_KEYWORDS", cap)
        cap_res = client.post("/admin/discovery/keywords", json={"keyword": "mosaic"})
        assert cap_res.status_code == 400
        assert f"Maximum of {cap}" in cap_res.json()["detail"]

    @patch("src.services.museum_discovery_service.requests.get")
    def test_keywords_defaultsIncludeAllDatacollectionKeywordsFileTerms(self, mock_get, client):
        # Arrange: authenticate admin and read raw datacollection/keywords file
        _login_admin(client)
        from pathlib import Path
        from src.services import museum_discovery_service

        keywords_file = Path(__file__).resolve().parents[1] / "datacollection" / "keywords"
        raw_lines = keywords_file.read_text(encoding="utf-8").splitlines()
        file_terms = [line.lstrip(",").strip() for line in raw_lines if line.lstrip(",").strip()]
        assert len(file_terms) == 60

        # Act
        saved = client.get("/admin/discovery/keywords").json()
        museums = client.get("/admin/discovery/museums").json()

        # Assert: all 60 file terms + 2 curated extra + 33 expanded defaults = 95 unique terms without leading commas
        assert len(saved) == 95
        assert len({k.lower() for k in saved}) == 95
        assert all(not k.startswith(",") for k in saved)
        saved_lower = {k.lower() for k in saved}
        for term in file_terms:
            assert term.lower() in saved_lower
        assert "glass" in saved_lower
        assert "workshop" in saved_lower
        assert {"dyer", "wet nurse", "forgeron", "sutor", "töpfer"}.issubset(saved_lower)
        assert len(museum_discovery_service.DEFAULT_KEYWORDS) == 95
        assert saved == sorted(saved, key=lambda kw: (kw.lower(), kw))
        assert all(m["default_keywords"] == saved for m in museums)

        # Assert search endpoint accepts all 95 keywords at once without 422
        mock_get.return_value = _mock_response({"data": []})
        search_res = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": saved,
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })
        assert search_res.status_code == 200


class TestDiscoveryProgressStreaming:
    """Normal, Edge, and Extraordinary tests for NDJSON progress streaming (/admin/discovery/search/stream)."""

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_streamSearch_allMuseums_emitsOrderedProgressEventsAndFinalResult(self, mock_get, mock_post, client):
        # Arrange
        _login_admin(client)

        def fake_get(url, params=None, headers=None, timeout=10):
            if "metmuseum.org/public/collection/v1.1/search" in url:
                return _mock_response({"total": 1, "objectIDs": [555001]})
            if url.endswith("/objects/555001"):
                return _mock_response({
                    "objectID": 555001,
                    "isPublicDomain": True,
                    "accessionNumber": "17.194.100",
                    "title": "Gold-Glass Roundel Fragment",
                    "medium": "Glass, gold leaf",
                    "objectDate": "4th century CE",
                    "objectBeginDate": 300,
                    "objectEndDate": 399,
                    "city": "Rome",
                    "country": "Italy",
                    "objectURL": "https://www.metmuseum.org/art/collection/search/555001",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/md/original/DP123.jpg",
                })
            raise AssertionError(f"Unexpected GET URL: {url}")

        mock_get.side_effect = fake_get
        mock_post.return_value = _mock_response({
            "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
            "data": [{
                "id": 61600,
                "title": "Roman Glass Beaker",
                "medium_display": "Mold-blown glass",
                "date_display": "1st century CE",
                "date_start": 1,
                "date_end": 100,
                "place_of_origin": "Rome",
                "main_reference_number": "1981.11",
                "image_id": "aee665f2-bb63-2a25-832e-260b73c278a8",
                "is_public_domain": True,
            }],
        })

        # Act
        with client.stream("POST", "/admin/discovery/search/stream", json={
            "museums": ["met", "aic"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        }) as res:
            assert res.status_code == 200
            assert "application/x-ndjson" in res.headers["content-type"]
            assert res.headers.get("x-accel-buffering") == "no"
            assert res.headers.get("cache-control") == "no-cache"
            events = [json.loads(line) for line in res.iter_lines() if line]

        # Assert ordered event lifecycle and final payload
        event_types = [e["type"] for e in events]
        assert event_types[0] == "search_started"
        assert event_types[-1] == "complete"
        assert events[0]["total_museums"] == 2
        assert events[0]["total_keywords"] == 1
        assert "museum_started" in event_types
        assert "keyword_searching" in event_types
        assert "detail_fetching" in event_types
        assert event_types.count("candidate_found") == 2
        assert event_types.count("museum_completed") == 2

        detail_evt = next(e for e in events if e["type"] == "detail_fetching")
        assert detail_evt["museum_id"] == "met"
        assert detail_evt["detail_index"] == 1
        assert detail_evt["detail_total"] == 1

        complete_evt = events[-1]
        assert complete_evt["total_new"] == 2
        assert len(complete_evt["result"]["candidates"]) == 2
        assert len(complete_evt["result"]["museum_reports"]) == 2

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_streamSearch_partialMuseumTimeoutAndCancellation_handledCleanly(self, mock_get, mock_post, client):
        # Arrange: CMA times out while AIC succeeds
        _login_admin(client)
        mock_get.side_effect = requests.Timeout("CMA timed out")
        mock_post.return_value = _mock_response({
            "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
            "data": [{
                "id": 777,
                "title": "Byzantine Lamp",
                "date_display": "500 CE",
                "date_start": 500,
                "date_end": 500,
                "main_reference_number": "1950.77",
                "image_id": "img-777",
                "is_public_domain": True,
            }],
        })

        # Act 1 (Edge): Stream still completes cleanly when one museum fails
        with client.stream("POST", "/admin/discovery/search/stream", json={
            "museums": ["cma", "aic"],
            "keywords": ["lamp"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        }) as res:
            assert res.status_code == 200
            events = [json.loads(line) for line in res.iter_lines() if line]

        completed_by_museum = {
            e["museum_id"]: e for e in events if e["type"] == "museum_completed"
        }
        assert "CMA timed out" in completed_by_museum["cma"]["error"]
        assert completed_by_museum["aic"]["error"] is None
        assert completed_by_museum["aic"]["new_count"] == 1
        assert events[-1]["type"] == "complete"
        assert events[-1]["total_new"] == 1

        # Act 2 (Edge): Pre-cancelled worker stops before making outbound HTTP calls
        mock_get.reset_mock()
        mock_post.reset_mock()
        db = TestingSessionLocal()
        try:
            from src.services.museum_discovery_service import MuseumDiscoveryService
            from src.schemas import DiscoverySearchRequest

            service = MuseumDiscoveryService(db)
            req = DiscoverySearchRequest(
                museums=["cma"],
                keywords=["lamp"],
                date_start=0,
                date_end=899,
                limit_per_museum=5,
            )
            index = service.prepare_discovery(req)
            cancel_event = threading.Event()
            cancel_event.set()
            recorded = []
            MuseumDiscoveryService.discover_with_index(
                req,
                index,
                progress_callback=recorded.append,
                cancel_event=cancel_event,
            )
        finally:
            db.close()

        mock_get.assert_not_called()
        assert [e["type"] for e in recorded] == ["search_started"]

    def test_streamSearch_unauthenticatedAndInvalidPayloads_rejectedBeforeStreaming(self, client):
        # Act & Assert: 401 when unauthenticated
        assert client.post("/admin/discovery/search/stream", json={
            "museums": ["met"], "keywords": ["glass"], "date_start": 0, "date_end": 899
        }).status_code == 401

        # Authenticate then verify 422 validation errors
        _login_admin(client)
        assert client.post("/admin/discovery/search/stream", json={
            "museums": ["met"], "keywords": ["glass"], "date_start": 900, "date_end": 100
        }).status_code == 422
        assert client.post("/admin/discovery/search/stream", json={
            "museums": ["louvre_invalid"], "keywords": ["glass"], "date_start": 0, "date_end": 899
        }).status_code == 422

    def test_streamSearch_unexpectedWorkerException_emitsTerminalErrorEvent(self, client):
        # Arrange
        _login_admin(client)

        with patch(
            "src.services.museum_discovery_service.MuseumDiscoveryService.discover_with_index",
            side_effect=RuntimeError("boom"),
        ):
            # Act
            with client.stream("POST", "/admin/discovery/search/stream", json={
                "museums": ["met"],
                "keywords": ["glass"],
                "date_start": 0,
                "date_end": 899,
                "limit_per_museum": 5,
            }) as res:
                assert res.status_code == 200
                events = [json.loads(line) for line in res.iter_lines() if line]

        # Assert
        assert len(events) == 1
        assert events[0]["type"] == "error"
        assert "boom" in events[0]["message"]


class TestReviewQueueImageFallbackAndRecovery:
    """Tests for discovery import fallback URL preservation and pending queue image recovery."""

    @patch("src.services.museum_discovery_service.download_and_store_image", return_value=None)
    def test_import_whenBucketCachingFails_preservesValidatedUrlsInPendingQueue(self, _mock_store, client):
        # Arrange
        _login_admin(client)
        cma_img = "https://openaccess-cdn.clevelandart.org/1985.12/web.jpg"
        met_img = "https://images.metmuseum.org/CRDImages/md/original/DP123.jpg"

        candidates = [
            {
                "museum_id": "cma",
                "museum_name": "Cleveland Museum of Art",
                "source_record_id": "199001",
                "object_type": "Blown Glass Unguentarium",
                "present_location": "The Cleveland Museum of Art, Cleveland",
                "inventory_number": "1985.12",
                "date_display": "2nd–3rd century CE",
                "date_start": 100,
                "date_end": 299,
                "external_url": "https://clevelandart.org/art/1985.12",
                "images": [{"file_url": cma_img, "image_sequence": 1, "source_identifier": "CMA 1985.12"}],
            },
            {
                "museum_id": "met",
                "museum_name": "The Metropolitan Museum of Art",
                "source_record_id": "555001",
                "object_type": "Gold-Glass Fragment",
                "present_location": "The Metropolitan Museum of Art, New York",
                "inventory_number": "17.194.100",
                "date_display": "4th century CE",
                "date_start": 300,
                "date_end": 399,
                "external_url": "https://www.metmuseum.org/art/collection/search/555001",
                "images": [{"file_url": met_img, "image_sequence": 1, "source_identifier": "Met Object ID 555001"}],
            },
        ]

        # Act
        imp_res = client.post("/admin/discovery/import", json={"candidates": candidates})
        assert imp_res.status_code == 200
        assert imp_res.json()["imported_count"] == 2

        pending_res = client.get("/objects/pending")
        assert pending_res.status_code == 200
        by_inv = {item["inventory_number"]: item for item in pending_res.json()}

        # Assert: neither URL was wiped to "" nor mangled to a non-existent /api/images/met_*.jpg
        assert by_inv["1985.12"]["images"][0]["file_url"] == cma_img
        assert by_inv["17.194.100"]["images"][0]["file_url"] == met_img

    @patch("src.services.museum_discovery_service.requests.get")
    @patch("src.services.museum_discovery_service.download_and_store_image")
    def test_recoverObjectImages_normalPendingVamAndMet_recoversAndCachesOrFallsBack(self, mock_store, mock_get, client):
        # Arrange: seed pending V&A (empty file_url) and pending Met (empty file_url)
        _login_admin(client)
        db = TestingSessionLocal()
        try:
            vam_obj = Object(
                object_type="Facet-cut Glass Cup",
                present_location="Victoria and Albert Museum, London",
                date_display="6th century CE",
                date_start=500,
                date_end=599,
                inventory_number="C.58-1963",
                external_url="https://collections.vam.ac.uk/item/O5328",
                review_status="pending",
            )
            met_obj = Object(
                object_type="Gold-Glass Roundel",
                present_location="The Metropolitan Museum of Art, New York",
                date_display="4th century CE",
                date_start=300,
                date_end=399,
                inventory_number="17.194.100",
                external_url="https://www.metmuseum.org/art/collection/search/555001",
                review_status="pending",
            )
            db.add_all([vam_obj, met_obj])
            db.flush()
            db.add_all([
                Image(
                    object_id=vam_obj.id,
                    image_type="Colour photo",
                    view_type="Front",
                    image_sequence=1,
                    source_identifier="V&A O5328 / 2006AF6997",
                    file_url="",
                ),
                Image(
                    object_id=met_obj.id,
                    image_type="Colour photo",
                    view_type="Front",
                    image_sequence=1,
                    source_identifier="Met Object ID 555001",
                    file_url="",
                ),
            ])
            db.commit()
            vam_id = vam_obj.id
            met_id = met_obj.id
        finally:
            db.close()

        # Act 1: V&A recovers directly from source_identifier; if bucket fails, keeps Framemark HTTPS URL
        mock_store.return_value = None
        vam_res = client.post(f"/objects/{vam_id}/recover-images")
        assert vam_res.status_code == 200
        assert (
            vam_res.json()["images"][0]["file_url"]
            == "https://framemark.vam.ac.uk/collections/2006AF6997/full/!800,800/0/default.jpg"
        )

        # Act 2: Met queries collectionapi and caches to /api/images/... when bucket succeeds
        mock_get.return_value = _mock_response({
            "objectID": 555001,
            "primaryImage": "https://images.metmuseum.org/CRDImages/md/original/DP123.jpg",
        })
        mock_store.return_value = "/api/images/met_17_194_100_abc.jpg"

        met_res = client.post(f"/objects/{met_id}/recover-images")
        assert met_res.status_code == 200
        assert met_res.json()["images"][0]["file_url"] == "/api/images/met_17_194_100_abc.jpg"

    @patch("src.services.museum_discovery_service.requests.get")
    def test_recoverObjectImages_edgeAlreadyHasValidUrl_isIdempotentNoOp(self, mock_get, client):
        # Arrange
        _login_admin(client)
        db = TestingSessionLocal()
        try:
            obj = Object(
                object_type="Already Imaged Lamp",
                date_display="200 CE",
                date_start=200,
                date_end=200,
                inventory_number="OK-1",
                external_url="https://www.metmuseum.org/art/collection/search/555001",
                review_status="pending",
            )
            db.add(obj)
            db.flush()
            db.add(Image(object_id=obj.id, image_sequence=1, file_url="/api/images/existing.jpg"))
            db.commit()
            obj_id = obj.id
        finally:
            db.close()

        # Act
        res = client.post(f"/objects/{obj_id}/recover-images")

        # Assert
        assert res.status_code == 200
        assert res.json()["images"][0]["file_url"] == "/api/images/existing.jpg"
        mock_get.assert_not_called()

    @patch("src.services.museum_discovery_service.requests.get")
    def test_recoverObjectImages_extraordinaryAuthNotFoundAndUpstreamTimeout(self, mock_get, client):
        # Act 1: unauthenticated -> 401
        assert client.post("/objects/1/recover-images").status_code == 401

        # Act 2: authenticated missing object -> 404
        _login_admin(client)
        assert client.post("/objects/999999/recover-images").status_code == 404

        # Act 3: upstream museum timeout degrades gracefully without HTTP 500
        db = TestingSessionLocal()
        try:
            obj = Object(
                object_type="Timeout Test Object",
                date_display="300 CE",
                date_start=300,
                date_end=300,
                inventory_number="TO-1",
                external_url="https://www.metmuseum.org/art/collection/search/555999",
                review_status="pending",
            )
            db.add(obj)
            db.flush()
            db.add(Image(object_id=obj.id, image_sequence=1, source_identifier="Met Object ID 555999", file_url=""))
            db.commit()
            obj_id = obj.id
        finally:
            db.close()

        mock_get.side_effect = requests.Timeout("Met API timeout")
        res = client.post(f"/objects/{obj_id}/recover-images")
        assert res.status_code == 200
        assert res.json()["images"][0]["file_url"] == ""


class TestRejectedPiecesSkippedInFutureSearches:
    """Normal, Edge, and Extraordinary tests verifying rejected artifacts stay skipped."""

    @patch("src.services.museum_discovery_service.download_and_store_image", return_value="/api/images/met_17_194_100.jpg")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_reviewQueueRejection_skipsFutureDiscoverySearchStreamAndImportWithoutDetailFetch(
        self, mock_get, _mock_store, client
    ):
        # Arrange: import a Met candidate (555001) and reject it via Review Queue
        _login_admin(client)
        candidate = {
            "museum_id": "met",
            "museum_name": "The Metropolitan Museum of Art",
            "source_record_id": "555001",
            "object_type": "Gold-Glass Roundel Fragment",
            "present_location": "The Metropolitan Museum of Art, New York",
            "inventory_number": "17.194.100",
            "date_display": "4th century CE",
            "date_start": 300,
            "date_end": 399,
            "external_url": "https://www.metmuseum.org/art/collection/search/555001",
            "images": [{
                "file_url": "https://images.metmuseum.org/CRDImages/md/original/DP123.jpg",
                "image_sequence": 1,
                "source_identifier": "Met Object ID 555001",
            }],
        }
        imp_res = client.post("/admin/discovery/import", json={"candidates": [candidate]})
        assert imp_res.status_code == 200
        obj_id = imp_res.json()["imported_objects"][0]["id"]

        rev_res = client.patch(f"/objects/{obj_id}/review", json={"status": "rejected"})
        assert rev_res.status_code == 200
        assert rev_res.json()["review_status"] == "rejected"

        detail_urls_called = []

        def fake_get(url, params=None, headers=None, timeout=10):
            if "metmuseum.org/public/collection/v1.1/search" in url:
                return _mock_response({"total": 1, "objectIDs": [555001]})
            detail_urls_called.append(url)
            raise AssertionError(f"Detail endpoint should not be fetched for skipped Met ID: {url}")

        mock_get.side_effect = fake_get

        # Act 1: Standard discovery search skips 555001 before any detail GET
        search_res = client.post("/admin/discovery/search", json={
            "museums": ["met"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })
        assert search_res.status_code == 200
        data = search_res.json()
        assert data["total_new"] == 0
        assert data["total_duplicates_skipped"] == 1
        assert data["total_rejected_skipped"] == 1
        assert data["museum_reports"][0]["rejected_skipped"] == 1
        assert detail_urls_called == []

        # Act 2: Streaming search emits rejected_skipped counts cleanly
        with client.stream("POST", "/admin/discovery/search/stream", json={
            "museums": ["met"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        }) as stream_res:
            assert stream_res.status_code == 200
            events = [json.loads(line) for line in stream_res.iter_lines() if line]

        complete_evt = events[-1]
        assert complete_evt["type"] == "complete"
        assert complete_evt["total_rejected_skipped"] == 1
        assert complete_evt["result"]["total_rejected_skipped"] == 1

        # Act 3: Stale import of the rejected candidate is also skipped
        reimport_res = client.post("/admin/discovery/import", json={"candidates": [candidate]})
        assert reimport_res.status_code == 200
        assert reimport_res.json()["imported_count"] == 0
        assert reimport_res.json()["duplicates_skipped"] == 1

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_pruningOverThreeRejected_retainsJustRejectedLowerIdAndSkipsAllFiveForever(
        self, mock_get, mock_post, client
    ):
        # Arrange: seed 5 pending objects in ascending ID order across museums
        from src.models import RejectedArtifact

        _login_admin(client)
        db = TestingSessionLocal()
        try:
            objs = [
                Object(
                    object_type="Met Item 1 (Lowest ID)",
                    present_location="The Metropolitan Museum of Art, New York",
                    date_display="200 CE",
                    date_start=200,
                    date_end=200,
                    inventory_number="MET-LOW-1",
                    external_url="https://www.metmuseum.org/art/collection/search/700001",
                    review_status="pending",
                ),
                Object(
                    object_type="Met Item 2",
                    present_location="The Metropolitan Museum of Art, New York",
                    date_display="250 CE",
                    date_start=250,
                    date_end=250,
                    inventory_number="MET-2",
                    external_url="https://www.metmuseum.org/art/collection/search/700002",
                    review_status="pending",
                ),
                Object(
                    object_type="CMA Item 3",
                    present_location="The Cleveland Museum of Art, Cleveland",
                    date_display="300 CE",
                    date_start=300,
                    date_end=300,
                    inventory_number="CMA-700003",
                    external_url="https://clevelandart.org/art/CMA-700003",
                    review_status="pending",
                ),
                Object(
                    object_type="AIC Item 4",
                    present_location="The Art Institute of Chicago, Chicago",
                    date_display="350 CE",
                    date_start=350,
                    date_end=350,
                    inventory_number="1990.4",
                    external_url="https://www.artic.edu/artworks/700004",
                    review_status="pending",
                ),
                Object(
                    object_type="VAM Item 5",
                    present_location="Victoria and Albert Museum, London",
                    date_display="400 CE",
                    date_start=400,
                    date_end=400,
                    inventory_number="VAM-5",
                    external_url="https://collections.vam.ac.uk/item/O700005",
                    review_status="pending",
                ),
            ]
            db.add_all(objs)
            db.commit()
            ids = [o.id for o in objs]
        finally:
            db.close()

        # Act 1: Reject items 2..5 first, then reject item 1 (lowest ID) LAST
        for oid in [ids[1], ids[2], ids[3], ids[4], ids[0]]:
            res = client.patch(f"/objects/{oid}/review", json={"status": "rejected"})
            assert res.status_code == 200
            assert res.json()["review_status"] == "rejected"

        # Assert: 3 rejected Object rows kept (including lowest ID just rejected!), 5 tombstones saved
        db = TestingSessionLocal()
        try:
            kept_ids = {o.id for o in db.query(Object).filter(Object.review_status == "rejected").all()}
            assert len(kept_ids) == 3
            assert ids[0] in kept_ids  # Just-rejected lower-ID item was NOT immediately deleted
            assert db.query(RejectedArtifact).count() == 5
        finally:
            db.close()

        # Act 2: Future discovery across all 4 museums skips all 5 even after 2 were pruned
        def fake_get(url, params=None, headers=None, timeout=10):
            if "metmuseum.org/public/collection/v1.1/search" in url:
                return _mock_response({"objectIDs": [700001, 700002]})
            if "openaccess-api.clevelandart.org" in url:
                return _mock_response({
                    "data": [{
                        "id": 700003,
                        "accession_number": None,
                        "title": "CMA Item 3",
                        "creation_date": "300 CE",
                        "creation_date_earliest": 300,
                        "creation_date_latest": 300,
                        "url": "https://clevelandart.org/art/CMA-700003",
                        "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/700003/web.jpg"}},
                    }]
                })
            if "api.vam.ac.uk/v2/objects/search" in url:
                return _mock_response({"records": [{"systemNumber": "O700005", "accessionNumber": "VAM-5"}]})
            raise AssertionError(f"Detail endpoint called unexpectedly for rejected ID: {url}")

        mock_get.side_effect = fake_get
        mock_post.return_value = _mock_response({
            "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
            "data": [{
                "id": 700004,
                "title": "AIC Item 4",
                "date_display": "350 CE",
                "date_start": 350,
                "date_end": 350,
                "main_reference_number": "1990.4",
                "image_id": "img-700004",
                "is_public_domain": True,
            }],
        })

        search_res = client.post("/admin/discovery/search", json={
            "museums": ["met", "cma", "aic", "vam"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })
        assert search_res.status_code == 200
        body = search_res.json()
        assert body["total_new"] == 0
        assert body["total_rejected_skipped"] == 5

    @patch("src.services.museum_discovery_service.requests.get")
    def test_directDiscoveryRejectAndUndo204_togglesSearchSkip(self, mock_get, client):
        # Arrange
        _login_admin(client)
        mock_get.return_value = _mock_response({
            "data": [{
                "id": 199001,
                "accession_number": "1985.12",
                "title": "Blown Glass Unguentarium",
                "creation_date": "2nd–3rd century CE",
                "creation_date_earliest": 100,
                "creation_date_latest": 299,
                "url": "https://clevelandart.org/art/1985.12",
                "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/1985.12/web.jpg"}},
            }]
        })

        # Act 1: Reject directly from Discovery results
        rej_res = client.post("/admin/discovery/reject", json={
            "candidates": [{
                "museum_id": "cma",
                "source_record_id": "199001",
                "inventory_number": "1985.12",
                "external_url": "https://clevelandart.org/art/1985.12",
                "object_type": "Blown Glass Unguentarium",
                "present_location": "The Cleveland Museum of Art, Cleveland",
                "date_display": "2nd–3rd century CE",
            }]
        })
        assert rej_res.status_code == 200
        rej_data = rej_res.json()
        assert rej_data["rejected_count"] == 1
        assert rej_data["already_rejected_count"] == 0
        rejected_id = rej_data["rejected_items"][0]["id"]

        # Assert 1: Next search skips rejected CMA record
        search1 = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        }).json()
        assert search1["total_new"] == 0
        assert search1["total_rejected_skipped"] == 1

        # Act 2: Undo direct rejection (HTTP 204 empty body)
        undo_res = client.delete(f"/admin/discovery/rejected/{rejected_id}")
        assert undo_res.status_code == 204
        assert undo_res.content == b""

        # Assert 2: Candidate is discoverable again
        search2 = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        }).json()
        assert search2["total_new"] == 1
        assert search2["total_rejected_skipped"] == 0

    @patch("src.services.museum_discovery_service.requests.get")
    def test_edge_reviewUndoRemovesTombstoneIdempotentRejectPaginationAndPublicExclusion(
        self, mock_get, client
    ):
        # Arrange: seed pending object and test Review Queue reject -> undo -> public exclusion
        from src.models import RejectedArtifact

        _login_admin(client)
        db = TestingSessionLocal()
        try:
            pending_obj = Object(
                object_type="Undoable Glass Cup",
                present_location="The Metropolitan Museum of Art, New York",
                findspot="Rome",
                latitude=41.9,
                longitude=12.5,
                date_display="200 CE",
                date_start=200,
                date_end=200,
                inventory_number="MET-UNDO-1",
                external_url="https://www.metmuseum.org/art/collection/search/888001",
                review_status="pending",
            )
            db.add(pending_obj)
            db.commit()
            obj_id = pending_obj.id
        finally:
            db.close()

        # Reject -> tombstone exists & excluded from public search/map/pending
        assert client.patch(f"/objects/{obj_id}/review", json={"status": "rejected"}).status_code == 200
        assert all(o["id"] != obj_id for o in client.get("/objects/search").json())
        assert all(o["id"] != obj_id for o in client.get("/objects/map").json())
        assert all(o["id"] != obj_id for o in client.get("/objects/pending").json())

        db = TestingSessionLocal()
        try:
            assert db.query(RejectedArtifact).filter(RejectedArtifact.source_record_id == "888001").count() == 1
        finally:
            db.close()

        # Undo in Review Queue -> tombstone removed and back in pending queue
        assert client.patch(f"/objects/{obj_id}/review", json={"status": "pending"}).status_code == 200
        db = TestingSessionLocal()
        try:
            assert db.query(RejectedArtifact).filter(RejectedArtifact.source_record_id == "888001").count() == 0
        finally:
            db.close()
        assert any(o["id"] == obj_id for o in client.get("/objects/pending").json())

        # Duplicate direct reject is idempotent
        dup_payload = {
            "candidates": [{
                "museum_id": "cma",
                "source_record_id": "900001",
                "inventory_number": "1999.1",
                "external_url": "https://clevelandart.org/art/1999.1",
                "object_type": "Rejected CMA Piece",
                "date_display": "100 CE",
            }]
        }
        assert client.post("/admin/discovery/reject", json=dup_payload).json()["rejected_count"] == 1
        dup_res = client.post("/admin/discovery/reject", json=dup_payload).json()
        assert dup_res["rejected_count"] == 0
        assert dup_res["already_rejected_count"] == 1

        # Reject 6 Met IDs and 4 CMA IDs so page 1 is completely rejected -> adapter advances to page 2
        met_reject_payload = {
            "candidates": [
                {"museum_id": "met", "source_record_id": str(oid), "object_type": f"Met Rej {oid}"}
                for oid in range(910001, 910007)
            ]
            + [
                {"museum_id": "cma", "source_record_id": str(cid), "inventory_number": f"CMA-R-{cid}", "object_type": f"CMA Rej {cid}"}
                for cid in range(920001, 920005)
            ]
        }
        assert client.post("/admin/discovery/reject", json=met_reject_payload).status_code == 200

        def paginated_get(url, params=None, headers=None, timeout=10):
            if "metmuseum.org/public/collection/v1.1/search" in url:
                offset = (params or {}).get("offset", 0)
                if offset == 0:
                    return _mock_response({"objectIDs": list(range(910001, 910007))})
                return _mock_response({"objectIDs": [910007]})
            if url.endswith("/objects/910007"):
                return _mock_response({
                    "objectID": 910007,
                    "isPublicDomain": True,
                    "accessionNumber": "99.107",
                    "title": "Fresh Page 2 Met Lamp",
                    "objectDate": "300 CE",
                    "objectBeginDate": 300,
                    "objectEndDate": 300,
                    "objectURL": "https://www.metmuseum.org/art/collection/search/910007",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/md/original/fresh.jpg",
                })
            if "openaccess-api.clevelandart.org" in url:
                skip = (params or {}).get("skip", 0)
                if skip == 0:
                    return _mock_response({
                        "data": [
                            {
                                "id": cid,
                                "accession_number": f"CMA-R-{cid}",
                                "title": f"CMA Rej {cid}",
                                "creation_date": "200 CE",
                                "creation_date_earliest": 200,
                                "creation_date_latest": 200,
                                "images": {"web": {"url": f"https://openaccess-cdn.clevelandart.org/{cid}/web.jpg"}},
                            }
                            for cid in range(920001, 920005)
                        ]
                    })
                return _mock_response({
                    "data": [{
                        "id": 920005,
                        "accession_number": "CMA-FRESH-5",
                        "title": "Fresh Page 2 CMA Bowl",
                        "creation_date": "250 CE",
                        "creation_date_earliest": 250,
                        "creation_date_latest": 250,
                        "url": "https://clevelandart.org/art/CMA-FRESH-5",
                        "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/920005/web.jpg"}},
                    }]
                })
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = paginated_get
        paged_res = client.post("/admin/discovery/search", json={
            "museums": ["met", "cma"],
            "keywords": ["lamp"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 2,
        })
        assert paged_res.status_code == 200
        paged_data = paged_res.json()
        assert paged_data["total_new"] == 2
        assert paged_data["total_rejected_skipped"] == 10
        titles = {c["object_type"] for c in paged_data["candidates"]}
        assert titles == {"Fresh Page 2 Met Lamp", "Fresh Page 2 CMA Bowl"}

    def test_extraordinary_rejectAuthValidationAndNotFoundErrors(self, client):
        # Act 1: Unauthenticated -> 401
        assert client.post("/admin/discovery/reject", json={
            "candidates": [{"museum_id": "met", "source_record_id": "123"}]
        }).status_code == 401
        assert client.delete("/admin/discovery/rejected/1").status_code == 401

        # Act 2: Non-admin -> 403
        import bcrypt

        db = TestingSessionLocal()
        try:
            hashed = bcrypt.hashpw("UserPass!2026".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            db.add(User(email="viewer@example.com", username="viewer", password_hash=hashed, is_admin=False))
            db.commit()
        finally:
            db.close()
        assert client.post("/auth/login", json={"username": "viewer", "password": "UserPass!2026"}).status_code == 200
        assert client.post("/admin/discovery/reject", json={
            "candidates": [{"museum_id": "met", "source_record_id": "123"}]
        }).status_code == 403
        assert client.delete("/admin/discovery/rejected/1").status_code == 403

        # Act 3: Admin invalid payloads -> 422; missing/zero ID -> 404
        _login_admin(client)
        assert client.post("/admin/discovery/reject", json={"candidates": []}).status_code == 422
        assert client.post("/admin/discovery/reject", json={
            "candidates": [{"museum_id": "invalid_museum", "source_record_id": "123"}]
        }).status_code == 422
        assert client.post("/admin/discovery/reject", json={
            "candidates": [{"museum_id": "met", "source_record_id": "   "}]
        }).status_code == 422
        assert client.post("/admin/discovery/reject", json={
            "candidates": [{"museum_id": "met", "source_record_id": "123", "external_url": "http://insecure.example.com/1"}]
        }).status_code == 422
        assert client.delete("/admin/discovery/rejected/0").status_code == 404
        assert client.delete("/admin/discovery/rejected/99999").status_code == 404



class TestBritishMuseumAdapterDetails:
    """Dedicated Normal, Edge, and Extraordinary tests for BritishMuseumAdapter and BM recovery."""

    def test_wikibaseTimeAndDates_normalAndEdgePrecisions_parseAccurately(self):
        # Arrange
        from src.services.museum_discovery_service import BritishMuseumAdapter

        # Act & Assert: Century precision (7) CE & BCE
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "+0400-01-01T00:00:00Z", "precision": 7}
        ) == (301, 400, "4th century CE")
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "-0400-01-01T00:00:00Z", "precision": 7}
        ) == (-400, -301, "4th century BCE")

        # Decade precision (8) CE & BCE
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "+0320-01-01T00:00:00Z", "precision": 8}
        ) == (320, 329, "320s CE")
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "-0320-01-01T00:00:00Z", "precision": 8}
        ) == (-329, -320, "320s BCE")

        # Year precision (9), including boundary year 0 CE
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "+0000-01-01T00:00:00Z", "precision": 9}
        ) == (0, 0, "0 CE")
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "-0196-01-01T00:00:00Z", "precision": 9}
        ) == (-196, -196, "196 BCE")

        # Millennium precision (6)
        assert BritishMuseumAdapter._parse_wikibase_time(
            {"time": "+0500-01-01T00:00:00Z", "precision": 6}
        ) == (1, 1000, "1st millennium CE")

        # P571 somevalue with P1319 / P1326 + P1480 circa qualifier
        circa_claims = {
            "P571": [{
                "rank": "normal",
                "mainsnak": {"snaktype": "somevalue"},
                "qualifiers": {
                    "P1319": [{"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0150-01-01T00:00:00Z", "precision": 9}}}],
                    "P1326": [{"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0250-01-01T00:00:00Z", "precision": 9}}}],
                    "P1480": [{"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q5727902"}}}],
                },
            }]
        }
        assert BritishMuseumAdapter._parse_dates(circa_claims) == (150, 250, "c. 150–250 CE")

        # Fallback to P580 / P582 start/end time
        span_claims = {
            "P580": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0300-01-01T00:00:00Z", "precision": 9}}}}],
            "P582": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0450-01-01T00:00:00Z", "precision": 9}}}}],
        }
        assert BritishMuseumAdapter._parse_dates(span_claims) == (300, 450, "300–450 CE")

    @patch("src.services.museum_discovery_service.requests.get")
    def test_bmFilteringAndSanitization_edgeNonArtifactsOutOfRangeAndDeprecatedSkipped(self, mock_get, client):
        # Arrange
        _login_admin(client)

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "www.wikidata.org/w/api.php" in url and params.get("list") == "search":
                # Special CirrusSearch chars must be stripped from srsearch
                sr = params.get("srsearch", "")
                assert "OR:" not in sr
                assert "(" not in sr
                assert "gold" in sr
                return _mock_response({
                    "query": {
                        "search": [
                            {"title": "Q111"},  # Q5 human -> excluded
                            {"title": "Q222"},  # Out-of-range 1800 CE -> excluded
                            {"title": "Q333"},  # Valid 0 CE artifact
                        ]
                    }
                })
            if "www.wikidata.org/w/api.php" in url and "claims" in params.get("props", ""):
                return _mock_response({
                    "entities": {
                        "Q111": {
                            "id": "Q111",
                            "labels": {"en": {"value": "Roman Potter Person"}},
                            "claims": {
                                "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q5"}}}}],
                                "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0100-01-01T00:00:00Z", "precision": 9}}}}],
                                "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Human.jpg"}}}],
                            },
                        },
                        "Q222": {
                            "id": "Q222",
                            "labels": {"en": {"value": "Victorian Teacup"}},
                            "claims": {
                                "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q220659"}}}}],
                                "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+1850-01-01T00:00:00Z", "precision": 9}}}}],
                                "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Teacup.jpg"}}}],
                            },
                        },
                        "Q333": {
                            "id": "Q333",
                            "labels": {"en": {"value": "Roman Gold-Glass Vessel"}},
                            "claims": {
                                "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q220659"}}}}],
                                "P571": [
                                    {"rank": "deprecated", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+1900-01-01T00:00:00Z", "precision": 9}}}},
                                    {"rank": "preferred", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0000-01-01T00:00:00Z", "precision": 9}}}},
                                ],
                                "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Gold glass 0CE.jpg"}}}],
                            },
                        },
                    }
                })
            if "www.wikidata.org/w/api.php" in url:
                return _mock_response({
                    "entities": {
                        "Q220659": {"id": "Q220659", "labels": {"en": {"value": "archaeological artifact"}}},
                    }
                })
            if "commons.wikimedia.org/w/api.php" in url:
                return _mock_response({
                    "query": {
                        "pages": {
                            "5": {
                                "title": "File:Gold glass 0CE.jpg",
                                "imageinfo": [{
                                    "url": "https://upload.wikimedia.org/wikipedia/commons/5/55/Gold_glass_0CE.jpg",
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/5/55/Gold_glass_0CE.jpg/1000px-Gold_glass_0CE.jpg",
                                }],
                            }
                        }
                    }
                })
            raise AssertionError(f"Unexpected GET URL: {url}")

        mock_get.side_effect = fake_get

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["bm"],
            "keywords": ['"gold" (OR:1)'],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })

        # Assert
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 1
        cand = data["candidates"][0]
        assert cand["source_record_id"] == "Q333"
        assert cand["date_start"] == 0
        assert cand["date_end"] == 0
        assert cand["date_display"] == "0 CE"
        assert cand["external_url"] == "https://www.wikidata.org/wiki/Q333"

    @patch("src.services.museum_discovery_service.download_and_store_image", return_value=None)
    def test_bmImportWhenBucketFails_stagesPendingAndPreservesWikimediaUrl(self, _mock_store, client):
        # Arrange
        _login_admin(client)
        wikimedia_url = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Vindolanda_stylus_BM.jpg/1000px-Vindolanda_stylus_BM.jpg"
        candidate = {
            "museum_id": "bm",
            "museum_name": "The British Museum",
            "source_record_id": "Q2457011",
            "object_type": "Vindolanda Copper-Alloy Stylus",
            "present_location": "The British Museum, London",
            "inventory_number": "1986,1001.15",
            "date_display": "2nd century CE",
            "date_start": 101,
            "date_end": 200,
            "external_url": "https://www.britishmuseum.org/collection/object/H_1986-1001-15",
            "images": [{
                "file_url": wikimedia_url,
                "image_sequence": 1,
                "source_identifier": "BM Q2457011 / File:Vindolanda_stylus_BM.jpg",
            }],
        }

        # Act
        imp = client.post("/admin/discovery/import", json={"candidates": [candidate]})
        assert imp.status_code == 200
        assert imp.json()["imported_count"] == 1

        pending = client.get("/objects/pending").json()
        imported = next(item for item in pending if item["inventory_number"] == "1986,1001.15")

        # Assert
        assert imported["review_status"] == "pending"
        assert imported["images"][0]["file_url"] == wikimedia_url

    @patch("src.services.museum_discovery_service.requests.get")
    @patch("src.services.museum_discovery_service.download_and_store_image", return_value=None)
    def test_recoverObjectImages_bmCommonsAndWikidataPaths_recoversSafely(self, _mock_store, mock_get, client):
        # Arrange: seed two pending BM objects (one with source_identifier File:, one with Wikidata external_url)
        _login_admin(client)
        db = TestingSessionLocal()
        try:
            obj_commons = Object(
                object_type="BM Glass Cup",
                present_location="The British Museum, London",
                date_display="4th century CE",
                date_start=301,
                date_end=400,
                inventory_number="BM-REC-1",
                review_status="pending",
            )
            obj_wikidata = Object(
                object_type="BM Silver Spoon",
                present_location="The British Museum, London",
                date_display="4th century CE",
                date_start=301,
                date_end=400,
                inventory_number="BM-REC-2",
                external_url="https://www.wikidata.org/wiki/Q777888",
                review_status="pending",
            )
            db.add_all([obj_commons, obj_wikidata])
            db.flush()
            db.add_all([
                Image(
                    object_id=obj_commons.id,
                    image_sequence=1,
                    source_identifier="BM Q2457011 / File:Glass_cup.jpg",
                    file_url="",
                ),
                Image(
                    object_id=obj_wikidata.id,
                    image_sequence=1,
                    file_url="",
                ),
            ])
            db.commit()
            id_commons = obj_commons.id
            id_wikidata = obj_wikidata.id
        finally:
            db.close()

        def fake_get(url, params=None, headers=None, timeout=10):
            if "commons.wikimedia.org/w/api.php" in url:
                titles = (params or {}).get("titles", "")
                if "Glass_cup.jpg" in titles:
                    return _mock_response({
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "File:Glass cup.jpg",
                                    "imageinfo": [{"thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/1/11/Glass_cup.jpg/1000px-Glass_cup.jpg"}],
                                }
                            }
                        }
                    })
                return _mock_response({
                    "query": {
                        "pages": {
                            "2": {
                                "title": "File:Silver spoon.jpg",
                                "imageinfo": [{"thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/2/22/Silver_spoon.jpg/1000px-Silver_spoon.jpg"}],
                            }
                        }
                    }
                })
            if "www.wikidata.org/w/api.php" in url:
                return _mock_response({
                    "entities": {
                        "Q777888": {
                            "id": "Q777888",
                            "claims": {
                                "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Silver_spoon.jpg"}}}]
                            },
                        }
                    }
                })
            raise AssertionError(f"Unexpected GET URL: {url}")

        mock_get.side_effect = fake_get

        # Act
        res1 = client.post(f"/objects/{id_commons}/recover-images")
        res2 = client.post(f"/objects/{id_wikidata}/recover-images")

        # Assert
        assert res1.status_code == 200
        assert res1.json()["images"][0]["file_url"] == "https://upload.wikimedia.org/wikipedia/commons/thumb/1/11/Glass_cup.jpg/1000px-Glass_cup.jpg"
        assert res2.status_code == 200
        assert res2.json()["images"][0]["file_url"] == "https://upload.wikimedia.org/wikipedia/commons/thumb/2/22/Silver_spoon.jpg/1000px-Silver_spoon.jpg"

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_bmExtraordinaryTimeoutAndUntrustedImageHosts_handledSafely(self, mock_get, mock_post, client):
        # Arrange: Wikidata times out while AIC succeeds
        _login_admin(client)
        mock_get.side_effect = requests.Timeout("Wikidata timeout")
        mock_post.return_value = _mock_response({
            "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
            "data": [{
                "id": 888,
                "title": "Roman Lamp",
                "date_display": "200 CE",
                "date_start": 200,
                "date_end": 200,
                "main_reference_number": "1950.88",
                "image_id": "img-888",
                "is_public_domain": True,
            }],
        })

        # Act 1: Partial failure degrades cleanly
        search_res = client.post("/admin/discovery/search", json={
            "museums": ["bm", "aic"],
            "keywords": ["lamp"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })
        assert search_res.status_code == 200
        reports = {r["museum_id"]: r for r in search_res.json()["museum_reports"]}
        assert "Wikidata timeout" in reports["bm"]["error"]
        assert reports["aic"]["new_count"] == 1

        # Act 2 & Assert: Non-HTTPS or lookalike upload.wikimedia.org host rejected with 422 on import
        for bad_url in (
            "http://upload.wikimedia.org/wikipedia/commons/a/ab/Test.jpg",
            "https://upload.wikimedia.org.evil.com/Test.jpg",
        ):
            imp_res = client.post("/admin/discovery/import", json={
                "candidates": [{
                    "museum_id": "bm",
                    "museum_name": "The British Museum",
                    "source_record_id": "Q999",
                    "object_type": "Bad URL Piece",
                    "date_display": "200 CE",
                    "date_start": 200,
                    "date_end": 200,
                    "images": [{"file_url": bad_url, "image_sequence": 1}],
                }]
            })
            assert imp_res.status_code == 422

    @patch("src.services.museum_discovery_service.requests.get")
    def test_bmRejectedArtifact_skipsInPhase1BeforeDetailFetchAndExtractsProvenance(self, mock_get, client):
        # Arrange: reject a BM candidate via /admin/discovery/reject
        _login_admin(client)
        from src.services.rejection_service import extract_museum_provenance

        rej_res = client.post("/admin/discovery/reject", json={
            "candidates": [{
                "museum_id": "bm",
                "source_record_id": "Q2457011",
                "inventory_number": "1986,1001.15",
                "external_url": "https://www.britishmuseum.org/collection/object/H_1986-1001-15",
                "object_type": "Vindolanda Copper-Alloy Stylus",
                "present_location": "The British Museum, London",
                "date_display": "2nd century CE",
            }]
        })
        assert rej_res.status_code == 200
        assert rej_res.json()["rejected_count"] == 1

        called_actions = []

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            called_actions.append(params.get("list") or params.get("action"))
            if "www.wikidata.org/w/api.php" in url and params.get("list") == "search":
                return _mock_response({"query": {"search": [{"title": "Q2457011"}]}})
            raise AssertionError(f"Unexpected detail fetch for rejected BM artifact: {url} params={params}")

        mock_get.side_effect = fake_get

        # Act: run discovery search for bm -> Q2457011 must be skipped in Phase 1
        search_res = client.post("/admin/discovery/search", json={
            "museums": ["bm"],
            "keywords": ["stylus"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
        })

        # Assert
        assert search_res.status_code == 200
        data = search_res.json()
        assert data["total_new"] == 0
        assert data["total_duplicates_skipped"] >= 1
        assert data["total_rejected_skipped"] >= 1
        assert called_actions == ["search"]

        # Assert Wikidata Q-ID extraction in extract_museum_provenance
        assert extract_museum_provenance(
            external_url="https://www.britishmuseum.org/collection/object/H_1986-1001-15",
            source_identifiers=["BM Q2457011 / File:Foo.jpg"],
        ) == ("bm", "Q2457011")
        assert extract_museum_provenance(
            external_url="https://www.wikidata.org/wiki/Q2457011",
            present_location="The British Museum, London",
        ) == ("bm", "Q2457011")


class TestWorkerDepictionDiscoveryMode:
    """Normal, Edge, and Extraordinary tests for ancient worker depiction discovery mode & presets."""

    def test_presetsEndpoint_authAndStructure_returnsFiveWorkerPresets(self, client):
        # Arrange / Act: unauthenticated rejected
        assert client.get("/admin/discovery/presets").status_code == 401

        # Authenticate admin & fetch presets
        _login_admin(client)
        res = client.get("/admin/discovery/presets")

        # Assert
        assert res.status_code == 200
        presets = res.json()
        assert len(presets) == 6
        ids = {p["id"] for p in presets}
        assert "all_ancient_workers" in ids
        assert "artisans_workshops" in ids
        assert "european_multilingual" in ids
        for p in presets:
            assert p["keywords"]
            assert p["recommended_date_start"] <= p["recommended_date_end"]

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_workerDepictionsMode_filtersNoiseUsesDepictionQueriesAndSkipsSavingPresetKeywords(
        self, mock_get, mock_post, client
    ):
        # Arrange
        _login_admin(client)
        met_search_params = []
        vam_search_params = []
        bm_search_queries = []
        aic_requests = []

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "collectionapi.metmuseum.org/public/collection/v1.1/search" in url:
                met_search_params.append(dict(params))
                if params.get("tags") == "true" and params.get("q") == "Bakers":
                    return _mock_response({"objectIDs": [880001, 880002]})
                return _mock_response({"objectIDs": []})
            if url.endswith("/objects/880001"):
                return _mock_response({
                    "objectID": 880001,
                    "isPublicDomain": True,
                    "accessionNumber": "20.3.12",
                    "title": "Model of a Bakery and Brewery",
                    "objectName": "Tomb model",
                    "medium": "Painted wood",
                    "objectDate": "ca. 1981–1975 BCE",
                    "objectBeginDate": -1981,
                    "objectEndDate": -1975,
                    "objectURL": "https://www.metmuseum.org/art/collection/search/880001",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/eg/original/bakery.jpg",
                    "tags": [{"term": "Bakers"}, {"term": "Brewing"}],
                })
            if url.endswith("/objects/880002"):
                return _mock_response({
                    "objectID": 880002,
                    "isPublicDomain": True,
                    "accessionNumber": "91.1.1",
                    "title": "Roman Mold-Blown Glass Bottle",
                    "objectName": "Bottle",
                    "medium": "Mold-blown glass",
                    "objectDate": "2nd century CE",
                    "objectBeginDate": 100,
                    "objectEndDate": 199,
                    "objectURL": "https://www.metmuseum.org/art/collection/search/880002",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/gr/original/bottle.jpg",
                    "tags": [],
                })
            if "openaccess-api.clevelandart.org" in url:
                if params.get("q") == "scribe":
                    return _mock_response({
                        "data": [
                            {
                                "id": 880003,
                                "accession_number": "1988.10",
                                "title": "Wall Relief of Scribes Weighing Gold",
                                "type": "Relief",
                                "creation_date": "1350 BCE",
                                "creation_date_earliest": -1350,
                                "creation_date_latest": -1340,
                                "did_you_know": "Depicting royal scribes recording weight in grain.",
                                "url": "https://clevelandart.org/art/1988.10",
                                "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/1988.10/web.jpg"}},
                            },
                            {
                                "id": 880004,
                                "accession_number": "1988.11",
                                "title": "Terracotta Neck-Amphora Attributed to the Antimenes Painter",
                                "type": "Vessel",
                                "description": "Wheel-thrown ceramic vase with openwork rim.",
                                "creation_date": "520 BCE",
                                "creation_date_earliest": -520,
                                "creation_date_latest": -510,
                                "url": "https://clevelandart.org/art/1988.11",
                                "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/1988.11/web.jpg"}},
                            },
                        ]
                    })
                return _mock_response({"data": []})
            if "api.vam.ac.uk/v2/objects/search" in url:
                vam_search_params.append(dict(params))
                if params.get("q_object_title") == "weaver":
                    return _mock_response({
                        "records": [
                            {"systemNumber": "O880007", "accessionNumber": "V.1"},
                            {"systemNumber": "O880008", "accessionNumber": "V.2"},
                        ]
                    })
                return _mock_response({"records": []})
            if "api.vam.ac.uk/v2/museumobject/O880007" in url:
                return _mock_response({
                    "record": {
                        "systemNumber": "O880007",
                        "accessionNumber": "V.1",
                        "objectType": "Relief",
                        "titles": [{"title": "Weaver at an Upright Loom Relief"}],
                        "summaryDescription": "Carved plaque depicting women weaving cloth.",
                        "productionDates": [{"date": {"text": "3rd century CE", "earliest": "0200", "latest": "0299"}}],
                        "images": ["img-weaver"],
                        "contentPerson": [{"name": "Weaver"}],
                        "categories": [{"text": "Weaving"}],
                    }
                })
            if "api.vam.ac.uk/v2/museumobject/O880008" in url:
                return _mock_response({
                    "record": {
                        "systemNumber": "O880008",
                        "accessionNumber": "V.2",
                        "objectType": "Saw",
                        "titles": [{"title": "Iron Saw"}],
                        "briefDescription": "Heavy iron carpenter's saw blade.",
                        "productionDates": [{"date": {"text": "2nd century CE", "earliest": "0100", "latest": "0199"}}],
                        "images": ["img-saw"],
                        "categories": [{"text": "Tools"}],
                    }
                })
            if "www.wikidata.org/w/api.php" in url:
                if params.get("list") == "search":
                    sr = params.get("srsearch", "")
                    bm_search_queries.append(sr)
                    if "haswbstatement:P180" in sr and "shoemaker" in sr:
                        return _mock_response({"query": {"search": [{"title": "Q880009"}, {"title": "Q880010"}]}})
                    return _mock_response({"query": {"search": []}})
                if params.get("action") == "wbgetentities" and "claims" in params.get("props", ""):
                    return _mock_response({
                        "entities": {
                            "Q880009": {
                                "id": "Q880009",
                                "labels": {"en": {"value": "Grave Stele of Xanthippos"}},
                                "descriptions": {"en": {"value": "Athenian marble funerary stele depicting a seated shoemaker"}},
                                "claims": {
                                    "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q178743"}}}}],
                                    "P180": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q152355"}}}}],
                                    "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "-0420-01-01T00:00:00Z", "precision": 8}}}}],
                                    "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Xanthippos_stele.jpg"}}}],
                                },
                            },
                            "Q880010": {
                                "id": "Q880010",
                                "labels": {"en": {"value": "Writing Stylus"}},
                                "descriptions": {"en": {"value": "Bronze writing stylus"}},
                                "claims": {
                                    "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q500100"}}}}],
                                    "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0200-01-01T00:00:00Z", "precision": 7}}}}],
                                    "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Stylus_bm.jpg"}}}],
                                },
                            },
                        }
                    })
                if params.get("action") == "wbgetentities":
                    return _mock_response({
                        "entities": {
                            "Q178743": {"id": "Q178743", "labels": {"en": {"value": "stele"}}},
                            "Q152355": {"id": "Q152355", "labels": {"en": {"value": "shoemaker"}}},
                            "Q500100": {"id": "Q500100", "labels": {"en": {"value": "stylus"}}},
                        }
                    })
            if "commons.wikimedia.org/w/api.php" in url:
                return _mock_response({
                    "query": {
                        "normalized": [],
                        "pages": {
                            "1": {
                                "title": "File:Xanthippos_stele.jpg",
                                "imageinfo": [{"url": "https://upload.wikimedia.org/wikipedia/commons/x/xa/Xanthippos_stele.jpg", "extmetadata": {}}],
                            },
                            "2": {
                                "title": "File:Stylus_bm.jpg",
                                "imageinfo": [{"url": "https://upload.wikimedia.org/wikipedia/commons/s/st/Stylus_bm.jpg", "extmetadata": {}}],
                            },
                        },
                    }
                })
            raise AssertionError(f"Unexpected GET URL: {url} params={params}")

        def fake_post(url, json=None, headers=None, timeout=10):
            aic_requests.append({"json": json, "headers": headers})
            query_text = json["query"]["bool"]["must"][0]["multi_match"]["query"]
            if query_text == "potter":
                return _mock_response({
                    "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
                    "data": [
                        {
                            "id": 880005,
                            "title": "Terracotta Neck-Amphora",
                            "artwork_type_title": "Vessel",
                            "date_display": "520 BCE",
                            "date_start": -525,
                            "date_end": -515,
                            "main_reference_number": "1989.5",
                            "subject_titles": ["Harvesting", "Working"],
                            "thumbnail": {"alt_text": "Black-figure amphora depicting farmers harvesting olives"},
                            "image_id": "img-aic-worker",
                            "is_public_domain": True,
                        },
                        {
                            "id": 880006,
                            "title": "Terracotta Loom Weight",
                            "artwork_type_title": "Loom weight",
                            "description": "Clay weight used for weaving cloth.",
                            "date_display": "300 BCE",
                            "date_start": -300,
                            "date_end": -300,
                            "main_reference_number": "1989.6",
                            "subject_titles": [],
                            "image_id": "img-aic-loom",
                            "is_public_domain": True,
                        },
                    ],
                })
            return _mock_response({"config": {"iiif_url": "https://www.artic.edu/iiif/2"}, "data": []})

        mock_get.side_effect = fake_get
        mock_post.side_effect = fake_post

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["met", "cma", "aic", "vam", "bm"],
            "keywords": ["craftsman", "glass", "potter", "scribe", "shoemaker", "weaver", "baker", "xanthippos-unsaved"],
            "date_start": -3000,
            "date_end": 899,
            "limit_per_museum": 5,
            "search_mode": "worker_depictions",
            "min_worker_score": 35,
            "save_keywords": False,
        })

        # Assert API query optimizations
        assert res.status_code == 200
        assert any(p.get("tags") == "true" for p in met_search_params)
        assert all(p.get("q") != "glass" for p in met_search_params)
        assert any(p.get("q_object_title") == "weaver" for p in vam_search_params)
        assert any("haswbstatement:P180" in q for q in bm_search_queries)
        assert aic_requests
        assert "AIC-User-Agent" in (aic_requests[0]["headers"] or {})
        assert "q" not in aic_requests[0]["json"]
        assert "subject_titles^5" in aic_requests[0]["json"]["query"]["bool"]["must"][0]["multi_match"]["fields"]

        # Assert filtering & ranking
        data = res.json()
        assert data["search_mode"] == "worker_depictions"
        assert data["total_new"] == 5
        assert data["total_filtered_non_worker"] >= 5
        scores = [c["worker_relevance_score"] for c in data["candidates"]]
        assert scores == sorted(scores, reverse=True)
        assert all(s >= 35 for s in scores)
        by_museum = {c["museum_id"]: c for c in data["candidates"]}
        assert set(by_museum.keys()) == {"met", "cma", "aic", "vam", "bm"}
        assert "shoemaker" in by_museum["bm"]["tags"]

        # Assert save_keywords=False did NOT persist the transient keyword
        saved_kws = client.get("/admin/discovery/keywords").json()
        assert "xanthippos-unsaved" not in saved_kws

    @patch("src.services.museum_discovery_service.requests.get")
    def test_workerDepictionsMode_filteredItemsNotRegisteredInIndexAndStreamReportsFiltered(
        self, mock_get, client
    ):
        # Arrange: verify direct adapter leaves filtered item unregistered in ExistingArtifactIndex,
        # and verify stream + min_worker_score boundaries
        _login_admin(client)
        from src.services.museum_discovery_service import ExistingArtifactIndex, MetMuseumAdapter

        def fake_get(url, params=None, headers=None, timeout=10):
            if "metmuseum.org/public/collection/v1.1/search" in url:
                return _mock_response({"objectIDs": [890001]})
            if url.endswith("/objects/890001"):
                return _mock_response({
                    "objectID": 890001,
                    "isPublicDomain": True,
                    "accessionNumber": "99.9.1",
                    "title": "Plain Glass Jar",
                    "medium": "Mold-blown glass",
                    "objectBeginDate": 100,
                    "objectEndDate": 200,
                    "objectURL": "https://www.metmuseum.org/art/collection/search/890001",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/gr/original/jar.jpg",
                    "tags": [],
                })
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = fake_get

        # Edge 1: Adapter filters out non-worker without registering in ExistingArtifactIndex
        db = TestingSessionLocal()
        try:
            idx = ExistingArtifactIndex(db)
            kept, fetched, dupes, rej, filtered = MetMuseumAdapter().discover(
                keywords=["glass"],
                date_start=0,
                date_end=899,
                limit=5,
                index=idx,
                search_mode="worker_depictions",
                min_worker_score=35,
            )
            assert kept == []
            assert filtered == 1
            assert idx.contains(museum_id="met", source_record_id="890001") is False
        finally:
            db.close()

        # Edge 2: min_worker_score=0 keeps all items; stream emits filtered_non_worker in worker_depictions mode
        with client.stream("POST", "/admin/discovery/search/stream", json={
            "museums": ["met"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "search_mode": "worker_depictions",
            "min_worker_score": 35,
        }) as res:
            assert res.status_code == 200
            events = [json.loads(line) for line in res.iter_lines() if line]

        complete_evt = events[-1]
        assert complete_evt["type"] == "complete"
        assert complete_evt["search_mode"] == "worker_depictions"
        assert complete_evt["total_new"] == 0
        assert complete_evt["total_filtered_non_worker"] == 1

        broad_keep = client.post("/admin/discovery/search", json={
            "museums": ["met"],
            "keywords": ["glass"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "search_mode": "worker_depictions",
            "min_worker_score": 0,
        })
        assert broad_keep.status_code == 200
        assert broad_keep.json()["total_new"] == 1

    def test_workerDepictionsMode_extraordinaryInvalidSearchModeAndBounds_return422(self, client):
        # Arrange
        _login_admin(client)

        # Act & Assert
        assert client.post("/admin/discovery/search", json={
            "museums": ["met"],
            "keywords": ["potter"],
            "search_mode": "invalid_mode",
        }).status_code == 422
        assert client.post("/admin/discovery/search", json={
            "museums": ["met"],
            "keywords": ["potter"],
            "min_worker_score": -1,
        }).status_code == 422
        assert client.post("/admin/discovery/search", json={
            "museums": ["met"],
            "keywords": ["potter"],
            "min_worker_score": 101,
        }).status_code == 422


class TestPhase0ModularRegistry:
    """Normal, Edge, and Extraordinary tests for Phase 0 modular museum registry & WikidataCollectionAdapter."""

    @patch("src.services.museum_discovery_service.requests.get")
    def test_wikidataCollectionAdapter_customMuseumConfig_searchesFormatsAndRecoversImages(self, mock_get):
        # Arrange
        from types import SimpleNamespace
        from src.services.museums import ExistingArtifactIndex, WikidataCollectionAdapter

        class MannDemoAdapter(WikidataCollectionAdapter):
            museum_id = "mann"
            museum_name = "Museo Archeologico Nazionale di Napoli"
            present_location = "Museo Archeologico Nazionale di Napoli, Naples"
            description = "Pompeii and Herculaneum collections via Wikidata."
            collection_qids = ("Q637248",)
            source_prefix = "MANN"
            preferred_url_domains = ("mann-napoli.it",)

        srsearch_queries = []

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "wikidata.org/w/api.php" in url and params.get("list") == "search":
                srsearch_queries.append(params.get("srsearch", ""))
                return _mock_response({
                    "query": {
                        "search": [{"title": "Q999001"}],
                    }
                })
            if "wikidata.org/w/api.php" in url and params.get("action") == "wbgetentities":
                props = params.get("props", "")
                if "claims" in props:
                    return _mock_response({
                        "entities": {
                            "Q999001": {
                                "labels": {"en": {"value": "Pompeii Bakery Fresco"}},
                                "descriptions": {"en": {"value": "Roman wall painting depicting bakers"}},
                                "claims": {
                                    "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q3305213"}}}}],
                                    "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0065-00-00T00:00:00Z", "precision": 9}}}}],
                                    "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Pompeii_bakery.jpg"}}}],
                                    "P973": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "https://mann-napoli.it/en/opera/9012"}}}],
                                    "P180": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q160131"}}}}],
                                },
                            }
                        }
                    })
                return _mock_response({
                    "entities": {
                        "Q3305213": {"labels": {"en": {"value": "painting"}}},
                        "Q160131": {"labels": {"en": {"value": "baker"}}},
                    }
                })
            if "commons.wikimedia.org/w/api.php" in url:
                return _mock_response({
                    "query": {
                        "pages": {
                            "1": {
                                "title": "File:Pompeii_bakery.jpg",
                                "imageinfo": [{
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Pompeii_bakery.jpg/800px-Pompeii_bakery.jpg",
                                    "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Pompeii_bakery.jpg",
                                    "extmetadata": {"ImageDescription": {"value": "Bakers in Pompeii shop."}},
                                }],
                            }
                        }
                    }
                })
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = fake_get

        db = TestingSessionLocal()
        try:
            adapter = MannDemoAdapter()
            idx = ExistingArtifactIndex(db)

            # Act 1: Discover
            candidates, fetched, dupes, rej, filtered = adapter.discover(
                keywords=["baker"],
                date_start=0,
                date_end=899,
                limit=5,
                index=idx,
                search_mode="broad",
            )

            # Act 2: Recover images
            mock_obj = SimpleNamespace(
                id=42,
                external_url="https://mann-napoli.it/en/opera/9012",
                present_location=adapter.present_location,
            )
            recovered = adapter.recover_images(
                mock_obj,
                ["MANN Q999001 / File:Pompeii_bakery.jpg"],
            )
        finally:
            db.close()

        # Assert
        assert any("haswbstatement:P195=Q637248|P276=Q637248" in q for q in srsearch_queries)
        assert len(candidates) == 1
        assert candidates[0]["museum_id"] == "mann"
        assert candidates[0]["inventory_number"] == "MANN-Q999001"
        assert candidates[0]["external_url"] == "https://mann-napoli.it/en/opera/9012"
        assert candidates[0]["images"][0]["source_identifier"].startswith("MANN Q999001 / File:")
        assert recovered == [
            "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Pompeii_bakery.jpg/800px-Pompeii_bakery.jpg"
        ]

    def test_provenanceRegistry_customRuleAndBuiltins_preservePrecedenceAndCleanup(self):
        # Arrange
        import re
        from src.services.museums.provenance import (
            MuseumProvenanceRule,
            extract_museum_provenance,
            register_provenance_rule,
            unregister_provenance_rule,
        )

        custom_rule = MuseumProvenanceRule(
            museum_id="test_custom",
            url_patterns=(re.compile(r"custom-museum\.example\.org/item/(\d+)", re.IGNORECASE),),
            source_id_patterns=(re.compile(r"\bCUST\s+(C\d+)\b", re.IGNORECASE),),
            location_substrings=("custom example museum",),
            uppercase_source_id=True,
        )

        # Act & Assert
        try:
            register_provenance_rule(custom_rule)
            assert extract_museum_provenance(external_url="https://custom-museum.example.org/item/9012") == ("test_custom", "9012")
            assert extract_museum_provenance(source_identifiers=["CUST c999001 / File:x.jpg"]) == ("test_custom", "C999001")
            assert extract_museum_provenance(present_location="Custom Example Museum") == ("test_custom", None)
            # Built-in rules remain intact
            assert extract_museum_provenance(external_url="https://www.metmuseum.org/art/collection/search/241792") == ("met", "241792")
            assert extract_museum_provenance(external_url="https://www.wikidata.org/wiki/Q12345") == ("bm", "Q12345")
        finally:
            unregister_provenance_rule("test_custom")

        assert extract_museum_provenance(external_url="https://custom-museum.example.org/item/9012") == (None, None)

    def test_schemaMaxLengthAndUnmatchedRecovery_edgeBoundaries(self):
        # Arrange
        from types import SimpleNamespace
        from src.schemas import DiscoverySearchRequest
        from src.services.museum_discovery_service import MuseumDiscoveryService

        max_len_meta = [
            m for m in DiscoverySearchRequest.model_fields["museums"].metadata
            if hasattr(m, "max_length")
        ]

        # Assert Edge 1: Schema supports expanded museum lists (>= 25)
        assert max_len_meta and max_len_meta[0].max_length >= 25

        # Act & Assert Edge 2: Unmatched object returns ([], "obj")
        db = TestingSessionLocal()
        try:
            svc = MuseumDiscoveryService(db)
            urls, prefix = svc._infer_recovery_urls(
                SimpleNamespace(id=1, external_url="", present_location="Unknown Museum", inventory_number="X-1"),
                [],
            )
            assert urls == []
            assert prefix == "obj"
        finally:
            db.close()

    def test_wikidataCollectionAdapter_emptyQidsAndNullProvenance_extraordinaryGuards(self):
        # Arrange
        from src.services.museums import ExistingArtifactIndex, WikidataCollectionAdapter
        from src.services.museums.provenance import extract_museum_provenance

        class BrokenWikidataAdapter(WikidataCollectionAdapter):
            museum_id = "bm"
            museum_name = "Broken"
            present_location = "Nowhere"
            collection_qids = ()

        db = TestingSessionLocal()
        try:
            idx = ExistingArtifactIndex(db)
            # Act & Assert Extraordinary 1: Empty collection_qids fails loudly
            with pytest.raises(ValueError, match="collection_qids"):
                BrokenWikidataAdapter().discover(
                    keywords=["potter"],
                    date_start=0,
                    date_end=899,
                    limit=5,
                    index=idx,
                )
        finally:
            db.close()

        # Act & Assert Extraordinary 2: Empty/None provenance returns (None, None)
        assert extract_museum_provenance(
            external_url=None,
            source_identifiers=[None, ""],
            present_location="",
            inventory_number=None,
        ) == (None, None)


class TestWave1AndWave2Adapters:
    """Normal, Edge, and Extraordinary tests for the 5 Wave 1 Wikidata museums + EDH & Arachne."""

    @patch("src.services.museum_discovery_service.requests.get")
    def test_search_wave1WikidataAndWave2EdhArachne_extractsFullMetadata(self, mock_get, client):
        # Arrange
        _login_admin(client)
        srsearch_queries = []

        def _wd_entity(qid, label, desc, fname, year_iso="+0150-00-00T00:00:00Z", ext=None):
            claims = {
                "P31": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q174705"}}}}],
                "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": year_iso, "precision": 9}}}}],
                "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": fname}}}],
                "P180": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q160131"}}}}],
            }
            if ext:
                claims["P973"] = [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": ext}}}]
            return {
                "labels": {"en": {"value": label}},
                "descriptions": {"en": {"value": desc}},
                "claims": claims,
            }

        wd_by_collection = {
            "Q637248": ("Q700001", _wd_entity("Q700001", "Pompeii Baker Relief", "Roman bakery relief", "Mann_baker.jpg", "+0070-00-00T00:00:00Z", "https://mann-napoli.it/en/opera/7001")),
            "Q182955": ("Q700002", _wd_entity("Q700002", "Gold-Glass Artisan Roundel", "Early Christian craftsman roundel", "Vat_glass.jpg", "+0350-00-00T00:00:00Z")),
            "Q19675": ("Q700003", _wd_entity("Q700003", "Roman Potter Stele", "Funerary stele of a potter", "Louvre_potter.jpg", "+0200-00-00T00:00:00Z", "https://collections.louvre.fr/ark:/53355/cl010000001")),
            "Q636400": ("Q700004", _wd_entity("Q700004", "Romano-British Smith Altar", "Relief showing a blacksmith", "Ashm_smith.jpg", "+0250-00-00T00:00:00Z")),
            "Q333906": ("Q700005", _wd_entity("Q700005", "Ostia Carpenter Relief", "Relief of carpenter workshop", "Cap_carpenter.jpg", "+0180-00-00T00:00:00Z")),
        }

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "wikidata.org/w/api.php" in url and params.get("list") == "search":
                sr = params.get("srsearch", "")
                srsearch_queries.append(sr)
                for qid_col, (ent_qid, _) in wd_by_collection.items():
                    if qid_col in sr:
                        return _mock_response({"query": {"search": [{"title": ent_qid}]}})
                return _mock_response({"query": {"search": []}})
            if "wikidata.org/w/api.php" in url and params.get("action") == "wbgetentities":
                ids = params.get("ids", "").split("|")
                if "claims" in params.get("props", ""):
                    ents = {
                        ent_qid: ent_data
                        for _, (ent_qid, ent_data) in wd_by_collection.items()
                        if ent_qid in ids
                    }
                    return _mock_response({"entities": ents})
                return _mock_response({
                    "entities": {
                        "Q174705": {"labels": {"en": {"value": "relief"}}},
                        "Q160131": {"labels": {"en": {"value": "baker"}}},
                    }
                })
            if "commons.wikimedia.org/w/api.php" in url:
                pages = {}
                for idx, title in enumerate(params.get("titles", "").split("|"), start=1):
                    fname = title.removeprefix("File:")
                    pages[str(idx)] = {
                        "title": f"File:{fname}",
                        "imageinfo": [{
                            "thumburl": f"https://upload.wikimedia.org/wikipedia/commons/thumb/1/11/{fname}/800px-{fname}",
                            "url": f"https://upload.wikimedia.org/wikipedia/commons/1/11/{fname}",
                            "extmetadata": {"ImageDescription": {"value": f"Photo of {fname}"}},
                        }],
                    }
                return _mock_response({"query": {"pages": pages}})
            if "edh.ub.uni-heidelberg.de/data/api/inschrift/suche" in url:
                return _mock_response({
                    "total": 1,
                    "items": [{
                        "hd_nr": "HD012345",
                        "not_before": 100,
                        "not_after": 200,
                        "transcription": "D M / L VALERIUS PISTOR FECIT",
                        "material": "Marble",
                        "type_of_monument": "Funerary stele",
                        "type_of_inscription": "Epitaph",
                        "findspot_modern": "Rome",
                        "province": "Roma",
                        "country": "Italy",
                        "height": 42.5,
                        "width": 31.0,
                        "commentary": "Funerary inscription for a baker (pistor).",
                        "literature": ["CIL VI 9999"],
                        "fotos": [{"url": "https://edh.ub.uni-heidelberg.de/fotos/HD012345.jpg"}],
                    }],
                })
            if "arachne.dainst.org/data/search" in url:
                return _mock_response({
                    "entities": [{
                        "entityId": 2087145,
                        "type": "Einzelobjekte",
                        "title": "Relief eines Schmieds",
                        "subtitle": "Marmor · 2. Jh. n. Chr.",
                        "thumbnailId": 2168232,
                    }],
                })
            if "arachne.dainst.org/data/entity/2087145" in url:
                return _mock_response({
                    "entityId": 2087145,
                    "title": "Relief of a Blacksmith in Workshop",
                    "subtitle": "Marble · 2. Jh. n. Chr.",
                    "material": "Marble",
                    "inventoryNumber": "INV-445",
                    "places": [{"name": "Ostia", "location": {"lat": 41.755, "lon": 12.29}}],
                    "dimensions": {"height": 38.0, "width": 52.0},
                    "images": [{"imageId": 2168232}],
                })
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = fake_get

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["mann", "vatican", "louvre", "ashmolean", "capitoline", "edh", "arachne"],
            "keywords": ["baker"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "search_mode": "broad",
        })

        # Assert
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 7
        by_museum = {c["museum_id"]: c for c in data["candidates"]}
        assert set(by_museum.keys()) == {"mann", "vatican", "louvre", "ashmolean", "capitoline", "edh", "arachne"}
        assert by_museum["mann"]["images"][0]["source_identifier"].startswith("MANN Q700001 / File:")
        assert by_museum["vatican"]["images"][0]["source_identifier"].startswith("VAT Q700002 / File:")
        assert by_museum["louvre"]["images"][0]["source_identifier"].startswith("LOUVRE Q700003 / File:")
        assert by_museum["ashmolean"]["images"][0]["source_identifier"].startswith("ASHM Q700004 / File:")
        assert by_museum["capitoline"]["images"][0]["source_identifier"].startswith("CAP Q700005 / File:")
        assert by_museum["edh"]["inventory_number"] == "HD012345"
        assert by_museum["edh"]["inscription_present"] is True
        assert "PISTOR" in by_museum["edh"]["inscription_1"]
        assert by_museum["edh"]["images"][0]["file_url"] == "https://edh.ub.uni-heidelberg.de/fotos/HD012345.jpg"
        assert by_museum["arachne"]["inventory_number"] == "INV-445"
        assert by_museum["arachne"]["date_start"] == 101
        assert by_museum["arachne"]["date_end"] == 200
        assert by_museum["arachne"]["images"][0]["file_url"] == "https://arachne.dainst.org/data/image/2168232"

    @patch("src.services.museum_discovery_service.requests.get")
    def test_edhAndArachne_edgePhotoFallbackBceDatingAndRecovery(self, mock_get):
        # Arrange
        from types import SimpleNamespace
        from src.services.museums import (
            ArachneMuseumAdapter,
            EdhEpigraphicAdapter,
            ExistingArtifactIndex,
            extract_museum_provenance,
        )

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "edh.ub.uni-heidelberg.de/data/api/inschrift/suche" in url:
                return _mock_response({
                    "items": [{
                        "hd_nr": "HD099999",
                        "not_before": 0,
                        "not_after": 50,
                        "atext1": "FABER FERRARIUS",
                    }]
                })
            if "edh.ub.uni-heidelberg.de/data/api/foto/suche" in url:
                return _mock_response({
                    "items": [{"url": "https://edh.ub.uni-heidelberg.de/fotos/HD099999.jpg"}]
                })
            if "arachne.dainst.org/data/search" in url:
                return _mock_response({
                    "entities": [{
                        "entityId": 3001,
                        "title": "Greek Vase",
                        "subtitle": "5. Jh. v. Chr.",
                        "thumbnailId": 4001,
                    }]
                })
            if "arachne.dainst.org/data/entity/3001" in url:
                return _mock_response({
                    "entityId": 3001,
                    "title": "Attic Vase of a Potter",
                    "subtitle": "5. Jh. v. Chr.",
                    "thumbnailId": 4001,
                })
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = fake_get
        db = TestingSessionLocal()
        try:
            idx = ExistingArtifactIndex(db)
            # Edge 1: EDH falls back to /foto/suche when inline fotos missing + handles 0 CE
            edh_adapter = EdhEpigraphicAdapter()
            edh_cands, *_ = edh_adapter.discover(["faber"], 0, 899, 5, idx, search_mode="broad")
            assert len(edh_cands) == 1
            assert edh_cands[0]["date_start"] == 0
            assert edh_cands[0]["images"][0]["file_url"] == "https://edh.ub.uni-heidelberg.de/fotos/HD099999.jpg"

            # Edge 2: Arachne BCE "5. Jh. v. Chr." excluded from 0..899, included in -500..0
            arachne_adapter = ArachneMuseumAdapter()
            out_of_range, *_ = arachne_adapter.discover(["potter"], 0, 899, 5, idx, search_mode="broad")
            assert out_of_range == []
            in_range, *_ = arachne_adapter.discover(["potter"], -500, 0, 5, idx, search_mode="broad")
            assert len(in_range) == 1
            assert in_range[0]["date_start"] == -500
            assert in_range[0]["date_end"] == -401

            # Edge 3: Image recovery for EDH and Arachne
            assert edh_adapter.recover_images(
                SimpleNamespace(id=1, external_url="https://edh.ub.uni-heidelberg.de/edh/inschrift/HD099999"),
                ["EDH HD099999"],
            ) == ["https://edh.ub.uni-heidelberg.de/fotos/HD099999.jpg"]
            assert arachne_adapter.recover_images(
                SimpleNamespace(id=2, external_url="https://arachne.dainst.org/entity/3001"),
                ["Arachne 3001 / 4001"],
            ) == ["https://arachne.dainst.org/data/image/4001"]
        finally:
            db.close()

        # Edge 4: Wikidata provenance disambiguates Vatican vs BM cleanly
        assert extract_museum_provenance(
            external_url="https://www.wikidata.org/wiki/Q700002",
            source_identifiers=["VAT Q700002 / File:Vat_glass.jpg"],
        ) == ("vatican", "Q700002")
        assert extract_museum_provenance(
            external_url="https://www.wikidata.org/wiki/Q700099",
            present_location="Vatican Museums, Vatican City",
        ) == ("vatican", "Q700099")
        assert extract_museum_provenance(
            external_url="https://www.wikidata.org/wiki/Q12345",
        ) == ("bm", "Q12345")

    @patch("src.services.museum_discovery_service.requests.get")
    def test_edhAndArachne_extraordinaryUnsafeImagesAndPartialMuseumErrors(self, mock_get, client):
        # Arrange
        _login_admin(client)

        def fake_get(url, params=None, headers=None, timeout=10):
            if "edh.ub.uni-heidelberg.de/data/api/inschrift/suche" in url:
                return _mock_response({
                    "items": [{
                        "hd_nr": "HD077777",
                        "not_before": 100,
                        "not_after": 200,
                        "transcription": "PICTOR",
                        "fotos": [
                            {"url": "http://169.254.169.254/latest/meta-data/"},
                            {"url": "https://evil.example.com/ssrf.jpg"},
                        ],
                    }]
                })
            if "edh.ub.uni-heidelberg.de/data/api/foto/suche" in url:
                return _mock_response({"items": []})
            if "arachne.dainst.org/data/search" in url:
                raise RuntimeError("Arachne upstream 503")
            raise AssertionError(f"Unexpected URL: {url}")

        mock_get.side_effect = fake_get

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["edh", "arachne"],
            "keywords": ["pictor"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "search_mode": "broad",
        })

        # Assert: Unsafe SSRF/HTTP URLs rejected (0 candidates for edh) and Arachne error isolated in museum_reports
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 0
        reports = {r["museum_id"]: r for r in data["museum_reports"]}
        assert reports["edh"]["error"] is None
        assert "Arachne upstream 503" in reports["arachne"]["error"]


class TestLocationFiltering:
    """Normal, Edge, and Extraordinary tests for Discovery Location filtering."""

    def test_matchesLocation_normalDirectSynonymsAndMultiTermOr(self):
        # Arrange
        from src.services.museums import _matches_location, _parse_location_terms

        pompeii_cand = {"findspot": "Pompeii, Campania", "production_location": "Roman"}
        attic_cand = {"findspot": None, "production_location": "Greek, Attic"}
        syria_cand = {"findspot": "Palmyra, Syria", "production_location": None}

        # Act & Assert: Direct match + synonym expansions + multi-term OR
        assert _parse_location_terms("  Rome , , egypt; ROME ") == ["Rome", "egypt"]
        assert _matches_location(pompeii_cand, "Pompeii") is True
        assert _matches_location(pompeii_cand, "Italy") is True
        assert _matches_location(attic_cand, "Greece") is True
        assert _matches_location(syria_cand, "Egypt, Syria") is True
        assert _matches_location(syria_cand, "Greece") is False

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_search_withLocation_forwardsUpstreamParamsAndFiltersNonMatchingCandidates(self, mock_get, mock_post, client):
        # Arrange
        _login_admin(client)
        captured = {"met": [], "cma": [], "aic": [], "vam": [], "bm": []}

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "collectionapi.metmuseum.org/public/collection/v1.1/search" in url:
                captured["met"].append(params)
                return _mock_response({"total": 2, "objectIDs": [70001, 70002]})
            if url.endswith("/objects/70001"):
                return _mock_response({
                    "objectID": 70001,
                    "isPublicDomain": True,
                    "accessionNumber": "MET-ROME-1",
                    "title": "Roman Glass Craftsman Cup",
                    "objectDate": "3rd century CE",
                    "objectBeginDate": 200,
                    "objectEndDate": 299,
                    "culture": "Roman",
                    "city": "Rome",
                    "country": "Italy",
                    "objectURL": "https://www.metmuseum.org/art/collection/search/70001",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/md/original/rome1.jpg",
                })
            if url.endswith("/objects/70002"):
                return _mock_response({
                    "objectID": 70002,
                    "isPublicDomain": True,
                    "accessionNumber": "MET-EGYPT-2",
                    "title": "Egyptian Glass Vessel",
                    "objectDate": "3rd century CE",
                    "objectBeginDate": 200,
                    "objectEndDate": 299,
                    "culture": "Egyptian",
                    "country": "Egypt",
                    "objectURL": "https://www.metmuseum.org/art/collection/search/70002",
                    "primaryImage": "https://images.metmuseum.org/CRDImages/md/original/egypt2.jpg",
                })
            if "openaccess-api.clevelandart.org" in url:
                captured["cma"].append(params)
                return _mock_response({
                    "data": [
                        {
                            "id": 80001,
                            "accession_number": "CMA-ROME-1",
                            "title": "Roman Potter Mold",
                            "creation_date": "2nd century CE",
                            "creation_date_earliest": 100,
                            "creation_date_latest": 199,
                            "find_spot": "Rome",
                            "culture": ["Roman"],
                            "url": "https://clevelandart.org/art/CMA-ROME-1",
                            "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/cma1/web.jpg"}},
                        },
                        {
                            "id": 80002,
                            "accession_number": "CMA-CHINA-2",
                            "title": "Han Potter Jar",
                            "creation_date": "2nd century CE",
                            "creation_date_earliest": 100,
                            "creation_date_latest": 199,
                            "find_spot": "Xi'an",
                            "culture": ["China"],
                            "url": "https://clevelandart.org/art/CMA-CHINA-2",
                            "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/cma2/web.jpg"}},
                        },
                    ]
                })
            if "api.vam.ac.uk/v2/objects/search" in url:
                captured["vam"].append(params)
                return _mock_response({"records": [{"systemNumber": "O90001"}]})
            if "api.vam.ac.uk/v2/museumobject/O90001" in url:
                return _mock_response({
                    "record": {
                        "systemNumber": "O90001",
                        "accessionNumber": "VAM-ROME-1",
                        "titles": [{"title": "Roman Weaver Weight"}],
                        "productionDates": [{"date": {"earliest": "100", "latest": "200", "text": "2nd century CE"}}],
                        "placesOfOrigin": [{"place": {"text": "Rome, Italy"}, "association": {"text": "made"}}],
                        "images": ["2006AB1234"],
                    }
                })
            if "wikidata.org/w/api.php" in url and params.get("list") == "search":
                captured["bm"].append(params)
                return _mock_response({"query": {"search": [{"title": "Q910001"}]}})
            if "wikidata.org/w/api.php" in url and params.get("action") == "wbgetentities":
                if "Q910001" in (params.get("ids") or ""):
                    return _mock_response({
                        "entities": {
                            "Q910001": {
                                "labels": {"en": {"value": "Roman Baker Relief"}},
                                "claims": {
                                    "P571": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "time", "value": {"time": "+0150-00-00T00:00:00Z", "precision": 7}}}}],
                                    "P18": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "string", "value": "Rome_baker.jpg"}}}],
                                    "P189": [{"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"type": "wikibase-entityid", "value": {"id": "Q220"}}}}],
                                },
                            }
                        }
                    })
                return _mock_response({"entities": {"Q220": {"labels": {"en": {"value": "Rome"}}}}})
            if "commons.wikimedia.org/w/api.php" in url:
                return _mock_response({
                    "query": {
                        "pages": {
                            "1": {
                                "title": "File:Rome_baker.jpg",
                                "imageinfo": [{
                                    "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/1/12/Rome_baker.jpg/1000px-Rome_baker.jpg",
                                    "url": "https://upload.wikimedia.org/wikipedia/commons/1/12/Rome_baker.jpg",
                                    "extmetadata": {},
                                }],
                            }
                        }
                    }
                })
            raise AssertionError(f"Unexpected GET {url}")

        def fake_post(url, json=None, headers=None, timeout=10):
            if "api.artic.edu/api/v1/artworks/search" in url:
                captured["aic"].append(json)
                return _mock_response({
                    "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
                    "data": [
                        {
                            "id": 95001,
                            "title": "Roman Glass Flask",
                            "main_reference_number": "AIC-ROME-1",
                            "date_display": "2nd century CE",
                            "date_start": 100,
                            "date_end": 199,
                            "place_of_origin": "Rome, Italy",
                            "is_public_domain": True,
                            "image_id": "img-rome-1",
                        },
                        {
                            "id": 95002,
                            "title": "Syrian Flask",
                            "main_reference_number": "AIC-SYR-2",
                            "date_display": "2nd century CE",
                            "date_start": 100,
                            "date_end": 199,
                            "place_of_origin": "Syria",
                            "is_public_domain": True,
                            "image_id": "img-syr-2",
                        },
                    ],
                })
            raise AssertionError(f"Unexpected POST {url}")

        mock_get.side_effect = fake_get
        mock_post.side_effect = fake_post

        # Act
        res = client.post(
            "/admin/discovery/search",
            json={
                "museums": ["met", "cma", "aic", "vam", "bm"],
                "keywords": ["glass"],
                "date_start": 0,
                "date_end": 899,
                "limit_per_museum": 5,
                "location": "  Rome  ",
                "search_mode": "broad",
                "save_keywords": False,
            },
        )

        # Assert
        assert res.status_code == 200
        body = res.json()
        invs = {c["inventory_number"] for c in body["candidates"]}
        assert invs == {"MET-ROME-1", "CMA-ROME-1", "AIC-ROME-1", "VAM-ROME-1", "BM-Q910001"}

        assert captured["met"][0]["geoLocation"] == "Rome"
        assert captured["cma"][0]["q"] == "glass Rome"
        assert any(
            isinstance(f, dict) and "bool" in f and f["bool"]["should"][0]["multi_match"]["query"] == "Rome"
            for f in captured["aic"][0]["query"]["bool"]["filter"]
        )
        assert captured["vam"][0]["q_place_name"] == "Rome"
        assert captured["bm"][0]["srsearch"].endswith(" glass Rome")

    @patch("src.services.museum_discovery_service.requests.get")
    def test_locationFilter_edgeWhitespaceNullFieldsAndMultiTermOr(self, mock_get, client):
        # Arrange
        _login_admin(client)
        from src.services.museums import _matches_location

        assert _matches_location({"findspot": None, "production_location": None}, "Rome") is False
        assert _matches_location({"findspot": None, "production_location": None}, "   ") is True

        captured_cma_queries = []

        def fake_get(url, params=None, headers=None, timeout=10):
            params = params or {}
            if "openaccess-api.clevelandart.org" in url:
                captured_cma_queries.append(params.get("q"))
                return _mock_response({
                    "data": [
                        {
                            "id": 81001,
                            "accession_number": "CMA-SYR-1",
                            "title": "Syrian Glass Bowl",
                            "creation_date": "3rd century CE",
                            "creation_date_earliest": 200,
                            "creation_date_latest": 299,
                            "find_spot": "Syria",
                            "culture": ["Syria"],
                            "url": "https://clevelandart.org/art/CMA-SYR-1",
                            "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/syr1/web.jpg"}},
                        },
                        {
                            "id": 81002,
                            "accession_number": "CMA-NOLOC-2",
                            "title": "Unprovenanced Glass Bowl",
                            "creation_date": "3rd century CE",
                            "creation_date_earliest": 200,
                            "creation_date_latest": 299,
                            "find_spot": None,
                            "culture": [],
                            "url": "https://clevelandart.org/art/CMA-NOLOC-2",
                            "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/noloc2/web.jpg"}},
                        },
                    ]
                })
            raise AssertionError(f"Unexpected GET {url}")

        mock_get.side_effect = fake_get

        # Act 1: Multi-term OR ("Egypt, Syria") keeps single keyword query in CMA and matches Syria
        res_multi = client.post(
            "/admin/discovery/search",
            json={
                "museums": ["cma"],
                "keywords": ["glass"],
                "date_start": 0,
                "date_end": 899,
                "limit_per_museum": 5,
                "location": "Egypt, Syria",
                "search_mode": "broad",
                "save_keywords": False,
            },
        )
        assert res_multi.status_code == 200
        assert [c["inventory_number"] for c in res_multi.json()["candidates"]] == ["CMA-SYR-1"]
        assert captured_cma_queries == ["glass"]

        # Act 2: Whitespace-only location normalizes to None -> returns both candidates
        res_blank = client.post(
            "/admin/discovery/search",
            json={
                "museums": ["cma"],
                "keywords": ["glass"],
                "date_start": 0,
                "date_end": 899,
                "limit_per_museum": 5,
                "location": "   ",
                "search_mode": "broad",
                "save_keywords": False,
            },
        )
        assert res_blank.status_code == 200
        assert len(res_blank.json()["candidates"]) == 2

    def test_locationSchema_extraordinaryControlCharsAndOversizedInput_return422(self, client):
        # Arrange
        _login_admin(client)

        # Act 1: Control character
        res_ctrl = client.post(
            "/admin/discovery/search",
            json={
                "museums": ["met"],
                "keywords": ["glass"],
                "date_start": 0,
                "date_end": 899,
                "location": "Rome\x00",
            },
        )
        # Act 2: >120 chars
        res_long = client.post(
            "/admin/discovery/search",
            json={
                "museums": ["met"],
                "keywords": ["glass"],
                "date_start": 0,
                "date_end": 899,
                "location": "A" * 121,
            },
        )

        # Assert
        assert res_ctrl.status_code == 422
        assert res_long.status_code == 422


class TestMuseumImageLoadingAndRecoveryFixes:
    """Tests covering external URL recovery caching, EDH HTTP upgrade, and BM URL preservation."""

    @patch("src.services.museum_discovery_service.download_and_store_image")
    def test_recoverObjectImages_normalExternalUrl_cachesIntoBucketInsteadOfNoOp(
        self, mock_store, client
    ):
        # Arrange: object already has an un-cached external museum URL
        _login_admin(client)
        db = TestingSessionLocal()
        try:
            obj = Object(
                object_type="Recovered Arachne Relief",
                date_display="2nd century CE",
                date_start=101,
                date_end=200,
                inventory_number="ARACHNE-999",
                external_url="https://arachne.dainst.org/entity/999",
                review_status="pending",
            )
            db.add(obj)
            db.flush()
            db.add(
                Image(
                    object_id=obj.id,
                    image_sequence=1,
                    source_identifier="Arachne 999 / 5551",
                    file_url="https://arachne.dainst.org/data/image/5551",
                )
            )
            db.commit()
            obj_id = obj.id
        finally:
            db.close()

        mock_store.return_value = "/api/images/obj_ARACHNE_999_abc123.jpg"

        # Act
        res = client.post(f"/objects/{obj_id}/recover-images")

        # Assert
        assert res.status_code == 200
        assert res.json()["images"][0]["file_url"] == "/api/images/obj_ARACHNE_999_abc123.jpg"
        mock_store.assert_called_once_with(
            "https://arachne.dainst.org/data/image/5551",
            object_identifier="ARACHNE-999",
            prefix="obj",
        )

    def test_edhExtractPhotoUrls_edgeUpgradesAllowlistedHttpAndRejectsUntrustedHttp(self):
        # Arrange
        from src.services.museums.edh import EdhEpigraphicAdapter

        raw_photos = [
            {"url": "http://edh.ub.uni-heidelberg.de/fotos/F000123.jpg"},
            {"url": "http://edh-www.adw.uni-heidelberg.de/fotos/F000456.jpg"},
            {"url": "http://evil.example.com/payload.jpg"},
        ]

        # Act
        urls = EdhEpigraphicAdapter._extract_photo_urls(raw_photos)

        # Assert
        assert urls == [
            "https://edh.ub.uni-heidelberg.de/fotos/F000123.jpg",
            "https://edh-www.adw.uni-heidelberg.de/fotos/F000456.jpg",
        ]

    def test_normalizeImageUrl_extraordinaryMediaBmWithoutLocalSeed_preservesValidatedUrl(self):
        # Arrange
        from src.schemas import ImageResponse
        from src.services.object_service import _normalize_image_url

        media_url = "https://media.britishmuseum.org/media/Repository/Documents/2014_10/10_12/item.jpg"

        # Act
        service_url = _normalize_image_url(media_url, inventory_number="1986,1001.15")
        schema_url = ImageResponse.normalize_file_url(media_url)

        # Assert
        assert service_url == media_url
        assert schema_url == media_url


class TestUncappedKeywordsAndLagDeferral:
    """Normal, Edge, and Extraordinary tests for uncapped keyword reach and lag/429 deferral."""

    @patch("src.services.museum_discovery_service.requests.get")
    def test_workerMode_beyondFifteenKeywordsAndHighYieldKeyword_noArtificialCaps(self, mock_get, client):
        # Arrange: 18 worker keywords (> old 15 cap); #1 yields 4 hits (> old per_kw_cap=3), #18 yields 1 hit
        _login_admin(client)
        keywords = [
            "baker", "blacksmith", "brewer", "butcher", "carpenter", "cobbler",
            "dyer", "farmer", "fisherman", "fuller", "glassblower", "goldsmith",
            "herdsman", "innkeeper", "jeweler", "mason", "merchant", "weaver",
        ]
        queried_terms = []

        def fake_get(url, params=None, headers=None, timeout=10):
            kw = (params or {}).get("q", "")
            queried_terms.append(kw)
            if kw == "baker":
                return _mock_response({
                    "data": [
                        {
                            "id": 9100 + idx,
                            "title": f"Relief depicting a baker #{idx}",
                            "type": "Relief",
                            "creation_date": "200 CE",
                            "creation_date_earliest": 200,
                            "creation_date_latest": 200,
                            "accession_number": f"CMA-BK-{idx}",
                            "images": {"web": {"url": f"https://openaccess-cdn.clevelandart.org/bk_{idx}.jpg"}},
                            "url": f"https://www.clevelandart.org/art/{9100 + idx}",
                        }
                        for idx in range(4)
                    ]
                })
            if kw == "weaver":
                return _mock_response({
                    "data": [{
                        "id": 9200,
                        "title": "Stele depicting a weaver at her loom",
                        "type": "Relief",
                        "creation_date": "250 CE",
                        "creation_date_earliest": 250,
                        "creation_date_latest": 250,
                        "accession_number": "CMA-WV-1",
                        "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/wv_1.jpg"}},
                        "url": "https://www.clevelandart.org/art/9200",
                    }]
                })
            return _mock_response({"data": []})

        mock_get.side_effect = fake_get

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": keywords,
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 10,
            "search_mode": "worker_depictions",
            "min_worker_score": 35,
            "save_keywords": False,
        })

        # Assert: all 18 keywords queried (no [:15] cap) and all 4 baker hits kept (no per_kw_cap=3)
        assert res.status_code == 200
        data = res.json()
        assert len(set(queried_terms)) == 18
        assert "weaver" in queried_terms
        assert data["total_new"] == 5

    @patch("src.services.museum_discovery_service.requests.get")
    def test_keywordLagDeferral_movesToNextKeywordOn429OrTimeoutAndRetriesLater(self, mock_get, client):
        # Arrange: keyword #1 ("baker") returns HTTP 429 on first call, #2 ("potter") succeeds immediately,
        # then #1 ("baker") is retried and succeeds.
        _login_admin(client)
        call_order = []
        baker_calls = 0

        def fake_get(url, params=None, headers=None, timeout=10):
            nonlocal baker_calls
            kw = (params or {}).get("q", "")
            call_order.append(kw)
            if kw == "baker":
                baker_calls += 1
                if baker_calls == 1:
                    resp = _mock_response({"error": "rate limited"}, status_code=429)
                    resp.headers = {"Retry-After": "0.5"}
                    return resp
                return _mock_response({
                    "data": [{
                        "id": 9301,
                        "title": "Relief depicting a baker kneading dough",
                        "type": "Relief",
                        "creation_date": "200 CE",
                        "creation_date_earliest": 200,
                        "creation_date_latest": 200,
                        "accession_number": "CMA-DEF-1",
                        "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/def_1.jpg"}},
                        "url": "https://www.clevelandart.org/art/9301",
                    }]
                })
            if kw == "potter":
                return _mock_response({
                    "data": [{
                        "id": 9302,
                        "title": "Figurine of a potter at the wheel",
                        "type": "Figurine",
                        "creation_date": "300 CE",
                        "creation_date_earliest": 300,
                        "creation_date_latest": 300,
                        "accession_number": "CMA-DEF-2",
                        "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/def_2.jpg"}},
                        "url": "https://www.clevelandart.org/art/9302",
                    }]
                })
            return _mock_response({"data": []})

        mock_get.side_effect = fake_get

        # Act
        with client.stream("POST", "/admin/discovery/search/stream", json={
            "museums": ["cma"],
            "keywords": ["baker", "potter"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "search_mode": "worker_depictions",
            "min_worker_score": 35,
            "save_keywords": False,
        }) as res:
            assert res.status_code == 200
            events = [json.loads(line) for line in res.iter_lines() if line]

        # Assert: baker ran first -> deferred -> potter ran before baker retry -> both collected
        assert call_order == ["baker", "potter", "baker"]
        deferred_events = [e for e in events if e["type"] == "keyword_deferred"]
        assert len(deferred_events) == 1
        assert deferred_events[0]["keyword"] == "baker"
        complete_ev = events[-1]
        assert complete_ev["type"] == "complete"
        assert complete_ev["total_new"] == 2

    @patch("src.services.museum_discovery_service.requests.post")
    @patch("src.services.museum_discovery_service.requests.get")
    def test_museumLagDeferral_defersThrottledMuseumRunsNextAndCirclesBack(self, mock_get, mock_post, client):
        # Arrange: CMA returns 429 on first pass (both keyword tries), AIC succeeds immediately,
        # then CMA is retried at museum level and succeeds.
        _login_admin(client)
        cma_calls = 0
        museum_order = []

        def fake_get(url, params=None, headers=None, timeout=10):
            nonlocal cma_calls
            museum_order.append("cma")
            cma_calls += 1
            if cma_calls <= 2:
                resp = _mock_response({"error": "too many requests"}, status_code=429)
                resp.headers = {"Retry-After": "0.5"}
                return resp
            return _mock_response({
                "data": [{
                    "id": 9401,
                    "title": "Marble Relief Depicting a Shoemaker",
                    "type": "Relief",
                    "creation_date": "150 CE",
                    "creation_date_earliest": 150,
                    "creation_date_latest": 150,
                    "accession_number": "CMA-MDEF-1",
                    "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/mdef_1.jpg"}},
                    "url": "https://www.clevelandart.org/art/9401",
                }]
            })

        def fake_post(url, json=None, headers=None, timeout=10):
            museum_order.append("aic")
            return _mock_response({
                "config": {"iiif_url": "https://www.artic.edu/iiif/2"},
                "data": [{
                    "id": 9402,
                    "title": "Roman Lamp",
                    "date_display": "200 CE",
                    "date_start": 200,
                    "date_end": 200,
                    "main_reference_number": "AIC-MDEF-2",
                    "image_id": "img-9402",
                    "is_public_domain": True,
                }],
            })

        mock_get.side_effect = fake_get
        mock_post.side_effect = fake_post

        # Act
        with client.stream("POST", "/admin/discovery/search/stream", json={
            "museums": ["cma", "aic"],
            "keywords": ["shoemaker"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "save_keywords": False,
        }) as res:
            assert res.status_code == 200
            events = [json.loads(line) for line in res.iter_lines() if line]

        # Assert: CMA deferred -> AIC completed -> CMA retried and succeeded
        assert museum_order == ["cma", "cma", "aic", "cma"]
        deferred_museums = [e for e in events if e["type"] == "museum_deferred"]
        assert len(deferred_museums) == 1
        assert deferred_museums[0]["museum_id"] == "cma"
        complete_ev = events[-1]
        assert complete_ev["type"] == "complete"
        assert complete_ev["total_new"] == 2
        reports = {r["museum_id"]: r for r in complete_ev["result"]["museum_reports"]}
        assert reports["cma"]["error"] is None
        assert reports["cma"]["new_count"] == 1
        assert reports["aic"]["new_count"] == 1

    @patch("src.services.museum_discovery_service.requests.get")
    def test_persistentTimeoutAfterDeferral_extraordinaryTerminatesCleanlyWithErrorReport(self, mock_get, client):
        # Arrange: all calls persistently raise Timeout across keyword and museum retries
        _login_admin(client)
        mock_get.side_effect = requests.Timeout("Persistent upstream hang")

        # Act
        res = client.post("/admin/discovery/search", json={
            "museums": ["cma"],
            "keywords": ["potter"],
            "date_start": 0,
            "date_end": 899,
            "limit_per_museum": 5,
            "save_keywords": False,
        })

        # Assert: terminates cleanly without infinite loop and surfaces honest error
        assert res.status_code == 200
        data = res.json()
        assert data["total_new"] == 0
        assert len(data["museum_reports"]) == 1
        assert "Persistent upstream hang" in data["museum_reports"][0]["error"]


class TestModularLibraryBaseAndRegistry:
    """Normal, Edge, and Extraordinary tests for modular REST base classes, registry validation, and backend museum_id."""

    def test_modularRestBaseClassesAndRegistry_normalDiscoveryScoringAndPendingMuseumId(self, client):
        # Arrange
        import re
        from src.services.museums import (
            ExistingArtifactIndex,
            MuseumProvenanceRule,
            PaginatedSearchLibraryAdapter,
            RecordStub,
            SearchPass,
            TwoPhaseDetailLibraryAdapter,
            build_candidate_images,
            build_scored_candidate,
            validate_library_registry,
        )
        from src.services.museums.provenance import (
            extract_museum_provenance,
            register_provenance_rule,
            unregister_provenance_rule,
        )

        class DemoPaginatedAdapter(PaginatedSearchLibraryAdapter):
            museum_id = "demo_pag"
            museum_name = "Demo Paginated Digital Library"
            present_location = "Demo Library, Athens"
            description = "Single-pass demo adapter."
            source_prefix = "DEMO"
            api_domains = ("api.artic.edu",)
            image_domains = ("www.artic.edu",)
            provenance_rule = MuseumProvenanceRule(
                museum_id="demo_pag",
                url_patterns=(re.compile(r"demo\.library\.org/items/(\d+)", re.IGNORECASE),),
                source_id_patterns=(re.compile(r"\bDEMO\s+(\d+)\b", re.IGNORECASE),),
                location_substrings=("demo library",),
            )

            def _fetch_search_page(self, keyword, page, *, page_limit, date_start, date_end, location_terms, worker_focused):
                if page > 0:
                    return [], None
                return [
                    {
                        "id": "101",
                        "title": "Relief depicting a potter at the wheel",
                        "date_start": 100,
                        "date_end": 200,
                        "url": "https://www.artic.edu/artworks/101",
                        "image": "https://www.artic.edu/iiif/2/demo-101/full/843,/0/default.jpg",
                    }
                ], None

            def _extract_page_identity(self, item, page_ctx):
                return item["id"], item["id"]

            def _extract_item_stub(self, item, rec_id, page_ctx):
                return RecordStub(
                    source_record_id=rec_id,
                    item_start=item["date_start"],
                    item_end=item["date_end"],
                    inventory_number=f"DEMO-{rec_id}",
                    external_url=item["url"],
                    title=item["title"],
                    date_display="100–200 CE",
                )

            def _build_candidate(self, item, stub, *, matched_kw, page_ctx):
                imgs = build_candidate_images(
                    [item["image"]],
                    citation="Demo citation",
                    source_prefix=self.source_prefix,
                    record_id=stub.source_record_id,
                )
                return build_scored_candidate(
                    self,
                    source_record_id=stub.source_record_id,
                    matched_keyword=matched_kw,
                    object_type=stub.title,
                    date_display=stub.date_display,
                    item_start=stub.item_start,
                    item_end=stub.item_end,
                    images=imgs,
                    inventory_number=stub.inventory_number,
                    external_url=stub.external_url,
                    tags=["potter", matched_kw],
                )

        class DemoTwoPhaseAdapter(TwoPhaseDetailLibraryAdapter):
            museum_id = "demo_two"
            museum_name = "Demo Two-Phase Archive"
            present_location = "Demo Archive, Rome"
            description = "Two-phase demo adapter."
            source_prefix = "D2P"

            def _build_search_passes(self, keywords, *, worker_focused):
                return [SearchPass(terms=list(keywords), pass_config=None, interleave=False)]

            def _fetch_id_page(self, term, page, *, page_limit, date_start, date_end, location_terms, pass_config):
                return ["55"] if page == 0 else []

            def _extract_search_hit(self, raw_hit):
                return str(raw_hit), None, None

            def _fetch_detail(self, rec_id, search_item):
                return {
                    "id": rec_id,
                    "title": "Bronze figurine of a blacksmith",
                    "start": 250,
                    "end": 300,
                    "img": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Smith_demo.jpg",
                }, None

            def _extract_detail_stub(self, detail, rec_id, search_item, detail_ctx):
                return RecordStub(
                    source_record_id=rec_id,
                    item_start=detail["start"],
                    item_end=detail["end"],
                    inventory_number=f"D2P-{rec_id}",
                    external_url="https://www.wikidata.org/wiki/Q55",
                    title=detail["title"],
                    date_display="250–300 CE",
                )

            def _build_detail_candidate(self, detail, stub, *, matched_kw, search_item, detail_ctx):
                imgs = build_candidate_images(
                    [detail["img"]],
                    citation="Two-phase citation",
                    source_prefix=self.source_prefix,
                    record_id=stub.source_record_id,
                )
                return build_scored_candidate(
                    self,
                    source_record_id=stub.source_record_id,
                    matched_keyword=matched_kw,
                    object_type=stub.title,
                    date_display=stub.date_display,
                    item_start=stub.item_start,
                    item_end=stub.item_end,
                    images=imgs,
                    inventory_number=stub.inventory_number,
                    external_url=stub.external_url,
                    tags=["blacksmith", matched_kw],
                )

        # Act 1: Live registry validation & custom base adapters
        assert validate_library_registry() == []

        db = TestingSessionLocal()
        try:
            idx = ExistingArtifactIndex(db)
            pag_cands, pag_fetched, _, _, _ = DemoPaginatedAdapter().discover(
                keywords=["potter"],
                date_start=0,
                date_end=899,
                limit=5,
                index=idx,
                search_mode="worker_depictions",
                min_worker_score=20,
            )
            two_cands, two_fetched, _, _, _ = DemoTwoPhaseAdapter().discover(
                keywords=["blacksmith"],
                date_start=0,
                date_end=899,
                limit=5,
                index=idx,
                search_mode="broad",
            )

            # Registering a new provenance rule preserves 'bm' last
            register_provenance_rule(DemoPaginatedAdapter.provenance_rule)
            assert extract_museum_provenance(external_url="https://demo.library.org/items/101") == ("demo_pag", "101")
            assert extract_museum_provenance(external_url="https://www.wikidata.org/wiki/Q999") == ("bm", "Q999")

            # Seed pending artifact for backend museum_id enrichment check
            pending_obj = Object(
                object_type="Pending Arachne Stele",
                present_location="iDAI.objects Arachne (DAI)",
                date_display="2nd century CE",
                date_start=101,
                date_end=200,
                inventory_number="ARACHNE-888",
                external_url="https://arachne.dainst.org/entity/888",
                review_status="pending",
            )
            db.add(pending_obj)
            db.commit()
        finally:
            unregister_provenance_rule("demo_pag")
            db.close()

        assert len(pag_cands) == 1
        assert pag_fetched == 1
        assert pag_cands[0]["images"][0]["source_identifier"] == "DEMO 101"
        assert len(two_cands) == 1
        assert two_fetched == 1
        assert two_cands[0]["images"][0]["source_identifier"] == "D2P 55"

        # Act 2: Pending endpoint exposes backend-resolved museum_id
        _login_admin(client)
        pending_res = client.get("/objects/pending")
        assert pending_res.status_code == 200
        pending_items = pending_res.json()
        arachne_item = next(item for item in pending_items if item["inventory_number"] == "ARACHNE-888")
        assert arachne_item["museum_id"] == "arachne"

    def test_optionalApiKeyAndZeroCeDateBoundaries_edgeBehavior(self, monkeypatch):
        # Arrange
        from src.schemas import DiscoverySearchRequest
        from src.services.museum_discovery_service import MuseumDiscoveryService
        from src.services.museums import (
            ADAPTERS,
            BaseMuseumAdapter,
            ExistingArtifactIndex,
            build_candidate_images,
            build_scored_candidate,
            format_year_span,
        )

        class OptionalKeyDemoAdapter(BaseMuseumAdapter):
            museum_id = "met"
            museum_name = "Optional Key Library"
            present_location = "Optional Key Library"
            description = "Requires optional env key."
            api_key_env_var = "TEST_OPTIONAL_LIBRARY_KEY"

            def discover(self, *args, **kwargs):
                return [], 0, 0, 0, 0

        # Edge 1: Year 0 CE and BCE formatting
        assert format_year_span(0, 0) == "0 CE"
        assert format_year_span(-50, 0) == "50 BCE–0 CE"
        assert format_year_span(None, None) == "Unknown"

        imgs = build_candidate_images(
            ["https://images.metmuseum.org/zero_ce.jpg"],
            citation="Zero CE citation",
            source_prefix="ZERO",
            record_id="1",
        )
        zero_cand = build_scored_candidate(
            OptionalKeyDemoAdapter(),
            source_record_id="1",
            matched_keyword="potter",
            object_type="Potter Figurine",
            date_display=format_year_span(0, 0),
            item_start=0,
            item_end=0,
            images=imgs,
            inventory_number="ZERO-1",
            external_url="https://www.metmuseum.org/art/collection/search/1",
        )
        assert zero_cand["date_start"] == 0
        assert zero_cand["date_end"] == 0
        assert zero_cand["date_display"] == "0 CE"

        # Edge 2: Optional API key unset hides museum from list_museums, setting env enables it
        original_met = ADAPTERS["met"]
        monkeypatch.setitem(ADAPTERS, "met", OptionalKeyDemoAdapter())
        monkeypatch.delenv("TEST_OPTIONAL_LIBRARY_KEY", raising=False)
        db = TestingSessionLocal()
        try:
            svc = MuseumDiscoveryService(db)
            unconfigured_ids = {m["id"] for m in svc.list_museums()}
            assert "met" not in unconfigured_ids

            # Extraordinary: querying unconfigured museum returns clean error without crashing
            idx = ExistingArtifactIndex(db)
            req = DiscoverySearchRequest(
                museums=["met"],
                keywords=["potter"],
                date_start=0,
                date_end=899,
                limit_per_museum=5,
                save_keywords=False,
            )
            res = svc.discover_with_index(req, idx)
            assert res["total_new"] == 0
            assert "missing TEST_OPTIONAL_LIBRARY_KEY" in res["museum_reports"][0]["error"]

            monkeypatch.setenv("TEST_OPTIONAL_LIBRARY_KEY", "configured-test-value")
            configured_ids = {m["id"] for m in svc.list_museums()}
            assert "met" in configured_ids
        finally:
            ADAPTERS["met"] = original_met
            db.close()

    def test_validateLibraryRegistry_extraordinaryDetectsMissingAllowlistDomainAndProvenance(self):
        # Arrange
        from src.services.museums import ADAPTERS, BaseMuseumAdapter, validate_library_registry
        from src.services.museums.provenance import get_provenance_rules, register_provenance_rule, unregister_provenance_rule

        class BrokenDomainAdapter(BaseMuseumAdapter):
            museum_id = "edh"
            museum_name = "Broken Domain Adapter"
            present_location = "Broken Location"
            description = "Missing SSRF domain & provenance."
            api_domains = ("unlisted.example.org",)
            image_domains = ("unlisted-img.example.org",)

            def discover(self, *args, **kwargs):
                return [], 0, 0, 0, 0

        original_edh = ADAPTERS["edh"]
        original_edh_rule = next(r for r in get_provenance_rules() if r.museum_id == "edh")
        try:
            ADAPTERS["edh"] = BrokenDomainAdapter()
            unregister_provenance_rule("edh")

            # Act
            errors = validate_library_registry()
        finally:
            ADAPTERS["edh"] = original_edh
            register_provenance_rule(original_edh_rule)

        # Assert
        assert any("unlisted.example.org" in err for err in errors)
        assert any("unlisted-img.example.org" in err for err in errors)
        assert any("no provenance rule" in err for err in errors)
