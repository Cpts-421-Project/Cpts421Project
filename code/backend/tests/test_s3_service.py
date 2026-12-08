"""
Comprehensive unit tests for S3 storage service and bucket image management.
Tests Normal, Edge, and Extraordinary cases using AAA pattern.
Mocks external HTTP requests and Boto3 client interactions.
"""
from unittest.mock import MagicMock, patch
import pytest
from botocore.exceptions import ClientError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.config import config
from src.exceptions import StorageError, ValidationError
from src.models import Base, Object, Image, Tag, Source
from src.services.object_service import ObjectService
from src.services.s3_service import (
    IMAGE_ACCEPT_HEADER,
    _fetch_validated_image_bytes,
    get_s3_client,
    is_bucket_url,
    normalize_bucket_url_to_proxy,
    validate_magic_bytes,
    upload_bytes_to_minio,
    download_and_store_image,
    ensure_stored_in_bucket,
    MAX_FILE_SIZE_BYTES,
)


@pytest.fixture
def mock_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


# =====================================================================
# 1. is_bucket_url Tests
# =====================================================================

class TestIsBucketUrl:
    """Tests for identifying whether an image URL is in our storage bucket."""

    def test_isBucketUrl_normalPublicUrl_returnsTrue(self):
        # Arrange
        url = f"{config.MINIO_PUBLIC_URL}/uploads/manual_12345678.jpg"

        # Act
        result = is_bucket_url(url)

        # Assert
        assert result is True

    def test_isBucketUrl_bucketPathInUrl_returnsTrue(self):
        # Arrange
        url = f"https://storage.railway.app/{config.MINIO_BUCKET}/artifact_001.webp"

        # Act
        result = is_bucket_url(url)

        # Assert
        assert result is True

    def test_isBucketUrl_edgeEmptyOrNone_returnsFalse(self):
        # Arrange & Act & Assert
        assert is_bucket_url("") is False
        assert is_bucket_url(None) is False
        assert is_bucket_url(12345) is False

    def test_isBucketUrl_extraordinaryExternalDomain_returnsFalse(self):
        # Arrange
        url = "https://collectionapi.metmuseum.org/api/collection/v1/iiif/241792/main-image"

        # Act
        result = is_bucket_url(url)

        # Assert
        assert result is False

    def test_isBucketUrl_extraordinarySubdomainAttack_returnsFalse(self):
        # Arrange - bucket name appearing in an untrusted domain name
        url = "https://uploads-malicious.attacker.com/evil.jpg"

        # Act
        result = is_bucket_url(url)

        # Assert
        assert result is False


# =====================================================================
# 2. validate_magic_bytes Tests
# =====================================================================

class TestValidateMagicBytes:
    """Tests for magic byte signature detection and validation."""

    def test_validateMagicBytes_normalJpeg_returnsJpgTuple(self):
        # Arrange
        content = b"\xff\xd8\xff\xe0\x00\x10JFIF"

        # Act
        ext, mime = validate_magic_bytes(content)

        # Assert
        assert ext == "jpg"
        assert mime == "image/jpeg"

    def test_validateMagicBytes_normalPng_returnsPngTuple(self):
        # Arrange
        content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"

        # Act
        ext, mime = validate_magic_bytes(content)

        # Assert
        assert ext == "png"
        assert mime == "image/png"

    def test_validateMagicBytes_normalWebp_returnsWebpTuple(self):
        # Arrange
        content = b"RIFF\x24\x00\x00\x00WEBPVP8 "

        # Act
        ext, mime = validate_magic_bytes(content)

        # Assert
        assert ext == "webp"
        assert mime == "image/webp"

    def test_validateMagicBytes_edgeEmptyContent_raisesValidationError(self):
        # Arrange
        content = b""

        # Act & Assert
        with pytest.raises(ValidationError, match="Empty file payload"):
            validate_magic_bytes(content)

    def test_validateMagicBytes_extraordinaryHtmlPayload_raisesValidationError(self):
        # Arrange: Museum returns an HTML 404 page instead of image bytes
        content = b"<!DOCTYPE html><html><body>404 Not Found</body></html>"

        # Act & Assert
        with pytest.raises(ValidationError, match="does not match any allowed image signature"):
            validate_magic_bytes(content)


