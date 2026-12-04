"""
Bulk import service: validates and parses an Excel (.xlsx) workbook and delegates
each row to ObjectService.create_object(), sharing the Create Object code path.

One row = one object. Header matching ignores '*' and '(...)' hints, so template
hints can be reworded freely. Columns:

  Object:  Object Type* | Material | Findspot | Present Location |
           Production Location | Group | Fragment / Complete Object |
           Inventory Number | Description | Custom Caption Override |
           Image Discussions / Publications | Latitude | Longitude
  Dates:   Display Date* | Start Date Range* | End Date Range* |
           Basis / Discussion of Date
  Size:    Height | Width | Depth | Unit | Dimensions Note | Weight
  Inscr.:  Inscription Present? | Inscription 1 | Inscription 2
  Images:  Image URL | Image Source | Image Type | View Type | Source Identifier #
"""
import io
import re
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from ..exceptions import BaseAppException
from ..logger import app_logger
from ..models import Object, Source
from ..url_validator import is_safe_image_url
from .object_service import ObjectService
from .s3_service import download_and_store_image, normalize_safe_bucket_proxy_url

# DoS & archive safety limits
ZIP_MAGIC_BYTES = b"PK\x03\x04"
MAX_IMPORT_ROWS = 1000
MAX_UNCOMPRESSED_ZIP_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_IMAGES_PER_ROW = 20

# Normalized header -> internal key
COLUMNS: Dict[str, str] = {
    # object
    "object type": "object_type",
    "material": "material",
    "findspot": "findspot",
    "present location": "present_location",
    "production location": "production_location",
    "group": "object_group",
    "fragment / complete object": "completeness",
    "inventory number": "inventory_number",
    "description": "description",
    "custom caption override": "caption",
    "image discussions / publications": "publications",
    "latitude": "latitude",
    "longitude": "longitude",
    # dates
    "display date": "date_display",
    "start date range": "date_start",
    "end date range": "date_end",
    "basis / discussion of date": "date_basis",
    # size
    "height": "height",
    "width": "width",
    "depth": "depth",
    "unit": "unit",
    "dimensions note": "dimensions_display",
    "weight": "weight",
    # inscriptions
    "inscription present?": "inscription_present",
    "inscription 1": "inscription_1",
    "inscription 2": "inscription_2",
    # images
    "image url": "image_urls",
    "image source": "citation",
    "image type": "image_types",
    "view type": "view_types",
    "source identifier #": "source_identifiers",
}

REQUIRED_FIELDS = {"object_type", "date_display", "date_start", "date_end"}
REQUIRED_LABELS = (
    ("object_type", "Object Type"),
    ("date_display", "Display Date"),
    ("date_start", "Start Date Range"),
    ("date_end", "End Date Range"),
)

TEXT_FIELDS = (
    "object_type",
    "material",
    "findspot",
    "present_location",
    "production_location",
    "object_group",
    "completeness",
    "inventory_number",
    "description",
    "caption",
    "publications",
    "date_display",
    "date_basis",
    "dimensions_display",
    "weight",
    "inscription_1",
    "inscription_2",
)

OBJECT_FIELD_LIMITS: Tuple[Tuple[str, int], ...] = (
    ("object_type", 255),
    ("material", 255),
    ("findspot", 255),
    ("present_location", 255),
    ("production_location", 255),
    ("object_group", 255),
    ("completeness", 255),
    ("inventory_number", 100),
    ("date_display", 255),
    ("dimensions_display", 255),
    ("weight", 100),
    ("unit", 20),
)

IMAGE_FIELD_LIMITS: Tuple[Tuple[str, int], ...] = (
    ("image_type", 50),
    ("view_type", 50),
    ("source_identifier", 255),
)

PLACEHOLDERS = frozenset({"", "yet to add", "n/a", "na", "?", "-", "none", "tbd"})
DEFAULT_IMAGE_TYPE = "Photograph"
DEFAULT_VIEW_TYPE = "Front"
DEFAULT_UNIT = "cm"
YES_VALUES = frozenset({"yes", "y", "true", "1"})
NO_VALUES = frozenset({"no", "n", "false", "0"})


def _clean_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    cleaned = re.sub(r"[ \t]+", " ", str(value)).strip()
    return None if cleaned.lower() in PLACEHOLDERS else cleaned


def _parse_float(value: Any) -> Optional[float]:
    cleaned = _clean_text(value)
    if cleaned is None:
        return None
    return float(cleaned.replace(",", "."))


def _parse_int(value: Any) -> Optional[int]:
    num = _parse_float(value)
    if num is None:
        return None
    if num != int(num):
        raise ValueError("Expected whole number")
    return int(num)


