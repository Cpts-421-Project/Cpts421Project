"""
Admin-triggered open-access museum discovery and import service.
Queries predefined public museum APIs with editable keywords & date ranges,
populates full 2_excel scholarly metadata, prevents duplicates, and stages
imported records in the pending Review Queue.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

import requests  # Retained for module-level test patching and shared HTTP session usage
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from ..config import config
from ..exceptions import BaseAppException, EntityNotFoundError, ValidationError
from ..logger import app_logger
from ..models import DiscoveryKeyword, Image, Object, RejectedArtifact, Source, Tag
from ..schemas import (
    DiscoveryCandidate,
    DiscoveryRejectItem,
    DiscoverySearchRequest,
    DiscoverySearchResponse,
)
from ..url_validator import is_safe_image_url
from .museums import (
    ADAPTERS,
    COORDINATE_RULES,
    DEFAULT_DATE_END,
    DEFAULT_DATE_START,
    DEFAULT_KEYWORDS,
    DEFAULT_LIMIT_PER_MUSEUM,
    FILLED_FIELD_KEYS,
    MAX_DEFERRED_WAIT_SECONDS,
    MAX_PAGES_PER_KEYWORD,
    PREDEFINED_MUSEUMS,
    RECOVERY_ADAPTER_ORDER,
    USER_AGENT,
    ArachneMuseumAdapter,
    ArtInstituteChicagoAdapter,
    AshmoleanMuseumAdapter,
    BaseMuseumAdapter,
    BritishMuseumAdapter,
    CapitolineMuseumAdapter,
    ClevelandMuseumAdapter,
    EdhEpigraphicAdapter,
    ExistingArtifactIndex,
    LouvreMuseumAdapter,
    MannMuseumAdapter,
    MetMuseumAdapter,
    ProgressCallback,
    TransientApiLagError,
    VamMuseumAdapter,
    VaticanMuseumAdapter,
    WikidataCollectionAdapter,
    _apply_worker_score,
    _clean_text,
    _coerce_float,
    _coerce_int,
    _dates_overlap,
    _dedupe_tags,
    _emit_progress,
    _finalize_candidate,
    _finalize_ranked_pool,
    _request_json,
    _sanitize_https_url,
    count_filled_fields,
    filter_unique_safe_urls,
    get_recovery_adapter_order,
    infer_completeness,
    infer_coordinates,
    strip_html,
)
from .object_service import ObjectService
from .rejection_service import RejectionService
from .s3_service import download_and_store_image, is_bucket_url
from .worker_depiction_scorer import WORKER_SEARCH_PRESETS

MAX_SAVED_KEYWORDS = 200


class MuseumDiscoveryService:
    """Orchestrates discovery searches and duplicate-safe imports into the Review Queue."""

    def __init__(self, db: Session):
        self.db = db

    def get_saved_keywords(self) -> List[str]:
        """Return persisted discovery keywords ordered alphabetically, bootstrapping defaults if empty."""
        rows = self.db.query(DiscoveryKeyword).order_by(DiscoveryKeyword.id.asc()).all()
        if not rows:
            for default_kw in DEFAULT_KEYWORDS:
                self.db.add(DiscoveryKeyword(keyword=default_kw, is_default=True))
            try:
                self.db.commit()
            except IntegrityError:
                self.db.rollback()
            rows = self.db.query(DiscoveryKeyword).order_by(DiscoveryKeyword.id.asc()).all()
        return sorted((row.keyword for row in rows), key=lambda kw: (kw.lower(), kw))

    def add_keyword(self, raw_keyword: str) -> Dict[str, Any]:
        """Persist a new discovery keyword case-insensitively with bounded capacity."""
        self.get_saved_keywords()
        clean = _clean_text(raw_keyword)
        if not clean or len(clean) > 80:
            raise ValidationError("Keyword must be between 1 and 80 characters.")

        existing = (
            self.db.query(DiscoveryKeyword)
            .filter(func.lower(DiscoveryKeyword.keyword) == clean.lower())
            .first()
        )
        if existing:
            return {
                "keyword": existing.keyword,
                "keywords": self.get_saved_keywords(),
                "created": False,
            }

        current_count = self.db.query(func.count(DiscoveryKeyword.id)).scalar() or 0
        if current_count >= MAX_SAVED_KEYWORDS:
            raise ValidationError(f"Maximum of {MAX_SAVED_KEYWORDS} saved keywords reached.")

        self.db.add(DiscoveryKeyword(keyword=clean, is_default=False))
        try:
            self.db.commit()
            created = True
            saved_kw = clean
        except IntegrityError:
            self.db.rollback()
            created = False
            fallback = (
                self.db.query(DiscoveryKeyword)
                .filter(func.lower(DiscoveryKeyword.keyword) == clean.lower())
                .first()
            )
            saved_kw = fallback.keyword if fallback else clean

        return {
            "keyword": saved_kw,
            "keywords": self.get_saved_keywords(),
            "created": created,
        }

    def save_keywords(self, keywords: List[str]) -> List[str]:
        """Idempotently persist any new keywords used in a discovery search."""
        existing_words = self.get_saved_keywords()
        existing_lower = {kw.lower() for kw in existing_words}
        current_count = len(existing_words)
        added_any = False

        for raw in keywords:
            clean = _clean_text(raw)
            if not clean or len(clean) > 80 or clean.lower() in existing_lower:
                continue
            if current_count >= MAX_SAVED_KEYWORDS:
                break
            self.db.add(DiscoveryKeyword(keyword=clean, is_default=False))
            existing_lower.add(clean.lower())
            current_count += 1
            added_any = True

        if added_any:
            try:
                self.db.commit()
            except IntegrityError:
                self.db.rollback()

        return self.get_saved_keywords()

    def delete_keyword(self, raw_keyword: str) -> bool:
        """Remove a saved discovery keyword case-insensitively."""
        clean = _clean_text(raw_keyword)
        if not clean:
            return False
        existing = (
            self.db.query(DiscoveryKeyword)
            .filter(func.lower(DiscoveryKeyword.keyword) == clean.lower())
            .first()
        )
        if not existing:
            return False
        self.db.delete(existing)
        self.db.commit()
        return True

    def list_museums(self) -> List[Dict[str, Any]]:
        """Return configured predefined museum specifications with persisted discovery keywords."""
        saved_keywords = self.get_saved_keywords()
        return [
            {**adapter.to_museum_spec(), "default_keywords": list(saved_keywords)}
            for adapter in ADAPTERS.values()
            if adapter.is_configured()
        ]

    @staticmethod
    def list_presets() -> List[Dict[str, Any]]:
        """Return curated ancient-worker depiction keyword presets with alphabetical keywords."""
        return [
            {
                **preset,
                "keywords": sorted(preset["keywords"], key=lambda kw: (kw.lower(), kw)),
            }
            for preset in WORKER_SEARCH_PRESETS
        ]

    def prepare_discovery(self, request: DiscoverySearchRequest) -> ExistingArtifactIndex:
        """Persist new search keywords (when enabled) and snapshot the deduplication index before streaming."""
        if request.save_keywords:
            self.save_keywords(request.keywords)
        return ExistingArtifactIndex(self.db)

    @staticmethod
    def discover_with_index(
        request: DiscoverySearchRequest,
        index: ExistingArtifactIndex,
        *,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """Query selected predefined museums using a prepared index and emit live progress."""
        all_candidates: List[Dict[str, Any]] = []
        reports: List[Dict[str, Any]] = []
        total_duplicates = 0
        total_rejected = 0
        total_filtered_non_worker = 0
        total_museums = len(request.museums)

        location_suffix = f" (Location: {request.location})" if request.location else ""
        _emit_progress(progress_callback, {
            "type": "search_started",
            "museums": [
                {"museum_id": mid, "museum_name": ADAPTERS[mid].museum_name}
                for mid in request.museums
            ],
            "total_museums": total_museums,
            "total_keywords": len(request.keywords),
            "limit_per_museum": request.limit_per_museum,
            "search_mode": request.search_mode,
            "location": request.location,
            "message": f"Starting discovery across {total_museums} museum(s)...{location_suffix}",
        })

        museum_queue = deque(
            (museum_idx, museum_id, 0, 0.0)
            for museum_idx, museum_id in enumerate(request.museums, start=1)
        )
        while museum_queue:
            if cancel_event and cancel_event.is_set():
                break

            now = time.monotonic()
            ready_pos: Optional[int] = None
            earliest_not_before = museum_queue[0][3]
            for pos, entry in enumerate(museum_queue):
                if entry[3] <= now:
                    ready_pos = pos
                    break
                if entry[3] < earliest_not_before:
                    earliest_not_before = entry[3]

            if ready_pos is None:
                wait_seconds = min(max(0.0, earliest_not_before - now), MAX_DEFERRED_WAIT_SECONDS)
                if wait_seconds > 0:
                    if cancel_event is not None:
                        if cancel_event.wait(wait_seconds):
                            break
                    else:
                        time.sleep(wait_seconds)
                ready_pos = 0

            if ready_pos > 0:
                museum_queue.rotate(-ready_pos)
            museum_idx, museum_id, attempts, _not_before = museum_queue.popleft()

            adapter = ADAPTERS[museum_id]
            _emit_progress(progress_callback, {
                "type": "museum_started",
                "museum_id": museum_id,
                "museum_name": adapter.museum_name,
                "museum_index": museum_idx,
                "total_museums": total_museums,
                "total_keywords": len(request.keywords),
                "message": (
                    f"Retrying {adapter.museum_name} ({museum_idx}/{total_museums})..."
                    if attempts > 0
                    else f"Connecting to {adapter.museum_name} ({museum_idx}/{total_museums})..."
                ),
            })
            try:
                if not adapter.is_configured():
                    err_msg = (
                        f"{adapter.museum_name} is not configured "
                        f"(missing {adapter.api_key_env_var})."
                    )
                    reports.append({
                        "museum_id": museum_id,
                        "museum_name": adapter.museum_name,
                        "fetched_count": 0,
                        "new_count": 0,
                        "duplicates_skipped": 0,
                        "rejected_skipped": 0,
                        "filtered_non_worker": 0,
                        "error": err_msg,
                    })
                    _emit_progress(progress_callback, {
                        "type": "museum_completed",
                        "museum_id": museum_id,
                        "museum_name": adapter.museum_name,
                        "museum_index": museum_idx,
                        "total_museums": total_museums,
                        "fetched_count": 0,
                        "new_count": 0,
                        "duplicates_skipped": 0,
                        "rejected_skipped": 0,
                        "filtered_non_worker": 0,
                        "error": err_msg,
                        "message": err_msg,
                    })
                    continue

                found, fetched, dupes, rejected, filtered_non_worker = adapter.discover(
                    keywords=request.keywords,
                    date_start=request.date_start,
                    date_end=request.date_end,
                    limit=request.limit_per_museum,
                    index=index,
                    progress_callback=progress_callback,
                    cancel_event=cancel_event,
                    search_mode=request.search_mode,
                    min_worker_score=request.min_worker_score,
                    location=request.location,
                )
                all_candidates.extend(found)
                total_duplicates += dupes
                total_rejected += rejected
                total_filtered_non_worker += filtered_non_worker
                reports.append({
                    "museum_id": museum_id,
                    "museum_name": adapter.museum_name,
                    "fetched_count": fetched,
                    "new_count": len(found),
                    "duplicates_skipped": dupes,
                    "rejected_skipped": rejected,
                    "filtered_non_worker": filtered_non_worker,
                    "error": None,
                })
                _emit_progress(progress_callback, {
                    "type": "museum_completed",
                    "museum_id": museum_id,
                    "museum_name": adapter.museum_name,
                    "museum_index": museum_idx,
                    "total_museums": total_museums,
                    "fetched_count": fetched,
                    "new_count": len(found),
                    "duplicates_skipped": dupes,
                    "rejected_skipped": rejected,
                    "filtered_non_worker": filtered_non_worker,
                    "error": None,
                    "message": (
                        f"{adapter.museum_name}: finished — {len(found)} new, "
                        f"{dupes} previously rejected ({fetched} checked)"
                    ),
                })
            except TransientApiLagError as exc:
                if attempts == 0:
                    _emit_progress(progress_callback, {
                        "type": "museum_deferred",
                        "museum_id": museum_id,
                        "museum_name": adapter.museum_name,
                        "museum_index": museum_idx,
                        "total_museums": total_museums,
                        "retry_after": exc.retry_after,
                        "message": f"{adapter.museum_name} is lagging or rate-limited — moving to next museum and retrying later...",
                    })
                    museum_queue.append((museum_idx, museum_id, 1, time.monotonic() + exc.retry_after))
                    continue

                app_logger.warning(
                    "Museum discovery failed for %s after retry: %s",
                    museum_id,
                    exc,
                    exc_info=True,
                )
                err_msg = f"Failed querying {adapter.museum_name}: {exc}"
                reports.append({
                    "museum_id": museum_id,
                    "museum_name": adapter.museum_name,
                    "fetched_count": 0,
                    "new_count": 0,
                    "duplicates_skipped": 0,
                    "rejected_skipped": 0,
                    "filtered_non_worker": 0,
                    "error": err_msg,
                })
                _emit_progress(progress_callback, {
                    "type": "museum_completed",
                    "museum_id": museum_id,
                    "museum_name": adapter.museum_name,
                    "museum_index": museum_idx,
                    "total_museums": total_museums,
                    "fetched_count": 0,
                    "new_count": 0,
                    "duplicates_skipped": 0,
                    "rejected_skipped": 0,
                    "filtered_non_worker": 0,
                    "error": err_msg,
                    "message": err_msg,
                })
            except Exception as exc:
                app_logger.warning(
                    "Museum discovery failed for %s: %s",
                    museum_id,
                    exc,
                    exc_info=True,
                )
                err_msg = f"Failed querying {adapter.museum_name}: {exc}"
                reports.append({
                    "museum_id": museum_id,
                    "museum_name": adapter.museum_name,
                    "fetched_count": 0,
                    "new_count": 0,
                    "duplicates_skipped": 0,
                    "rejected_skipped": 0,
                    "filtered_non_worker": 0,
                    "error": err_msg,
                })
                _emit_progress(progress_callback, {
                    "type": "museum_completed",
                    "museum_id": museum_id,
                    "museum_name": adapter.museum_name,
                    "museum_index": museum_idx,
                    "total_museums": total_museums,
                    "fetched_count": 0,
                    "new_count": 0,
                    "duplicates_skipped": 0,
                    "rejected_skipped": 0,
                    "filtered_non_worker": 0,
                    "error": err_msg,
                    "message": err_msg,
                })

        if request.search_mode == "worker_depictions":
            all_candidates.sort(
                key=lambda c: (
                    -c.get("worker_relevance_score", 0),
                    -c.get("filled_fields_count", 0),
                    (c.get("object_type") or "").lower(),
                    c.get("museum_id", ""),
                )
            )
        else:
            all_candidates.sort(key=lambda c: ((c.get("object_type") or "").lower(), c.get("museum_id", "")))

        result = {
            "candidates": all_candidates,
            "total_new": len(all_candidates),
            "total_duplicates_skipped": total_duplicates,
            "total_rejected_skipped": total_rejected,
            "total_filtered_non_worker": total_filtered_non_worker,
            "search_mode": request.search_mode,
            "museum_reports": reports,
        }
        if not (cancel_event and cancel_event.is_set()):
            serialized_result = DiscoverySearchResponse.model_validate(result).model_dump(mode="json")
            _emit_progress(progress_callback, {
                "type": "complete",
                "total_new": serialized_result["total_new"],
                "total_duplicates_skipped": serialized_result["total_duplicates_skipped"],
                "total_rejected_skipped": serialized_result["total_rejected_skipped"],
                "total_filtered_non_worker": serialized_result["total_filtered_non_worker"],
                "search_mode": serialized_result["search_mode"],
                "result": serialized_result,
                "message": (
                    f"Discovery complete: {serialized_result['total_new']} new artifact(s) found, "
                    f"{serialized_result['total_duplicates_skipped']} previously rejected."
                ),
            })
        return result

    def discover(
        self,
        request: DiscoverySearchRequest,
        *,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """Persist new search keywords, query selected predefined museums, and skip duplicates."""
        index = self.prepare_discovery(request)
        return self.discover_with_index(
            request,
            index,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )

    def _get_or_create_source(self, citation_text: str) -> Source:
        clean = citation_text.strip()
        existing = self.db.query(Source).filter(Source.citation_text == clean).first()
        if existing:
            return existing
        source = Source(citation_text=clean)
        self.db.add(source)
        self.db.flush()
        return source

    def _get_or_create_tag(self, tag_name: str) -> Tag:
        clean = tag_name.strip()
        existing = self.db.query(Tag).filter(func.lower(Tag.tag_name) == clean.lower()).first()
        if existing:
            return existing
        tag = Tag(tag_name=clean)
        self.db.add(tag)
        self.db.flush()
        return tag

    def import_candidates(self, candidates: List[DiscoveryCandidate]) -> Dict[str, Any]:
        """Persist selected non-duplicate candidates as pending review objects."""
        index = ExistingArtifactIndex(self.db)
        imported_objects: List[Dict[str, Any]] = []
        skipped_inventory_numbers: List[str] = []
        errors: List[str] = []
        duplicates_skipped = 0
        failed_count = 0

        storage_configured = bool(config.MINIO_ENDPOINT and config.MINIO_ACCESS_KEY)

        for cand in candidates:
            if index.contains(
                museum_id=cand.museum_id,
                inventory_number=cand.inventory_number,
                source_record_id=cand.source_record_id,
                external_url=cand.external_url,
                object_type=cand.object_type,
                present_location=cand.present_location,
                date_display=cand.date_display,
            ):
                duplicates_skipped += 1
                if cand.inventory_number:
                    skipped_inventory_numbers.append(cand.inventory_number)
                continue

            try:
                with self.db.begin_nested():
                    db_obj = Object(
                        object_type=cand.object_type[:255],
                        material=cand.material[:255] if cand.material else None,
                        findspot=cand.findspot[:255] if cand.findspot else None,
                        present_location=cand.present_location[:255] if cand.present_location else None,
                        production_location=cand.production_location[:255] if cand.production_location else None,
                        latitude=cand.latitude,
                        longitude=cand.longitude,
                        inventory_number=cand.inventory_number[:100] if cand.inventory_number else None,
                        description=cand.description,
                        date_display=cand.date_display[:255],
                        date_start=cand.date_start,
                        date_end=cand.date_end,
                        date_basis=cand.date_basis,
                        width=cand.width,
                        height=cand.height,
                        depth=cand.depth,
                        unit=(cand.unit or "cm")[:20],
                        dimensions_display=cand.dimensions_display[:255] if cand.dimensions_display else None,
                        weight=cand.weight[:100] if cand.weight else None,
                        completeness=cand.completeness[:255] if cand.completeness else None,
                        inscription_present=cand.inscription_present,
                        inscription_1=cand.inscription_1,
                        inscription_2=cand.inscription_2,
                        object_group=cand.object_group[:255] if cand.object_group else None,
                        publications=cand.publications,
                        external_url=cand.external_url[:500] if cand.external_url else None,
                        review_status="pending",
                    )
                    self.db.add(db_obj)
                    self.db.flush()

                    primary_img_record: Optional[Image] = None
                    for seq, img_in in enumerate(cand.images[:3], start=1):
                        stored_url = ""
                        if img_in.file_url:
                            if storage_configured:
                                cached = download_and_store_image(
                                    img_in.file_url,
                                    object_identifier=cand.inventory_number or db_obj.id,
                                    prefix=cand.museum_id,
                                )
                                if cached:
                                    stored_url = cached
                                elif is_safe_image_url(img_in.file_url):
                                    app_logger.warning(
                                        "Could not cache image into bucket for %s; preserving validated museum image URL",
                                        cand.inventory_number or db_obj.id,
                                        extra={"url": img_in.file_url, "museum_id": cand.museum_id},
                                    )
                                    stored_url = img_in.file_url
                            elif is_safe_image_url(img_in.file_url):
                                stored_url = img_in.file_url

                        source_id = None
                        if img_in.source_citation and img_in.source_citation.strip():
                            source = self._get_or_create_source(img_in.source_citation)
                            source_id = source.id

                        db_img = Image(
                            object_id=db_obj.id,
                            source_id=source_id,
                            image_type=(img_in.image_type or "Colour photo")[:50],
                            view_type=(img_in.view_type or "Full")[:50],
                            image_sequence=img_in.image_sequence or seq,
                            source_identifier=img_in.source_identifier[:255] if img_in.source_identifier else None,
                            file_url=stored_url,
                        )
                        self.db.add(db_img)
                        if primary_img_record is None:
                            primary_img_record = db_img

                    self.db.flush()
                    if primary_img_record is not None and cand.tags:
                        attached_lower: Set[str] = set()
                        for raw_tag in cand.tags:
                            clean_tag = raw_tag.strip()
                            if not clean_tag or clean_tag.lower() in attached_lower:
                                continue
                            attached_lower.add(clean_tag.lower())
                            tag_model = self._get_or_create_tag(clean_tag)
                            if tag_model not in primary_img_record.tags:
                                primary_img_record.tags.append(tag_model)

                index.register(
                    museum_id=cand.museum_id,
                    inventory_number=cand.inventory_number,
                    source_record_id=cand.source_record_id,
                    external_url=cand.external_url,
                    object_type=cand.object_type,
                    present_location=cand.present_location,
                    date_display=cand.date_display,
                )
                imported_objects.append({
                    "id": db_obj.id,
                    "object_type": db_obj.object_type,
                    "inventory_number": db_obj.inventory_number,
                    "present_location": db_obj.present_location,
                    "review_status": db_obj.review_status,
                })
            except IntegrityError:
                duplicates_skipped += 1
                if cand.inventory_number:
                    skipped_inventory_numbers.append(cand.inventory_number)
            except Exception as exc:
                failed_count += 1
                app_logger.warning("Failed importing candidate %s: %s", cand.inventory_number, exc, exc_info=True)
                errors.append(f"Failed importing '{cand.object_type}': {exc}")

        self.db.commit()
        return {
            "imported_count": len(imported_objects),
            "duplicates_skipped": duplicates_skipped,
            "failed_count": failed_count,
            "imported_objects": imported_objects,
            "skipped_inventory_numbers": skipped_inventory_numbers,
            "errors": errors,
        }

    def reject_candidates(self, candidates: List[DiscoveryRejectItem]) -> Dict[str, Any]:
        """Persist rejected discovery candidates so future searches skip them."""
        rejection_service = RejectionService(self.db)
        rejected_count = 0
        already_rejected_count = 0
        rows_by_id: Dict[int, RejectedArtifact] = {}

        try:
            for cand in candidates:
                row, created = rejection_service.record_rejection(
                    museum_id=cand.museum_id,
                    source_record_id=cand.source_record_id,
                    inventory_number=cand.inventory_number,
                    external_url=cand.external_url,
                    object_type=cand.object_type,
                    present_location=cand.present_location,
                    date_display=cand.date_display,
                    commit=False,
                )
                if row is not None:
                    rows_by_id[row.id] = row
                if created:
                    rejected_count += 1
                else:
                    already_rejected_count += 1

            self.db.commit()
            for row in rows_by_id.values():
                self.db.refresh(row)

            rejected_items = [
                {
                    "id": row.id,
                    "museum_id": row.museum_id,
                    "source_record_id": row.source_record_id,
                    "inventory_number": row.inventory_number,
                    "external_url": row.external_url,
                    "object_type": row.object_type,
                    "present_location": row.present_location,
                    "date_display": row.date_display,
                }
                for row in rows_by_id.values()
            ]
            return {
                "rejected_count": rejected_count,
                "already_rejected_count": already_rejected_count,
                "rejected_items": rejected_items,
            }
        except SQLAlchemyError:
            self.db.rollback()
            app_logger.error("Failed persisting rejected discovery candidates", exc_info=True)
            raise BaseAppException("Internal database error saving rejected artifacts", 500)

    def unreject_artifact(self, rejected_id: int) -> None:
        """Remove a persisted rejection tombstone by ID so an artifact can be discovered again."""
        try:
            deleted = RejectionService(self.db).delete_by_id(rejected_id)
        except SQLAlchemyError:
            raise BaseAppException("Internal database error removing rejection", 500)
        if not deleted:
            raise EntityNotFoundError("RejectedArtifact", rejected_id)

    @staticmethod
    def _filter_unique_safe_urls(urls: List[Optional[str]], limit: int = 3) -> List[str]:
        return filter_unique_safe_urls(urls, limit=limit)

    def _infer_recovery_urls(self, obj: Object, sorted_images: List[Image]) -> Tuple[List[str], str]:
        """Infer SSRF-validated museum image URLs via registered museum adapters."""
        source_ids = [
            (img.source_identifier or "").strip()
            for img in sorted_images
            if (img.source_identifier or "").strip()
        ]
        recovery_order = get_recovery_adapter_order()
        ordered_keys = [k for k in recovery_order if k in ADAPTERS] + [
            k for k in ADAPTERS if k not in recovery_order
        ]
        for key in ordered_keys:
            recovered = ADAPTERS[key].recover_images(obj, source_ids)
            if recovered:
                return recovered, key
        return [], "obj"

    def recover_object_images(self, object_id: int) -> dict:
        """
        Recover missing image URLs for an existing object from its museum provenance,
        caching into S3 when available or falling back to validated allowlisted HTTPS URLs.
        """
        obj = (
            self.db.query(Object)
            .options(
                joinedload(Object.images).joinedload(Image.source),
                joinedload(Object.images).joinedload(Image.tags),
            )
            .filter(Object.id == object_id)
            .first()
        )
        if not obj:
            raise EntityNotFoundError("Object", object_id)

        sorted_images = sorted(
            obj.images or [],
            key=lambda img: (
                img.image_sequence is None,
                img.image_sequence or 0,
                img.id or 0,
            ),
        )
        missing_images = [img for img in sorted_images if not (img.file_url or "").strip()]
        external_images = [
            img for img in sorted_images
            if (img.file_url or "").strip() and not is_bucket_url(img.file_url)
        ]
        if sorted_images and not missing_images and not external_images:
            return ObjectService(self.db).get_by_id(object_id)

        storage_configured = bool(config.MINIO_ENDPOINT and config.MINIO_ACCESS_KEY)
        changed = False

        if storage_configured and external_images:
            for img in external_images:
                if is_safe_image_url(img.file_url):
                    cached = download_and_store_image(
                        img.file_url,
                        object_identifier=obj.inventory_number or obj.id,
                        prefix="obj",
                    )
                    if cached:
                        img.file_url = cached
                        changed = True

        still_external = [
            img for img in external_images
            if not is_bucket_url(img.file_url)
        ]

        if missing_images or not sorted_images or still_external:
            recovered_urls, prefix = self._infer_recovery_urls(obj, sorted_images)
            if recovered_urls:
                final_urls: List[str] = []
                for url in recovered_urls[:3]:
                    resolved_url = url
                    if storage_configured:
                        cached = download_and_store_image(
                            url,
                            object_identifier=obj.inventory_number or obj.id,
                            prefix=prefix,
                        )
                        if cached:
                            resolved_url = cached
                        else:
                            app_logger.warning(
                                "Could not cache recovered image into bucket for object %s; preserving validated museum URL",
                                obj.id,
                                extra={"url": url},
                            )
                    final_urls.append(resolved_url)

                if missing_images:
                    for img, rec_url in zip(missing_images, final_urls):
                        img.file_url = rec_url
                        changed = True
                elif not sorted_images:
                    for seq, rec_url in enumerate(final_urls, start=1):
                        self.db.add(
                            Image(
                                object_id=obj.id,
                                image_type="Colour photo",
                                view_type="Front" if seq == 1 else f"View {seq}",
                                image_sequence=seq,
                                file_url=rec_url,
                            )
                        )
                    changed = True
                elif still_external:
                    for img, rec_url in zip(still_external, final_urls):
                        if is_bucket_url(rec_url):
                            img.file_url = rec_url
                            changed = True

        if changed:
            self.db.commit()
            self.db.expire_all()

        return ObjectService(self.db).get_by_id(object_id)