# =====================================================================
# 3. upload_bytes_to_minio Tests
# =====================================================================

class TestUploadBytesToMinio:
    """Tests for raw binary upload to S3/MinIO bucket."""

    @patch("src.services.s3_service.get_s3_client")
    def test_uploadBytes_normalJpeg_callsPutObjectAndReturnsUrl(self, mock_client_getter):
        # Arrange
        mock_client = MagicMock()
        mock_client_getter.return_value = mock_client
        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 50

        # Act
        url = upload_bytes_to_minio(jpeg_bytes, file_name="test_lamp.jpg")

        # Assert
        assert "test_lamp.jpg" in url
        mock_client.put_object.assert_called_once_with(
            Bucket=config.MINIO_BUCKET,
            Key="test_lamp.jpg",
            Body=jpeg_bytes,
            ContentType="image/jpeg",
        )

    def test_uploadBytes_edgeOversized_raisesValidationError(self):
        # Arrange: 11 MB of data (limit is 10 MB)
        oversized_bytes = b"\xff\xd8\xff" + b"\x00" * (MAX_FILE_SIZE_BYTES + 10)

        # Act & Assert
        with pytest.raises(ValidationError, match="File size exceeds maximum allowed limit"):
            upload_bytes_to_minio(oversized_bytes)

    @patch("src.services.s3_service.get_s3_client")
    def test_uploadBytes_extraordinaryClientError_raisesStorageError(self, mock_client_getter):
        # Arrange
        mock_client = MagicMock()
        mock_client.put_object.side_effect = ClientError(
            {"Error": {"Message": "Access Denied"}}, "PutObject"
        )
        mock_client_getter.return_value = mock_client
        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF"

        # Act & Assert
        with pytest.raises(StorageError, match="Cloud storage error: Access Denied"):
            upload_bytes_to_minio(jpeg_bytes, file_name="error_test.jpg")


# =====================================================================
# 4. download_and_store_image & ensure_stored_in_bucket Tests
# =====================================================================