def _parse_bool(value: Any) -> Optional[bool]:
    cleaned = _clean_text(value)
    if cleaned is None:
        return None
    lowered = cleaned.lower()
    if lowered in YES_VALUES:
        return True
    if lowered in NO_VALUES:
        return False
    raise ValueError("Expected boolean value")


def _split_multivalue(value: Any) -> List[str]:
    """Split a multi-value cell on semicolons or newlines, dropping placeholder parts."""
    return [part.strip() for part in re.split(r"[;\n]+", str(value or "")) if _clean_text(part)]


def _normalize_header(header: Any) -> str:
    stripped = re.sub(r"\*|\(.*?\)", "", str(header or ""))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def validate_xlsx_bytes(file_bytes: bytes) -> None:
    """
    Verify OOXML ZIP magic bytes, archive structure, and decompressed size bounds
    before passing bytes to openpyxl.
    """
    if not file_bytes or not file_bytes.startswith(ZIP_MAGIC_BYTES):
        raise BaseAppException("Invalid .xlsx file format.", 400)

    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
            names = archive.namelist()
            if "xl/workbook.xml" not in names:
                raise BaseAppException("Invalid .xlsx file format.", 400)

            total_uncompressed = sum(info.file_size for info in archive.infolist())
            if total_uncompressed > MAX_UNCOMPRESSED_ZIP_BYTES:
                app_logger.warning(
                    "Bulk import rejected oversized uncompressed workbook",
                    extra={"uncompressed_bytes": total_uncompressed},
                )
                raise BaseAppException("Workbook uncompressed size exceeds safety limit.", 400)
    except BaseAppException:
        raise
    except zipfile.BadZipFile:
        app_logger.warning("Bulk import rejected corrupt zip payload", exc_info=True)
        raise BaseAppException("Invalid .xlsx file format.", 400)


def _map_headers(header_row: Tuple[Any, ...]) -> Tuple[Dict[int, str], List[str]]:
    """Map recognized column indexes and collect unrecognized non-empty headers."""
    col_index: Dict[int, str] = {}
    unknown_headers: List[str] = []
    for idx, header in enumerate(header_row):
        normalized = _normalize_header(header)
        key = COLUMNS.get(normalized)
        if key and key not in col_index.values():
            col_index[idx] = key
        elif header and normalized not in COLUMNS:
            unknown_headers.append(str(header))
    return col_index, unknown_headers


def _validate_and_normalize_image_url(raw_url: str) -> Optional[str]:
    """
    Allow either a safe internal `/api/images/<key>` proxy URL (normalized from bucket URLs
    and checked against path traversal) or a strict HTTPS SSRF-allowlisted external URL.
    """
    proxy_url = normalize_safe_bucket_proxy_url(raw_url)
    if proxy_url is not None:
        return proxy_url
    if is_safe_image_url(raw_url):
        return raw_url
    return None


def _parse_row_images(
    row_map: Dict[str, Any],
    add_error: Callable[[str, Optional[str]], None],
) -> List[dict]:
    """Validate and expand per-image URLs and metadata for a single spreadsheet row."""
    raw_urls = _split_multivalue(row_map.get("image_urls"))
    if len(raw_urls) > MAX_IMAGES_PER_ROW:
        add_error(f"Too many image URLs ({len(raw_urls)}); maximum {MAX_IMAGES_PER_ROW} per row.", "image_urls")
        raw_urls = raw_urls[:MAX_IMAGES_PER_ROW]

    validated_urls: List[str] = []
    for raw_url in raw_urls:
        safe_url = _validate_and_normalize_image_url(raw_url)
        if safe_url is None:
            add_error(f"Image URL not allowed or not a valid link: {raw_url}", "image_urls")
        else:
            validated_urls.append(safe_url)

    def resolve_per_image(key: str, label: str, default: Optional[str]) -> List[Optional[str]]:
        values = _split_multivalue(row_map.get(key))
        if not values:
            return [default] * len(validated_urls)
        if len(values) == 1:
            return values * len(validated_urls)
        if len(values) == len(validated_urls):
            return values
        add_error(
            f"{label} has {len(values)} values but there are {len(validated_urls)} Image URL(s); "
            "give one value (used for all) or one per URL.",
            key,
        )
        return [default] * len(validated_urls)

    image_types = resolve_per_image("image_types", "Image Type", DEFAULT_IMAGE_TYPE)
    view_types = resolve_per_image("view_types", "View Type", DEFAULT_VIEW_TYPE)
    source_identifiers = resolve_per_image("source_identifiers", "Source Identifier #", None)

    images: List[dict] = []
    for file_url, image_type, view_type, source_identifier in zip(
        validated_urls, image_types, view_types, source_identifiers
    ):
        image_entry = {
            "file_url": file_url,
            "image_type": image_type,
            "view_type": view_type,
            "source_identifier": source_identifier,
        }
        for field_name, max_len in IMAGE_FIELD_LIMITS:
            val = image_entry.get(field_name)
            if val and len(val) > max_len:
                add_error(f"{field_name.replace('_', ' ')} exceeds {max_len} characters.", field_name)
        images.append(image_entry)

    return images


