"""The Metropolitan Museum of Art Open Access API v1.1 adapter."""
from __future__ import annotations

import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from ...url_validator import is_safe_image_url
from .base import (
    MAX_PAGES_PER_KEYWORD,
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
    _sanitize_https_url,
    filter_unique_safe_urls,
    infer_completeness,
)
from ..worker_depiction_scorer import (
    expand_met_subject_tags,
    interleave_keyword_buckets,
    prepare_worker_keywords,
)


class MetMuseumAdapter(BaseMuseumAdapter):
    """Adapter for The Metropolitan Museum of Art Collection API v1.1."""

    museum_id: MuseumKey = "met"
    museum_name = "The Metropolitan Museum of Art"
    present_location = "The Metropolitan Museum of Art, New York"
    description = "Met Collection Open Access API v1.1 (CC0 public domain antiquities and medieval art)."
    search_url = "https://collectionapi.metmuseum.org/public/collection/v1.1/search"
    object_url = "https://collectionapi.metmuseum.org/public/collection/v1/objects"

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

        queued_ids: List[Tuple[int, str]] = []
        seen_oids: Set[int] = set()
        detail_cap = min(limit * 6, 60) if worker_focused else min(limit * 4, 40)
        page_limit = min(limit * 3, 50)

        def _collect_met_buckets(query_terms: List[str], *, use_tags_filter: bool, idx_offset: int, total_q: int, remaining_cap: int) -> List[List[Tuple[int, str]]]:
            nonlocal fetched_count, duplicates_skipped, rejected_skipped
            buckets: List[List[Tuple[int, str]]] = []
            collected_count = 0
            for offset_idx, term in enumerate(query_terms, start=1):
                if cancel_event and cancel_event.is_set():
                    break
                if collected_count >= remaining_cap:
                    break
                _emit_progress(progress_callback, {
                    "type": "keyword_searching",
                    "museum_id": self.museum_id,
                    "museum_name": self.museum_name,
                    "keyword": term,
                    "keyword_index": idx_offset + offset_idx,
                    "total_keywords": total_q,
                    "fetched_count": fetched_count,
                    "new_count": len(pool) if worker_focused else len(candidates),
                    "duplicates_skipped": duplicates_skipped,
                    "rejected_skipped": rejected_skipped,
                    "filtered_non_worker": filtered_non_worker,
                    "message": f'{self.museum_name}: searching "{term}" ({idx_offset + offset_idx}/{total_q})',
                })
                bucket: List[Tuple[int, str]] = []
                for page in range(MAX_PAGES_PER_KEYWORD):
                    nonlocal_stop = False
                    if cancel_event and cancel_event.is_set():
                        break
                    if collected_count >= remaining_cap:
                        break
                    params: Dict[str, Any] = {
                        "hasImages": "true",
                        "q": term,
                        "dateBegin": date_start,
                        "dateEnd": date_end,
                        "limit": page_limit,
                        "offset": page * page_limit,
                    }
                    if use_tags_filter:
                        params["tags"] = "true"
                    if location_terms:
                        params["geoLocation"] = "|".join(location_terms)
                    data = _request_json(
                        "GET",
                        self.search_url,
                        params=params,
                        timeout=10,
                    ) or {}
                    raw_ids = data.get("objectIDs") or []
                    unseen_on_page = 0
                    for oid in raw_ids:
                        if oid in seen_oids:
                            continue
                        unseen_on_page += 1
                        seen_oids.add(oid)
                        reason = index.match_reason(
                            museum_id=self.museum_id,
                            source_record_id=str(oid),
                        )
                        if reason is not None:
                            fetched_count += 1
                            duplicates_skipped += 1
                            if reason == "rejected":
                                rejected_skipped += 1
                            continue
                        bucket.append((oid, term))
                        collected_count += 1
                        if collected_count >= remaining_cap:
                            nonlocal_stop = True
                            break
                    if nonlocal_stop or len(raw_ids) < page_limit or unseen_on_page == 0:
                        break
                if bucket:
                    buckets.append(bucket)
            return buckets

        if worker_focused:
            effective_keywords = prepare_worker_keywords(keywords, worker_focused=True)[:12]
            aat_tags = expand_met_subject_tags(effective_keywords, max_tags=12)
            total_q = max(1, len(aat_tags) + len(effective_keywords))
            tag_buckets = _collect_met_buckets(
                aat_tags,
                use_tags_filter=True,
                idx_offset=0,
                total_q=total_q,
                remaining_cap=detail_cap,
            )
            queued_ids = interleave_keyword_buckets(tag_buckets, detail_cap)
            if len(queued_ids) < detail_cap:
                kw_buckets = _collect_met_buckets(
                    effective_keywords,
                    use_tags_filter=False,
                    idx_offset=len(aat_tags),
                    total_q=total_q,
                    remaining_cap=detail_cap - len(queued_ids),
                )
                queued_ids.extend(interleave_keyword_buckets(kw_buckets, detail_cap - len(queued_ids)))
        else:
            kw_buckets = _collect_met_buckets(
                list(keywords),
                use_tags_filter=False,
                idx_offset=0,
                total_q=max(1, len(keywords)),
                remaining_cap=detail_cap,
            )
            for b in kw_buckets:
                queued_ids.extend(b)
                if len(queued_ids) >= detail_cap:
                    queued_ids = queued_ids[:detail_cap]
                    break

        detail_total = len(queued_ids)
        pool_cap = min(limit * 2, detail_cap) if worker_focused else limit
        for detail_idx, (oid, matched_kw) in enumerate(queued_ids, start=1):
            if cancel_event and cancel_event.is_set():
                break
            if (len(pool) if worker_focused else len(candidates)) >= pool_cap:
                break
            _emit_progress(progress_callback, {
                "type": "detail_fetching",
                "museum_id": self.museum_id,
                "museum_name": self.museum_name,
                "detail_index": detail_idx,
                "detail_total": detail_total,
                "fetched_count": fetched_count,
                "new_count": len(pool) if worker_focused else len(candidates),
                "duplicates_skipped": duplicates_skipped,
                "rejected_skipped": rejected_skipped,
                "filtered_non_worker": filtered_non_worker,
                "message": f"{self.museum_name}: inspecting record {detail_idx} of {detail_total}...",
            })
            obj_data = _request_json(
                "GET",
                f"{self.object_url}/{oid}",
                timeout=8,
                allow_404=True,
            )
            if not obj_data:
                continue
            fetched_count += 1

            if obj_data.get("isPublicDomain") is False:
                continue

            item_start = _coerce_int(obj_data.get("objectBeginDate"))
            item_end = _coerce_int(obj_data.get("objectEndDate"))
            if not _dates_overlap(item_start, item_end, date_start, date_end):
                continue

            inv = _clean_text(obj_data.get("accessionNumber"), max_len=100) or str(oid)
            ext_url = _sanitize_https_url(obj_data.get("objectURL"))
            title = _clean_text(obj_data.get("title")) or _clean_text(obj_data.get("objectName")) or "Untitled Artifact"
            date_disp = _clean_text(obj_data.get("objectDate"), max_len=255) or f"{item_start}–{item_end}"

            reason = index.match_reason(
                museum_id=self.museum_id,
                inventory_number=inv,
                source_record_id=str(oid),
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

            parsed = self._parse_record(obj_data, oid, inv, title, date_disp, item_start, item_end, matched_kw, ext_url)
            if not parsed["images"]:
                continue
            if location_terms and not _matches_location(parsed, location):
                continue

            if worker_focused:
                if parsed.get("worker_relevance_score", 0) < min_worker_score:
                    filtered_non_worker += 1
                    continue
                pool.append(parsed)
                continue

            index.register(
                museum_id=self.museum_id,
                inventory_number=parsed.get("inventory_number"),
                source_record_id=str(oid),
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
                "matched_keyword": matched_kw,
                "fetched_count": fetched_count,
                "new_count": len(candidates),
                "duplicates_skipped": duplicates_skipped,
                "rejected_skipped": rejected_skipped,
                "filtered_non_worker": filtered_non_worker,
                "message": f'Found "{parsed["object_type"]}" at {self.museum_name}',
            })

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
        obj_data: Dict[str, Any],
        oid: int,
        inv: str,
        title: str,
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        matched_kw: str,
        ext_url: Optional[str],
    ) -> Dict[str, Any]:
        medium = _clean_text(obj_data.get("medium"), max_len=255)
        findspot_parts = [
            _clean_text(obj_data.get(k))
            for k in ("excavation", "locale", "city", "region", "country")
        ]
        findspot = ", ".join(dict.fromkeys(p for p in findspot_parts if p)) or None
        culture = _clean_text(obj_data.get("culture"), max_len=255)
        period = _clean_text(obj_data.get("period"))
        dynasty = _clean_text(obj_data.get("dynasty"))
        reign = _clean_text(obj_data.get("reign"))
        date_basis = "; ".join(p for p in (period, dynasty, reign, culture) if p) or None

        height = width = depth = None
        weight = None
        for m in obj_data.get("measurements") or []:
            elems = m.get("elementMeasurements") or {}
            if height is None:
                height = _coerce_float(elems.get("Height"))
            if width is None:
                width = _coerce_float(elems.get("Width") or elems.get("Diameter"))
            if depth is None:
                depth = _coerce_float(elems.get("Depth") or elems.get("Thickness") or elems.get("Length"))
            if weight is None and elems.get("Weight") is not None:
                w_val = _coerce_float(elems.get("Weight"))
                if w_val is not None:
                    weight = f"{round(w_val, 2):g} kg"

        classification = _clean_text(obj_data.get("classification"))
        credit = _clean_text(obj_data.get("creditLine"))
        desc_parts = [
            p for p in (
                classification,
                f"Material: {medium}" if medium else None,
                f"Culture: {culture}" if culture else None,
                f"Period: {period}" if period else None,
                credit,
            ) if p
        ]
        description = ". ".join(desc_parts) if desc_parts else None

        artist = _clean_text(obj_data.get("artistDisplayName"))
        citation = (
            f"{artist + '. ' if artist else ''}{title}. {date_disp}. "
            f"{medium or 'Unknown medium'}. {self.present_location}. {ext_url or ''}"
        ).strip()

        raw_imgs: List[Tuple[str, str, str]] = []
        primary = obj_data.get("primaryImage") or obj_data.get("primaryImageSmall")
        if primary and is_safe_image_url(primary):
            raw_imgs.append((primary, "Colour photo", "Front"))
        for idx, add_url in enumerate(obj_data.get("additionalImages") or [], start=2):
            if len(raw_imgs) >= 3:
                break
            if add_url and is_safe_image_url(add_url):
                raw_imgs.append((add_url, "Colour photo", f"View {idx}"))

        images = [
            {
                "file_url": url,
                "image_type": img_type,
                "view_type": view_type,
                "image_sequence": seq,
                "source_identifier": f"Met Object ID {oid}" if seq == 1 else f"Met Object ID {oid} (alt {seq})",
                "source_citation": citation,
            }
            for seq, (url, img_type, view_type) in enumerate(raw_imgs, start=1)
        ]

        subject_tags = [t.get("term") for t in (obj_data.get("tags") or []) if isinstance(t, dict)]
        tags = list(subject_tags)
        tags.extend([culture, period, matched_kw])

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": str(oid),
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": medium,
            "findspot": _clean_text(findspot, max_len=255),
            "production_location": culture,
            "present_location": _clean_text(obj_data.get("repository"), max_len=255) or self.present_location,
            "inventory_number": inv,
            "description": description,
            "date_display": date_disp,
            "date_start": item_start if item_start is not None else item_end or 0,
            "date_end": item_end if item_end is not None else item_start or 0,
            "date_basis": date_basis,
            "width": width,
            "height": height,
            "depth": depth,
            "unit": "cm",
            "dimensions_display": _clean_text(obj_data.get("dimensions"), max_len=255),
            "weight": weight,
            "completeness": infer_completeness(title, obj_data.get("objectName"), description),
            "inscription_present": None,
            "inscription_1": None,
            "inscription_2": None,
            "object_group": _clean_text(obj_data.get("department"), max_len=255),
            "publications": None,
            "external_url": ext_url,
            "tags": tags,
            "images": images,
        })
        return _apply_worker_score(
            candidate,
            subject_tags=subject_tags,
            object_name=_clean_text(obj_data.get("objectName")),
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover Met Museum images via Met Object ID or `metmuseum.org` URL."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        met_oid: Optional[str] = None
        for src_id in source_ids:
            m = re.search(r"Met Object ID\s+(\d+)", src_id, re.IGNORECASE)
            if m:
                met_oid = m.group(1)
                break
        if not met_oid:
            m = re.search(r"metmuseum\.org/art/collection/search/(\d+)", ext_url, re.IGNORECASE)
            if m:
                met_oid = m.group(1)
        if not met_oid:
            return []

        try:
            obj_data = _request_json(
                "GET",
                f"{self.object_url}/{met_oid}",
                timeout=8,
                allow_404=True,
            )
            if obj_data:
                raw_met = [obj_data.get("primaryImage") or obj_data.get("primaryImageSmall")]
                raw_met.extend((obj_data.get("additionalImages") or [])[:2])
                return filter_unique_safe_urls(raw_met)
        except Exception as exc:
            app_logger.warning("Failed Met image recovery for object %s: %s", getattr(obj, "id", None), exc)
        return []