class TestDownloadAndStoreImage:
    """Tests for external image download, validation, and storage piping."""

    @patch("src.services.s3_service.upload_bytes_to_minio")
    @patch("src.services.s3_service.requests.get")
    def test_downloadAndStore_normalMuseumUrl_uploadsToBucket(self, mock_get, mock_upload):
        # Arrange
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.iter_content.return_value = [b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01"]
        mock_get.return_value = mock_response
        mock_upload.return_value = f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/obj_lamp_123.jpg"

        url = "https://collectionapi.metmuseum.org/api/collection/v1/iiif/241792/2105480/main-image"

        # Act
        result = download_and_store_image(url, object_identifier="241792")

        # Assert
        assert result == f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/obj_lamp_123.jpg"
        mock_upload.assert_called_once()

    def test_downloadAndStore_edgeAlreadyInBucket_returnsDirectly(self):
        # Arrange
        bucket_url = f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/already_there.jpg"

        # Act
        result = download_and_store_image(bucket_url)

        # Assert: No HTTP call made, returns input URL directly
        assert result == bucket_url

    def test_downloadAndStore_extraordinarySsrfBlockedDomain_returnsNone(self):
        # Arrange: Untrusted/internal domain blocked by allowlist
        malicious_url = "https://169.254.169.254/latest/meta-data/credentials"

        # Act
        result = download_and_store_image(malicious_url)

        # Assert
        assert result is None

    @patch("src.services.s3_service.requests.get")
    def test_downloadAndStore_extraordinaryInvalidContent_returnsNone(self, mock_get):
        # Arrange: Response is an HTML error page, not an image
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.iter_content.return_value = [b"<html>Error</html>"]
        mock_get.return_value = mock_response

        url = "https://collectionapi.metmuseum.org/api/collection/v1/iiif/999999/bad"

        # Act
        result = download_and_store_image(url)

        # Assert
        assert result is None

    @patch("src.services.s3_service.download_and_store_image")
    def test_ensureStoredInBucket_fallbackToOriginalOnFailure(self, mock_download):
        # Arrange
        mock_download.return_value = None
        ext_url = "https://collectionapi.metmuseum.org/api/collection/v1/iiif/fail/main-image"

        # Act
        result = ensure_stored_in_bucket(ext_url)

        # Assert: Graceful degradation, returns original URL
        assert result == ext_url

    @patch("src.services.s3_service.upload_bytes_to_minio")
    @patch("src.services.s3_service.requests.get")
    def test_downloadAndStore_metOriginalOversized_retriesWebLargeAndCaches(self, mock_get, mock_upload):
        # Arrange: /original/ exceeds MAX_FILE_SIZE_BYTES, /web-large/ returns valid JPEG
        oversized_resp = MagicMock()
        oversized_resp.url = "https://images.metmuseum.org/CRDImages/gr/original/DP123.jpg"
        oversized_resp.iter_content.return_value = [b"\xff\xd8\xff" + b"\x00" * (MAX_FILE_SIZE_BYTES + 1)]

        valid_resp = MagicMock()
        valid_resp.url = "https://images.metmuseum.org/CRDImages/gr/web-large/DP123.jpg"
        valid_resp.iter_content.return_value = [b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01"]

        mock_get.side_effect = [oversized_resp, valid_resp]
        mock_upload.return_value = "/api/images/met_123.jpg"

        # Act
        result = download_and_store_image(
            "https://images.metmuseum.org/CRDImages/gr/original/DP123.jpg",
            object_identifier="123",
            prefix="met",
        )

        # Assert
        assert result == "/api/images/met_123.jpg"
        assert mock_get.call_count == 2
        assert "/web-large/" in mock_get.call_args_list[1].args[0]
        oversized_resp.close.assert_called_once()
        valid_resp.close.assert_called_once()
        mock_upload.assert_called_once()

    @patch("src.services.s3_service.upload_bytes_to_minio")
    @patch("src.services.s3_service.requests.get")
    def test_downloadAndStore_extraordinaryRedirectToDisallowedDomain_returnsNone(self, mock_get, mock_upload):
        # Arrange: Remote endpoint redirects to cloud metadata IP
        redirect_resp = MagicMock()
        redirect_resp.url = "http://169.254.169.254/latest/meta-data/"
        redirect_resp.iter_content.return_value = [b"\xff\xd8\xff\xe0\x00\x10JFIF"]
        mock_get.return_value = redirect_resp

        # Act
        result = download_and_store_image("https://images.metmuseum.org/CRDImages/gr/web-large/DP123.jpg")

        # Assert
        assert result is None
        redirect_resp.close.assert_called_once()
        mock_upload.assert_not_called()


# =====================================================================
# 4b. S3 Client Checksum & Bucket Proxy URL Normalization Tests
# =====================================================================

class TestS3ClientAndProxyNormalization:
    """Tests for Tigris-compatible checksum config and proxy URL normalization."""

    @patch("src.services.s3_service.boto3.client")
    def test_getS3Client_normal_configuresWhenRequiredChecksums(self, mock_boto_client):
        # Arrange
        import src.services.s3_service as s3_mod
        s3_mod.s3_client = None
        mock_boto_client.return_value = MagicMock()

        try:
            # Act
            get_s3_client()

            # Assert
            _, kwargs = mock_boto_client.call_args
            cfg = kwargs["config"]
            assert cfg.signature_version == "s3v4"
            assert cfg.s3 == {"addressing_style": "path"}
            assert cfg.request_checksum_calculation == "when_required"
            assert cfg.response_checksum_validation == "when_required"
        finally:
            s3_mod.s3_client = None

    @patch("src.services.s3_service.boto3.client")
    def test_getS3Client_configuresTimeoutsAndBoundedRetries(self, mock_boto_client):
        # Arrange
        import src.services.s3_service as s3_mod
        s3_mod.s3_client = None
        mock_boto_client.return_value = MagicMock()

        try:
            # Act
            get_s3_client()

            # Assert
            _, kwargs = mock_boto_client.call_args
            cfg = kwargs["config"]
            assert cfg.connect_timeout == 5
            assert cfg.read_timeout == 10
            assert cfg.retries == {"max_attempts": 2, "mode": "standard"}
        finally:
            s3_mod.s3_client = None

    @patch("src.services.s3_service.get_s3_client")
    def test_uploadBytes_withHttpPublicUrl_alwaysReturnsProxyPath(self, mock_client_getter, monkeypatch):
        # Arrange
        mock_client = MagicMock()
        mock_client_getter.return_value = mock_client
        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 20

        for public_url in ("http://localhost:9000", "https://t3.storageapi.dev"):
            monkeypatch.setattr(config, "MINIO_PUBLIC_URL", public_url)
            # Act
            url = upload_bytes_to_minio(jpeg_bytes, file_name="test_lamp.jpg")
            # Assert
            assert url == "/api/images/test_lamp.jpg"

    def test_normalizeBucketUrlToProxy_normalEdgeAndExtraordinaryCases(self):
        # Arrange & Act & Assert — Normal direct bucket URLs & /images/ paths
        assert normalize_bucket_url_to_proxy("http://localhost:9000/uploads/a.jpg") == "/api/images/a.jpg"
        assert normalize_bucket_url_to_proxy("http://minio:9000/uploads/a.jpg") == "/api/images/a.jpg"
        assert normalize_bucket_url_to_proxy("https://t3.storageapi.dev/uploads/a.jpg") == "/api/images/a.jpg"
        assert normalize_bucket_url_to_proxy("/images/a.jpg") == "/api/images/a.jpg"

        # Edge cases: already normalized, empty, external allowlisted CDN
        assert normalize_bucket_url_to_proxy("/api/images/a.jpg") == "/api/images/a.jpg"
        assert normalize_bucket_url_to_proxy("") == ""
        ext = "https://openaccess-cdn.clevelandart.org/x/web.jpg"
        assert normalize_bucket_url_to_proxy(ext) == ext

        # Extraordinary: path traversal in bucket URL must not rewrite to traversal path
        traversal = "http://localhost:9000/uploads/../../etc/passwd"
        assert normalize_bucket_url_to_proxy(traversal) == traversal

    def test_isSafeImageUrl_wikimediaAllowlistAndStrictHttps(self):
        # Arrange
        from src.url_validator import is_safe_image_url

        # Act & Assert: Normal HTTPS Wikimedia Commons passes; HTTP and lookalike hosts fail
        assert is_safe_image_url("https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Test.jpg/1000px-Test.jpg") is True
        assert is_safe_image_url("http://upload.wikimedia.org/wikipedia/commons/a/ab/Test.jpg") is False
        assert is_safe_image_url("https://upload.wikimedia.org.evil.com/Test.jpg") is False


# =====================================================================
# 5. ObjectService Bucket Enforcement Tests
# =====================================================================

class TestObjectServiceBucketEnforcement:
    """Verifies that ObjectService auto-pipes external images into our bucket on create and update."""

    @patch("src.services.object_service.ensure_stored_in_bucket")
    def test_createObject_withExternalImage_pipesToBucket(self, mock_ensure, mock_db):
        # Arrange
        mock_ensure.return_value = f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/migrated_img.jpg"
        service = ObjectService(mock_db)

        object_data = {
            "object_type": "Terracotta Vessel",
            "inventory_number": "INV-S3-001",
            "date_display": "c. 400 AD",
            "date_start": 350,
            "date_end": 450,
            "images": [
                {
                    "file_url": "https://collectionapi.metmuseum.org/api/collection/v1/iiif/123/main-image",
                    "image_type": "Photograph",
                    "view_type": "Front",
                }
            ],
        }

        # Act
        created = service.create_object(object_data)

        # Assert
        assert len(created["images"]) == 1
        assert created["images"][0].file_url == f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/migrated_img.jpg"
        mock_ensure.assert_called_once()

    @patch("src.services.object_service.ensure_stored_in_bucket")
    def test_updateObject_withExternalImage_pipesToBucket(self, mock_ensure, mock_db):
        # Arrange
        service = ObjectService(mock_db)
        initial_obj = service.create_object({
            "object_type": "Coin",
            "inventory_number": "INV-S3-002",
            "date_display": "c. 500 AD",
            "date_start": 450,
            "date_end": 550,
            "images": [],
        })

        mock_ensure.return_value = f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/updated_img.jpg"

        update_payload = {
            "object_type": "Coin Updated",
            "images": [
                {
                    "file_url": "https://collectionapi.metmuseum.org/api/collection/v1/iiif/456/main-image",
                    "image_type": "Photograph",
                    "view_type": "Front",
                }
            ],
        }

        # Act
        updated = service.update_object(initial_obj["id"], update_payload)

        # Assert
        assert len(updated["images"]) == 1
        assert updated["images"][0].file_url == f"{config.MINIO_PUBLIC_URL}/{config.MINIO_BUCKET}/updated_img.jpg"


class TestListBucketKeysAndRailwayConfig:
    """Tests for list_bucket_keys pagination/error handling and Railway BUCKET/REGION env aliases."""

    def test_listBucketKeys_normalPaginated_returnsAllKeys(self):
        # Arrange
        from src.services.s3_service import list_bucket_keys

        mock_paginator = MagicMock()
        mock_paginator.paginate.return_value = [
            {"Contents": [{"Key": "met_1.jpg"}, {"Key": "met_2.jpg"}]},
            {"Contents": [{"Key": "bm_3.jpg"}]},
        ]
        mock_client = MagicMock()
        mock_client.get_paginator.return_value = mock_paginator

        with patch("src.services.s3_service.get_s3_client", return_value=mock_client):
            # Act
            keys = list_bucket_keys(bucket="images-bucket")

        # Assert
        assert keys == {"met_1.jpg", "met_2.jpg", "bm_3.jpg"}
        mock_paginator.paginate.assert_called_once_with(Bucket="images-bucket")

    def test_listBucketKeys_extraordinaryClientError_returnsEmptySet(self):
        # Arrange
        from botocore.exceptions import ClientError
        from src.services.s3_service import list_bucket_keys

        mock_client = MagicMock()
        mock_client.get_paginator.side_effect = ClientError(
            {"Error": {"Code": "NoSuchBucket", "Message": "Bucket not found"}},
            "ListObjectsV2",
        )

        with patch("src.services.s3_service.get_s3_client", return_value=mock_client):
            # Act
            keys = list_bucket_keys(bucket="missing-bucket")

        # Assert
        assert keys == set()

    def test_listBucketKeys_raiseOnError_raisesStorageError(self):
        # Arrange
        from botocore.exceptions import ClientError
        from src.exceptions import StorageError
        from src.services.s3_service import list_bucket_keys

        mock_client = MagicMock()
        mock_client.get_paginator.side_effect = ClientError(
            {"Error": {"Code": "NoSuchBucket", "Message": "Bucket not found"}},
            "ListObjectsV2",
        )

        with patch("src.services.s3_service.get_s3_client", return_value=mock_client):
            # Act & Assert
            with pytest.raises(StorageError, match="missing-bucket"):
                list_bucket_keys(bucket="missing-bucket", raise_on_error=True)

    def test_config_railwayBucketAndRegionEnvVars_areResolved(self):
        # Arrange
        from src.config import (
            resolve_s3_addressing_style,
            resolve_storage_bucket,
            resolve_storage_endpoint,
            resolve_storage_region,
        )

        railway_env = {
            "BUCKET": "images-railway-bucket",
            "REGION": "us-west-2",
            "ENDPOINT": "https://t3.storageapi.dev",
        }

        # Act & Assert
        assert resolve_storage_bucket(railway_env) == "images-railway-bucket"
        assert resolve_storage_bucket({"AWS_BUCKET_NAME": "aws-generic-bucket"}) == "aws-generic-bucket"
        assert resolve_storage_bucket({"AWS_STORAGE_BUCKET_NAME": "aws-storage-bucket"}) == "aws-storage-bucket"
        assert resolve_storage_region(railway_env) == "us-west-2"
        assert resolve_storage_endpoint(railway_env) == "https://t3.storageapi.dev"
        assert resolve_storage_endpoint({"AWS_S3_ENDPOINT_URL": "https://storage.railway.app"}) == "https://storage.railway.app"
        assert resolve_s3_addressing_style("https://t3.storageapi.dev") == "virtual"
        assert resolve_s3_addressing_style("https://storage.railway.app") == "virtual"
        assert resolve_s3_addressing_style("http://minio:9000") == "path"
        assert resolve_s3_addressing_style("https://t3.storageapi.dev", {"S3_ADDRESSING_STYLE": "path"}) == "path"
        assert resolve_storage_bucket({}) == "uploads"
        assert resolve_storage_region({}) == "auto"


class TestImageDownloadResilience:
    """Normal, Edge, and Extraordinary tests for museum CDN image downloads."""

    def test_imageAcceptHeader_normal_excludesAvifAndPrefersSupportedFormats(self):
        # Arrange & Act & Assert
        assert "image/avif" not in IMAGE_ACCEPT_HEADER
        assert "image/jpeg" in IMAGE_ACCEPT_HEADER
        assert "image/png" in IMAGE_ACCEPT_HEADER
        assert "image/webp" in IMAGE_ACCEPT_HEADER

    @patch("src.services.s3_service.requests.get")
    def test_fetchValidatedImageBytes_normalAicDomain_sendsAicUserAgentHeader(self, mock_get):
        # Arrange
        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.url = "https://www.artic.edu/iiif/2/abc/full/843,/0/default.jpg"
        ok_resp.iter_content.return_value = [b"\xff\xd8\xff\xe0\x00\x10JFIF"]
        mock_get.return_value = ok_resp

        # Act
        result = _fetch_validated_image_bytes("https://www.artic.edu/iiif/2/abc/full/843,/0/default.jpg")

        # Assert
        assert result is not None
        _, ext, mime = result
        assert ext == "jpg"
        assert mime == "image/jpeg"
        sent_headers = mock_get.call_args.kwargs["headers"]
        assert "AIC-User-Agent" in sent_headers
        assert sent_headers["Accept"] == IMAGE_ACCEPT_HEADER

    @patch("src.services.s3_service.time.sleep")
    @patch("src.services.s3_service.requests.get")
    def test_fetchValidatedImageBytes_edge429RateLimit_retriesOnceAndSucceeds(self, mock_get, mock_sleep):
        # Arrange
        rate_resp = MagicMock()
        rate_resp.status_code = 429
        rate_resp.headers = {"Retry-After": "1.5"}

        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Test.jpg"
        ok_resp.iter_content.return_value = [b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"]

        mock_get.side_effect = [rate_resp, ok_resp]

        # Act
        result = _fetch_validated_image_bytes("https://upload.wikimedia.org/wikipedia/commons/a/ab/Test.jpg")

        # Assert
        assert result is not None
        assert result[0].startswith(b"\x89PNG")
        assert mock_get.call_count == 2
        mock_sleep.assert_called_once_with(1.5)
        rate_resp.close.assert_called_once()
        ok_resp.close.assert_called_once()

    @patch("src.services.s3_service.upload_bytes_to_minio")
    @patch("src.services.s3_service.requests.get")
    def test_downloadAndStore_extraordinaryArachneOversized_retriesHeight1200AndCaches(self, mock_get, mock_upload):
        # Arrange
        oversized_resp = MagicMock()
        oversized_resp.status_code = 200
        oversized_resp.url = "https://arachne.dainst.org/data/image/12345"
        oversized_resp.iter_content.return_value = [b"\xff\xd8\xff" + b"\x00" * (MAX_FILE_SIZE_BYTES + 1)]

        resized_resp = MagicMock()
        resized_resp.status_code = 200
        resized_resp.url = "https://arachne.dainst.org/data/image/12345?height=1200"
        resized_resp.iter_content.return_value = [b"\xff\xd8\xff\xe0\x00\x10JFIF"]

        mock_get.side_effect = [oversized_resp, resized_resp]
        mock_upload.return_value = "/api/images/arachne_12345.jpg"

        # Act
        result = download_and_store_image(
            "https://arachne.dainst.org/data/image/12345",
            object_identifier="12345",
            prefix="arachne",
        )

        # Assert
        assert result == "/api/images/arachne_12345.jpg"
        assert mock_get.call_count == 2
        assert mock_get.call_args_list[1].args[0] == "https://arachne.dainst.org/data/image/12345?height=1200"
        mock_upload.assert_called_once()