def _parse_row(
    row_num: int,
    sheet_title: str,
    row_map: Dict[str, Any],
    seen_inventory_numbers: Dict[str, int],
    errors: List[dict],
    warnings: List[dict],
) -> dict:
    """Validate and normalize a single spreadsheet row into an object payload."""
    invalid_keys: set = set()

    def add_error(message: str, key: Optional[str] = None) -> None:
        errors.append({"sheet": sheet_title, "row": row_num, "message": message})
        if key:
            invalid_keys.add(key)

    record: Dict[str, Any] = {field: _clean_text(row_map.get(field)) for field in TEXT_FIELDS}

    for field in ("date_start", "date_end"):
        try:
            record[field] = _parse_int(row_map.get(field))
        except ValueError:
            add_error(f"{field.replace('_', ' ')} must be a whole number (negative for BC).", field)
            record[field] = None

    for field in ("latitude", "longitude", "height", "width", "depth"):
        try:
            record[field] = _parse_float(row_map.get(field))
        except ValueError:
            add_error(f"{field} must be a number.", field)
            record[field] = None

    for field in ("height", "width", "depth"):
        if record[field] is not None and record[field] < 0:
            add_error(f"{field} cannot be negative.", field)

    record["unit"] = _clean_text(row_map.get("unit")) or DEFAULT_UNIT

    try:
        record["inscription_present"] = _parse_bool(row_map.get("inscription_present"))
    except ValueError:
        add_error("Inscription Present? must be Yes, No, or blank.", "inscription_present")
        record["inscription_present"] = None

    for field, label in REQUIRED_LABELS:
        if record[field] is None and field not in invalid_keys:
            add_error(f"{label} is required.", field)

    if None not in (record["date_start"], record["date_end"]) and record["date_start"] > record["date_end"]:
        add_error("Start Date Range is after End Date Range.", "date_start")

    if record["latitude"] is not None and not -90 <= record["latitude"] <= 90:
        add_error("Latitude must be between -90 and 90.", "latitude")

    if record["longitude"] is not None and not -180 <= record["longitude"] <= 180:
        add_error("Longitude must be between -180 and 180.", "longitude")

    for field, max_len in OBJECT_FIELD_LIMITS:
        val = record.get(field)
        if val and len(val) > max_len:
            add_error(f"{field.replace('_', ' ')} exceeds {max_len} characters.", field)

    inv_num = record["inventory_number"]
    if inv_num:
        if inv_num in seen_inventory_numbers:
            add_error(
                f"Inventory Number {inv_num} is also used on row {seen_inventory_numbers[inv_num]}.",
                "inventory_number",
            )
        else:
            seen_inventory_numbers[inv_num] = row_num

    images = _parse_row_images(row_map, add_error)
    record["images"] = images

    citation = _clean_text(row_map.get("citation"))
    has_raw_urls = bool(_split_multivalue(row_map.get("image_urls")))
    if citation and not has_raw_urls:
        warnings.append(
            {"sheet": sheet_title, "row": row_num, "message": "Image Source given but no Image URL; source ignored."}
        )
    if not has_raw_urls:
        warnings.append(
            {"sheet": sheet_title, "row": row_num, "message": "No Image URL; object will have no images."}
        )

    return {
        "row": row_num,
        "sheet": sheet_title,
        "citation": citation if has_raw_urls else None,
        "data": record,
    }


