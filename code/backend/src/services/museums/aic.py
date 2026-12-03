"""The Art Institute of Chicago Public Collection API v1 adapter."""
from __future__ import annotations

import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from ...url_validator import is_safe_image_url
from .base import (
    MAX_PAGES_PER_KEYWORD,
    USER_AGENT,
    BaseMuseumAdapter,
    ExistingArtifactIndex,
    ProgressCallback,
    _apply_worker_score,
    _clean_text,
    _coerce_float,
    _coerce_int,
    _dates_overlap,
    _emit_progress,
    _finalize_candidate,
    _finalize_ranked_pool,
    _matches_location,
    _parse_location_terms,
    _request_json,
    filter_unique_safe_urls,
    infer_completeness,
    strip_html,
)
from ..worker_depiction_scorer import prepare_worker_keywords


class ArtInstituteChicagoAdapter(BaseMuseumAdapter):
    """Adapter for The Art Institute of Chicago Public Collection API v1."""

    museum_id: MuseumKey = "aic"
    museum_name = "Art Institute of Chicago"
    present_location = "The Art Institute of Chicago, Chicago"
    description = "AIC Public Collection API v1 + IIIF Image Service (public domain works)."
    search_url = "https://api.artic.edu/api/v1/artworks/search"
    fields = [
        "id",
        "title",
        "artwork_type_title",
        "medium_display",
        "dimensions",
        "dimensions_detail",
        "date_display",
        "date_start",
        "date_end",
        "place_of_origin",
        "main_reference_number",
        "description",
        "short_description",
        "inscriptions",
        "publication_history",
        "provenance_text",
        "credit_line",
        "image_id",
        "alt_image_ids",
        "term_titles",
        "subject_titles",
        "classification_titles",
        "category_titles",
        "thumbnail",
        "style_title",
        "is_public_domain",
    ]

    def discover(
        self,
        keywords: List[str],
        date_start: int,
        date_end: int,
        limit: int,
        index: ExistingArtifactIndex,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        search_mode: str = "broad",
        min_worker_score: int = 35,
        location: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int, int, int, int]:
        candidates: List[Dict[str, Any]] = []
        pool: List[Dict[str, Any]] = []
        fetched_count = 0
        duplicates_skipped = 0
        rejected_skipped = 0
        filtered_non_worker = 0
        worker_focused = search_mode == "worker_depictions"
        location_terms = _parse_location_terms(location)
        search_keywords = (
            prepare_worker_keywords(keywords, worker_focused=True)[:15]
            if worker_focused
            else list(keywords)
        )
        pool_cap = min(limit * 3, 45) if worker_focused else limit
        per_kw_cap = max(3, limit) if (worker_focused and len(search_keywords) > 1) else pool_cap
        page_limit = min(limit * 2, 25)
        total_keywords = len(search_keywords)
        evaluated_keys: Set[str] = set()

        for kw_idx, kw in enumerate(search_keywords, start=1):
            if cancel_event and cancel_event.is_set():
                break
            if (len(pool) if worker_focused else len(candidates)) >= pool_cap:
                break
            _emit_progress(progress_callback, {
                "type": "keyword_searching",
                "museum_id": self.museum_id,
                "museum_name": self.museum_name,
                "keyword": kw,
                "keyword_index": kw_idx,
                "total_keywords": total_keywords,
                "fetched_count": fetched_count,
                "new_count": len(pool) if worker_focused else len(candidates),
                "duplicates_skipped": duplicates_skipped,
                "rejected_skipped": rejected_skipped,
                "filtered_non_worker": filtered_non_worker,
                "message": f'{self.museum_name}: searching "{kw}" ({kw_idx}/{total_keywords})',
            })
            seen_page_ids: Set[str] = set()
            kw_added = 0
            for page in range(1, MAX_PAGES_PER_KEYWORD + 1):
                if cancel_event and cancel_event.is_set():
                    break
                if (len(pool) if worker_focused else len(candidates)) >= pool_cap or (worker_focused and kw_added >= per_kw_cap):
                    break
                filters: List[Dict[str, Any]] = [
                    {"range": {"date_start": {"lte": date_end}}},
                    {"range": {"date_end": {"gte": date_start}}},
                    {"term": {"is_public_domain": True}},
                ]
                if location_terms:
                    filters.append({
                        "bool": {
                            "should": [
                                {
                                    "multi_match": {
                                        "query": term,
                                        "fields": ["place_of_origin^3", "style_title^2", "provenance_text"],
                                    }
                                }
                                for term in location_terms
                            ],
                            "minimum_should_match": 1,
                        }
                    })
                if worker_focused:
                    body: Dict[str, Any] = {
                        "query": {
                            "bool": {
                                "must": [
                                    {
                                        "multi_match": {
                                            "query": kw,
                                            "fields": [
                                                "subject_titles^5",
                                                "title^4",
                                                "thumbnail.alt_text^3",
                                                "description^2",
                                                "short_description^2",
                                                "term_titles^1.5",
                                            ],
                                            "type": "best_fields",
                                        }
                                    }
                                ],
                                "filter": filters,
                            }
                        },
                        "fields": self.fields,
                        "limit": page_limit,
                    }
                else:
                    body = {
                        "q": kw,
                        "query": {
                            "bool": {
                                "filter": filters,
                            }
                        },
                        "fields": self.fields,
                        "limit": page_limit,
                    }
                if page > 1:
                    body["page"] = page
                data = _request_json(
                    "POST",
                    self.search_url,
                    json_body=body,
                    extra_headers={"AIC-User-Agent": USER_AGENT},
                    timeout=10,
                ) or {}
                iiif_base = ((data.get("config") or {}).get("iiif_url") or "https://www.artic.edu/iiif/2").rstrip("/")
                items = data.get("data") or []
                unseen_on_page = 0

                for item in items:
                    if cancel_event and cancel_event.is_set():
                        break
                    if (len(pool) if worker_focused else len(candidates)) >= pool_cap or (worker_focused and kw_added >= per_kw_cap):
                        break
                    rec_id = str(item.get("id") or "")
                    page_key = rec_id or _clean_text(item.get("main_reference_number")) or _clean_text(item.get("title")) or ""
                    if page_key:
                        if page_key in seen_page_ids or (worker_focused and page_key in evaluated_keys):
                            continue
                        seen_page_ids.add(page_key)
                        if worker_focused:
                            evaluated_keys.add(page_key)
                    unseen_on_page += 1
                    fetched_count += 1
                    item_start = _coerce_int(item.get("date_start"))
                    item_end = _coerce_int(item.get("date_end"))
                    if not _dates_overlap(item_start, item_end, date_start, date_end):
                        continue

                    inv = _clean_text(item.get("main_reference_number"), max_len=100) or (f"AIC-{rec_id}" if rec_id else None)
                    ext_url = f"https://www.artic.edu/artworks/{rec_id}" if rec_id else None
                    title = _clean_text(item.get("title")) or _clean_text(item.get("artwork_type_title")) or "Untitled Artifact"
                    date_disp = _clean_text(item.get("date_display"), max_len=255) or f"{item_start}–{item_end}"

                    reason = index.match_reason(
                        museum_id=self.museum_id,
                        inventory_number=inv,
                        source_record_id=rec_id,
                        external_url=ext_url,
                        object_type=title,
                        present_location=self.present_location,
                        date_display=date_disp,
                    )
                    if reason is not None:
                        duplicates_skipped += 1
                        if reason == "rejected":
                            rejected_skipped += 1
                        continue

                    parsed = self._parse_record(item, iiif_base, rec_id, inv, title, date_disp, item_start, item_end, kw, ext_url)
                    if not parsed["images"]:
                        continue
                    if location_terms and not _matches_location(parsed, location):
                        continue

                    if worker_focused:
                        if parsed.get("worker_relevance_score", 0) < min_worker_score:
                            filtered_non_worker += 1
                            continue
                        pool.append(parsed)
                        kw_added += 1
                        continue

                    index.register(
                        museum_id=self.museum_id,
                        inventory_number=parsed.get("inventory_number"),
                        source_record_id=rec_id,
                        external_url=parsed.get("external_url"),
                        object_type=parsed.get("object_type"),
                        present_location=parsed.get("present_location"),
                        date_display=parsed.get("date_display"),
                    )
                    candidates.append(parsed)
                    _emit_progress(progress_callback, {
                        "type": "candidate_found",
                        "museum_id": self.museum_id,
                        "museum_name": self.museum_name,
                        "object_type": parsed["object_type"],
                        "matched_keyword": kw,
                        "fetched_count": fetched_count,
                        "new_count": len(candidates),
                        "duplicates_skipped": duplicates_skipped,
                        "rejected_skipped": rejected_skipped,
                        "filtered_non_worker": filtered_non_worker,
                        "message": f'Found "{parsed["object_type"]}" at {self.museum_name}',
                    })
                if len(items) < page_limit or unseen_on_page == 0:
                    break

        if worker_focused:
            candidates = _finalize_ranked_pool(
                pool,
                limit=limit,
                index=index,
                progress_callback=progress_callback,
                museum_id=self.museum_id,
                museum_name=self.museum_name,
                fetched_count=fetched_count,
                duplicates_skipped=duplicates_skipped,
                rejected_skipped=rejected_skipped,
                filtered_non_worker=filtered_non_worker,
            )

        return candidates, fetched_count, duplicates_skipped, rejected_skipped, filtered_non_worker

    def _parse_record(
        self,
        item: Dict[str, Any],
        iiif_base: str,
        rec_id: str,
        inv: Optional[str],
        title: str,
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        matched_kw: str,
        ext_url: Optional[str],
    ) -> Dict[str, Any]:
        dims_detail = item.get("dimensions_detail") or []
        first_dim = dims_detail[0] if dims_detail and isinstance(dims_detail[0], dict) else {}
        height = _coerce_float(first_dim.get("height"))
        width = _coerce_float(first_dim.get("width") or first_dim.get("diameter"))
        depth = _coerce_float(first_dim.get("depth"))

        description = strip_html(item.get("description")) or strip_html(item.get("short_description"))
        if not description:
            description = _clean_text(item.get("provenance_text")) or _clean_text(item.get("credit_line"))

        inscr_text = strip_html(item.get("inscriptions"))
        origin = _clean_text(item.get("place_of_origin"), max_len=255)
        medium = _clean_text(item.get("medium_display"), max_len=255)

        citation = (
            f"The Art Institute of Chicago. \"{title}.\" {date_disp}. "
            f"{medium or 'Unknown medium'}. {ext_url or ''}"
        ).strip()

        img_ids: List[str] = []
        if item.get("image_id"):
            img_ids.append(str(item["image_id"]))
        for alt_id in item.get("alt_image_ids") or []:
            if len(img_ids) >= 3:
                break
            if alt_id and str(alt_id) not in img_ids:
                img_ids.append(str(alt_id))

        images = []
        for seq, img_id in enumerate(img_ids, start=1):
            candidate_url = f"{iiif_base}/{img_id}/full/843,/0/default.jpg"
            if not is_safe_image_url(candidate_url):
                continue
            images.append({
                "file_url": candidate_url,
                "image_type": "Colour photo",
                "view_type": "Front" if seq == 1 else f"View {seq}",
                "image_sequence": len(images) + 1,
                "source_identifier": f"AIC {inv or rec_id}" if seq == 1 else f"AIC {inv or rec_id} (alt {seq})",
                "source_citation": citation,
            })

        subject_titles = list(item.get("subject_titles") or [])
        raw_tags = list(subject_titles[:4]) + list((item.get("term_titles") or [])[:8])
        raw_tags.extend([item.get("style_title"), item.get("artwork_type_title"), matched_kw])
        thumb_obj = item.get("thumbnail") if isinstance(item.get("thumbnail"), dict) else {}
        visual_alt_text = _clean_text(thumb_obj.get("alt_text"))

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": rec_id,
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": medium,
            "findspot": origin,
            "production_location": origin,
            "present_location": self.present_location,
            "inventory_number": inv,
            "description": description,
            "date_display": date_disp,
            "date_start": item_start if item_start is not None else item_end or 0,
            "date_end": item_end if item_end is not None else item_start or 0,
            "date_basis": _clean_text(item.get("style_title")),
            "width": width,
            "height": height,
            "depth": depth,
            "unit": "cm",
            "dimensions_display": _clean_text(item.get("dimensions"), max_len=255),
            "weight": None,
            "completeness": infer_completeness(title, description),
            "inscription_present": True if inscr_text else None,
            "inscription_1": inscr_text,
            "inscription_2": None,
            "object_group": _clean_text(item.get("artwork_type_title"), max_len=255),
            "publications": strip_html(item.get("publication_history")),
            "external_url": ext_url,
            "tags": raw_tags,
            "images": images,
        })
        return _apply_worker_score(
            candidate,
            subject_tags=subject_titles,
            visual_alt_text=visual_alt_text,
            object_name=_clean_text(item.get("artwork_type_title")),
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover AIC IIIF image URLs from `artic.edu/artworks/{id}` external URL."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        aic_match = re.search(r"artic\.edu/artworks/(\d+)", ext_url, re.IGNORECASE)
        if not aic_match:
            return []

        rec_id = aic_match.group(1)
        try:
            detail = _request_json(
                "GET",
                f"https://api.artic.edu/api/v1/artworks/{rec_id}",
                params={"fields": "image_id,alt_image_ids"},
                timeout=8,
                allow_404=True,
            )
            if detail:
                iiif_base = ((detail.get("config") or {}).get("iiif_url") or "https://www.artic.edu/iiif/2").rstrip("/")
                item = detail.get("data") or {}
                img_ids: List[str] = []
                if item.get("image_id"):
                    img_ids.append(str(item["image_id"]))
                for alt_id in item.get("alt_image_ids") or []:
                    if len(img_ids) >= 3:
                        break
                    if alt_id and str(alt_id) not in img_ids:
                        img_ids.append(str(alt_id))
                raw_aic = [f"{iiif_base}/{iid}/full/843,/0/default.jpg" for iid in img_ids]
                return filter_unique_safe_urls(raw_aic)
        except Exception as exc:
            app_logger.warning("Failed AIC image recovery for object %s: %s", getattr(obj, "id", None), exc)
        return []
