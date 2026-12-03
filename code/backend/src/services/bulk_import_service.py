"""
Bulk import: reads an Excel workbook (see bulk_upload_template.xlsx) and hands
each row to the existing ObjectService.create_object(), so it uses the same
code path as the Create Object form.

One row = one object. Header matching ignores '*' and '(...)' hints, so the
hints in the template can be reworded freely. Columns:

  Object:  Object Type* | Material | Findspot | Present Location |
           Production Location | Group | Fragment / Complete Object |
           Inventory Number | Description | Custom Caption Override |
           Image Discussions / Publications | Latitude | Longitude
  Dates:   Display Date* | Start Date Range* | End Date Range* |
           Basis / Discussion of Date
  Size:    Height | Width | Depth | Unit | Dimensions Note | Weight
  Inscr.:  Inscription Present? | Inscription 1 | Inscription 2
  Images:  Image URL | Image Source | Image Type | View Type | Source Identifier #

- Image URL: one URL, or several separated by semicolons / new lines.
- Image Type / View Type / Source Identifier #: one value applies to every
  image in the row; or give one value per URL, separated by semicolons.
- Image Source: Chicago-style citation, applied to every image in that row.
  It is matched to an existing `sources` row or created, then linked to the
  object's images after create_object runs.
- Every Image URL is downloaded into our bucket BEFORE the object is created.
  If a download fails, that row is reported under "failed" and is not created
  (instead of silently saving an external URL that later shows as unavailable).

The whole file is validated first; nothing is created if there are errors.
Objects are then created one at a time (create_object commits each), so a
mid-run failure leaves earlier objects created and is reported per row.
"""
import io
import re
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from ..models import Object, Image, Source
from ..logger import app_logger
from ..exceptions import BaseAppException
from ..url_validator import is_safe_image_url
from .object_service import ObjectService
from .s3_service import download_and_store_image, is_bucket_url

# normalized header -> internal key
COLUMNS = {
    # object
    "object type": "object_type", "material": "material", "findspot": "findspot",
    "present location": "present_location", "production location": "production_location",
    "group": "object_group", "fragment / complete object": "completeness",
    "inventory number": "inventory_number", "description": "description",
    "custom caption override": "caption",
    "image discussions / publications": "publications",
    "latitude": "latitude", "longitude": "longitude",
    # dates
    "display date": "date_display", "start date range": "date_start",
    "end date range": "date_end", "basis / discussion of date": "date_basis",
    # size
    "height": "height", "width": "width", "depth": "depth", "unit": "unit",
    "dimensions note": "dimensions_display", "weight": "weight",
    # inscriptions
    "inscription present?": "inscription_present",
    "inscription 1": "inscription_1", "inscription 2": "inscription_2",
    # images
    "image url": "image_urls", "image source": "citation",
    "image type": "image_types", "view type": "view_types",
    "source identifier #": "source_identifiers",
}
REQUIRED = {"object_type", "date_display", "date_start", "date_end"}
TEXT_FIELDS = ("object_type", "material", "findspot", "present_location", "production_location",
               "object_group", "completeness", "inventory_number", "description", "caption",
               "publications", "date_display", "date_basis", "dimensions_display", "weight",
               "inscription_1", "inscription_2")
LIMITS = (("object_type", 255), ("material", 255), ("date_display", 255), ("inventory_number", 100))
PLACEHOLDERS = {"", "yet to add", "n/a", "na", "?", "-", "none", "tbd"}
DEFAULT_IMAGE_TYPE, DEFAULT_VIEW_TYPE = "Photograph", "Front"  # same as the Create form
DEFAULT_UNIT = "cm"
YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}