def parse_workbook(file_bytes: bytes) -> Tuple[List[dict], List[dict], List[dict]]:
    validate_xlsx_bytes(file_bytes)

    errors: List[dict] = []
    warnings: List[dict] = []

    try:
        workbook = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception:
        app_logger.warning("Failed to parse uploaded workbook", exc_info=True)
        raise BaseAppException("Could not read file. Please upload a valid .xlsx workbook.", 400)

    try:
        if not workbook.worksheets:
            raise BaseAppException("The spreadsheet has no data rows.", 400)

        worksheet = workbook.worksheets[0]
        sheet_title = worksheet.title
        row_iter = worksheet.iter_rows(values_only=True)

        header_row = next(row_iter, None)
        if header_row is None:
            raise BaseAppException("The spreadsheet has no data rows.", 400)

        col_index, unknown_headers = _map_headers(header_row)
        missing_fields = REQUIRED_FIELDS - set(col_index.values())
        if missing_fields:
            raise BaseAppException(
                f"Missing required column(s): {', '.join(sorted(missing_fields))}. "
                "Headers must be in the first row of the first sheet.",
                400,
            )

        if unknown_headers:
            warnings.append(
                {
                    "sheet": sheet_title,
                    "row": 1,
                    "message": f"Unrecognized column(s) ignored: {', '.join(unknown_headers)}.",
                }
            )

        objects: List[dict] = []
        seen_inventory_numbers: Dict[str, int] = {}
        non_empty_rows = 0

        for row_num, raw_row in enumerate(row_iter, start=2):
            row_map = {key: (raw_row[idx] if idx < len(raw_row) else None) for idx, key in col_index.items()}
            if all(val is None or str(val).strip() == "" for val in row_map.values()):
                continue

            non_empty_rows += 1
            if non_empty_rows > MAX_IMPORT_ROWS:
                raise BaseAppException(f"Workbook exceeds maximum of {MAX_IMPORT_ROWS} rows.", 400)

            objects.append(
                _parse_row(
                    row_num=row_num,
                    sheet_title=sheet_title,
                    row_map=row_map,
                    seen_inventory_numbers=seen_inventory_numbers,
                    errors=errors,
                    warnings=warnings,
                )
            )

        if non_empty_rows == 0:
            raise BaseAppException("The spreadsheet has no data rows.", 400)

        return objects, errors, warnings
    finally:
        workbook.close()


def _store_images(images: List[dict], inventory_number: Optional[str]) -> Optional[str]:
    """
    Download every external image into our bucket. Returns an error message on failure,
    or None on success. Replaces each `file_url` in place with the internal proxy URL.
    """
    for img in images:
        stored_url = download_and_store_image(
            img["file_url"],
            object_identifier=inventory_number,
            prefix="obj",
        )
        if not stored_url:
            return f"Could not download image into storage: {img['file_url']}"
        img["file_url"] = stored_url
    return None


def import_objects_from_excel(db: Session, file_bytes: bytes, dry_run: bool = True) -> dict:
    objects, errors, warnings = parse_workbook(file_bytes)

    inventory_numbers = [obj["data"]["inventory_number"] for obj in objects if obj["data"]["inventory_number"]]
    if inventory_numbers:
        existing_invs = {
            row[0]
            for row in db.query(Object.inventory_number)
            .filter(Object.inventory_number.in_(inventory_numbers))
            .all()
        }
        for obj in objects:
            inv = obj["data"]["inventory_number"]
            if inv in existing_invs:
                errors.append(
                    {
                        "sheet": obj["sheet"],
                        "row": obj["row"],
                        "message": f"Inventory Number {inv} already exists in the database.",
                    }
                )

    citations = {obj["citation"] for obj in objects if obj["citation"]}
    known_citations = (
        {
            src.citation_text
            for src in db.query(Source).filter(Source.citation_text.in_(citations)).all()
        }
        if citations
        else set()
    )

    report = {
        "dry_run": dry_run,
        "objects_count": len(objects),
        "images_count": sum(len(obj["data"]["images"]) for obj in objects),
        "new_sources_count": len(citations - known_citations),
        "errors": errors,
        "warnings": warnings,
        "preview": [
            {
                "key": obj["row"],
                **{
                    field: obj["data"][field]
                    for field in ("object_type", "material", "date_display", "date_start", "date_end", "inventory_number")
                },
                "image_count": len(obj["data"]["images"]),
            }
            for obj in objects[:100]
        ],
        "created_ids": [],
        "failed": [],
        "created_count": 0,
    }

    if dry_run or errors:
        app_logger.info(
            "Bulk import validation completed",
            extra={
                "dry_run": dry_run,
                "objects_count": len(objects),
                "errors_count": len(errors),
                "warnings_count": len(warnings),
            },
        )
        return report

    service = ObjectService(db)
    for obj in objects:
        try:
            images = [dict(img) for img in obj["data"]["images"]]
            problem = _store_images(images, obj["data"]["inventory_number"])
            if problem:
                report["failed"].append({"row": obj["row"], "message": problem})
                continue

            if obj["citation"]:
                for img in images:
                    img["source_citation"] = obj["citation"]

            created = service.create_object(dict(obj["data"], images=images))
            report["created_ids"].append(created["id"])
        except Exception as exc:
            db.rollback()
            app_logger.error("Bulk import row failed", exc_info=True, extra={"row": obj["row"]})
            safe_message = (
                exc.message
                if isinstance(exc, BaseAppException)
                else "Failed to import row due to an internal error."
            )
            report["failed"].append({"row": obj["row"], "message": safe_message})

    report["created_count"] = len(report["created_ids"])
    app_logger.info(
        "Bulk import completed",
        extra={
            "dry_run": dry_run,
            "objects_count": len(objects),
            "created_count": report["created_count"],
            "failed_count": len(report["failed"]),
        },
    )
    return report