def _s(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = re.sub(r"[ \t]+", " ", str(v)).strip()
    return None if s.lower() in PLACEHOLDERS else s


def _num(v: Any) -> Optional[float]:
    s = _s(v)
    return float(s.replace(",", ".")) if s is not None else None


def _int(v: Any) -> Optional[int]:
    n = _num(v)
    if n is None:
        return None
    if n != int(n):
        raise ValueError
    return int(n)


def _bool(v: Any) -> Optional[bool]:
    s = _s(v)
    if s is None:
        return None
    if s.lower() in YES:
        return True
    if s.lower() in NO:
        return False
    raise ValueError


def _split(v: Any) -> List[str]:
    """Split a multi-value cell on semicolons / new lines, dropping empty parts."""
    return [p.strip() for p in re.split(r"[;\n]+", str(v or "")) if _s(p)]


def _norm_header(h: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\*|\(.*?\)", "", str(h or ""))).strip().lower()


def parse_workbook(file_bytes: bytes) -> Tuple[List[dict], List[dict], List[dict]]:
    errors: List[dict] = []
    warnings: List[dict] = []
    try:
        wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception:
        raise BaseAppException("Could not read file. Please upload a valid .xlsx workbook.", 400)

    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        raise BaseAppException("The spreadsheet has no data rows.", 400)

    idx: Dict[int, str] = {}
    for i, h in enumerate(rows[0]):
        key = COLUMNS.get(_norm_header(h))
        if key and key not in idx.values():
            idx[i] = key
    missing = REQUIRED - set(idx.values())
    if missing:
        raise BaseAppException(
            f"Missing required column(s): {', '.join(sorted(missing))}. "
            "Headers must be in the first row of the first sheet.", 400)
    unknown = [str(h) for h in rows[0] if h and _norm_header(h) not in COLUMNS]
    if unknown:
        warnings.append({"sheet": ws.title, "row": 1,
                         "message": f"Unrecognized column(s) ignored: {', '.join(unknown)}."})

    objects: List[dict] = []
    seen_inv: Dict[str, int] = {}
    for n, raw in enumerate(rows[1:], start=2):
        r = {k: (raw[i] if i < len(raw) else None) for i, k in idx.items()}
        if all(v is None or str(v).strip() == "" for v in r.values()):
            continue
        bad_keys: set = set()

        def bad(m, key=None, n=n):
            errors.append({"sheet": ws.title, "row": n, "message": m})
            if key:
                bad_keys.add(key)

        rec: Dict[str, Any] = {k: _s(r.get(k)) for k in TEXT_FIELDS}
        for k in ("date_start", "date_end"):
            try:
                rec[k] = _int(r.get(k))
            except ValueError:
                bad(f"{k.replace('_', ' ')} must be a whole number (negative for BC).", k); rec[k] = None
        for k in ("latitude", "longitude", "height", "width", "depth"):
            try:
                rec[k] = _num(r.get(k))
            except ValueError:
                bad(f"{k} must be a number.", k); rec[k] = None
        for k in ("height", "width", "depth"):
            if rec[k] is not None and rec[k] < 0:
                bad(f"{k} cannot be negative.", k)
        rec["unit"] = _s(r.get("unit")) or DEFAULT_UNIT
        try:
            rec["inscription_present"] = _bool(r.get("inscription_present"))
        except ValueError:
            bad("Inscription Present? must be Yes, No, or blank.", "inscription_present")
            rec["inscription_present"] = None

        for k, label in (("object_type", "Object Type"), ("date_display", "Display Date"),
                         ("date_start", "Start Date Range"), ("date_end", "End Date Range")):
            if rec[k] is None and k not in bad_keys:
                bad(f"{label} is required.", k)
        if None not in (rec["date_start"], rec["date_end"]) and rec["date_start"] > rec["date_end"]:
            bad("Start Date Range is after End Date Range.")
        if rec["latitude"] is not None and not -90 <= rec["latitude"] <= 90:
            bad("Latitude must be between -90 and 90.")
        if rec["longitude"] is not None and not -180 <= rec["longitude"] <= 180:
            bad("Longitude must be between -180 and 180.")
        for k, lim in LIMITS:
            if rec[k] and len(rec[k]) > lim:
                bad(f"{k.replace('_', ' ')} exceeds {lim} characters.")
        inv = rec["inventory_number"]
        if inv:
            if inv in seen_inv:
                bad(f"Inventory Number {inv} is also used on row {seen_inv[inv]}.")
            seen_inv[inv] = n

        # ---- images -------------------------------------------------------
        urls = _split(r.get("image_urls"))
        for u in urls:
            if not (is_bucket_url(u) or (u.lower().startswith(("http://", "https://")) and is_safe_image_url(u))):
                bad(f"Image URL not allowed or not a valid link: {u}")

        def per_image(key: str, label: str, default: Optional[str]) -> List[Optional[str]]:
            vals = _split(r.get(key))
            if not vals:
                return [default] * len(urls)
            if len(vals) == 1:
                return vals * len(urls)
            if len(vals) == len(urls):
                return vals
            bad(f"{label} has {len(vals)} values but there are {len(urls)} Image URL(s); "
                "give one value (used for all) or one per URL.")
            return [default] * len(urls)

        types = per_image("image_types", "Image Type", DEFAULT_IMAGE_TYPE)
        views = per_image("view_types", "View Type", DEFAULT_VIEW_TYPE)
        idents = per_image("source_identifiers", "Source Identifier #", None)
        rec["images"] = [{"file_url": u, "image_type": t, "view_type": v, "source_identifier": s}
                         for u, t, v, s in zip(urls, types, views, idents)]

        citation = _s(r.get("citation"))
        if citation and not urls:
            warnings.append({"sheet": ws.title, "row": n, "message": "Image Source given but no Image URL; source ignored."})
        if not urls:
            warnings.append({"sheet": ws.title, "row": n, "message": "No Image URL; object will have no images."})

        objects.append({"row": n, "citation": citation if urls else None, "data": rec})
    return objects, errors, warnings


def _link_source(db: Session, object_id: int, citation: str) -> None:
    src = db.query(Source).filter(Source.citation_text == citation).first()
    if not src:
        src = Source(citation_text=citation)
        db.add(src)
        db.flush()
    db.query(Image).filter(Image.object_id == object_id).update({"source_id": src.id})
    db.commit()


def _store_images(images: List[dict], inventory_number: Optional[str]) -> Optional[str]:
    """Download every image into our bucket. Returns an error message, or None on success.
    Replaces each file_url in place with the internal bucket URL."""
    for img in images:
        stored = download_and_store_image(img["file_url"], object_identifier=inventory_number, prefix="obj")
        if not stored:
            return f"Could not download image into storage: {img['file_url']}"
        img["file_url"] = stored
    return None


def import_objects_from_excel(db: Session, file_bytes: bytes, dry_run: bool = True) -> dict:
    objects, errors, warnings = parse_workbook(file_bytes)

    inv = [o["data"]["inventory_number"] for o in objects if o["data"]["inventory_number"]]
    if inv:
        existing = {r[0] for r in db.query(Object.inventory_number)
                    .filter(Object.inventory_number.in_(inv)).all()}
        for o in objects:
            if o["data"]["inventory_number"] in existing:
                errors.append({"sheet": "Sheet", "row": o["row"], "message":
                    f"Inventory Number {o['data']['inventory_number']} already exists in the database."})

    citations = {o["citation"] for o in objects if o["citation"]}
    known = {s.citation_text for s in db.query(Source)
             .filter(Source.citation_text.in_(citations)).all()} if citations else set()

    report = {
        "dry_run": dry_run,
        "objects_count": len(objects),
        "images_count": sum(len(o["data"]["images"]) for o in objects),
        "new_sources_count": len(citations - known),
        "errors": errors, "warnings": warnings,
        "preview": [{"key": o["row"], **{k: o["data"][k] for k in
                     ("object_type", "material", "date_display", "date_start", "date_end", "inventory_number")},
                     "image_count": len(o["data"]["images"])} for o in objects[:100]],
        "created_ids": [], "failed": [],
    }
    if dry_run or errors:
        return report

    service = ObjectService(db)
    for o in objects:
        try:
            images = [dict(i) for i in o["data"]["images"]]
            problem = _store_images(images, o["data"]["inventory_number"])
            if problem:
                report["failed"].append({"row": o["row"], "message": problem})
                continue
            created = service.create_object(dict(o["data"], images=images))
            if o["citation"]:
                _link_source(db, created["id"], o["citation"])
            report["created_ids"].append(created["id"])
        except Exception as exc:  # keep going; report per-row failures
            db.rollback()
            app_logger.error("Bulk import: row failed", exc_info=True, extra={"row": o["row"]})
            report["failed"].append({"row": o["row"],
                                     "message": str(getattr(exc, "message", None) or exc)})
    report["created_count"] = len(report["created_ids"])
    return report