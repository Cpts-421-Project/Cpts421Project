"""The Cleveland Museum of Art Open Access API adapter."""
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
    strip_html,
)
from ..worker_depiction_scorer import prepare_worker_keywords


class ClevelandMuseumAdapter(BaseMuseumAdapter):
    """Adapter for The Cleveland Museum of Art Open Access API."""

    museum_id: MuseumKey = "cma"
    museum_name = "Cleveland Museum of Art"
    present_location = "The Cleveland Museum of Art, Cleveland"
    description = "CMA Open Access API (CC0 artworks with measurements, provenance, and inscriptions)."
    search_url = "https://openaccess-api.clevelandart.org/api/artworks/"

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
            for page in range(MAX_PAGES_PER_KEYWORD):
                if cancel_event and cancel_event.is_set():
                    break
                if (len(pool) if worker_focused else len(candidates)) >= pool_cap or (worker_focused and kw_added >= per_kw_cap):
                    break
                params: Dict[str, Any] = {
                    "q": f"{kw} {location_terms[0]}" if len(location_terms) == 1 else kw,
                    "created_after": date_start,
                    "created_before": date_end,
                    "has_image": 1,
                    "cc0": 1,
                    "limit": page_limit,
                }
                if page > 0:
                    params["skip"] = page * page_limit
                data = _request_json(
                    "GET",
                    self.search_url,
                    params=params,
                    timeout=10,
                ) or {}
                items = data.get("data") or []
                unseen_on_page = 0
                for item in items:
                    if cancel_event and cancel_event.is_set():
                        break
                    if (len(pool) if worker_focused else len(candidates)) >= pool_cap or (worker_focused and kw_added >= per_kw_cap):
                        break
                    rec_id = str(item.get("id") or "")
                    page_key = rec_id or _clean_text(item.get("accession_number")) or _clean_text(item.get("title")) or ""
                    if page_key:
                        if page_key in seen_page_ids or (worker_focused and page_key in evaluated_keys):
                            continue
                        seen_page_ids.add(page_key)
                        if worker_focused:
                            evaluated_keys.add(page_key)
                    unseen_on_page += 1
                    fetched_count += 1
                    item_start = _coerce_int(item.get("creation_date_earliest"))
                    item_end = _coerce_int(item.get("creation_date_latest"))
                    if not _dates_overlap(item_start, item_end, date_start, date_end):
                        continue

                    inv = _clean_text(item.get("accession_number"), max_len=100) or (f"CMA-{rec_id}" if rec_id else None)
                    ext_url = _sanitize_https_url(item.get("url"))
                    title = _clean_text(item.get("title")) or _clean_text(item.get("type")) or "Untitled Artifact"
                    date_disp = _clean_text(item.get("creation_date") or item.get("date_text"), max_len=255) or f"{item_start}–{item_end}"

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

                    parsed = self._parse_record(item, rec_id, inv, title, date_disp, item_start, item_end, kw, ext_url)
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
        rec_id: str,
        inv: Optional[str],
        title: str,
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        matched_kw: str,
        ext_url: Optional[str],
    ) -> Dict[str, Any]:
        culture_list = [c for c in (item.get("culture") or []) if isinstance(c, str) and c.strip()]
        culture_str = ", ".join(culture_list) or None

        height = width = depth = None
        dims_obj = item.get("dimensions")
        if isinstance(dims_obj, dict):
            for section in dims_obj.values():
                if not isinstance(section, dict):
                    continue
                if height is None and section.get("height") is not None:
                    val = _coerce_float(section.get("height"), digits=6)
                    height = round(val * 100, 2) if val is not None else None
                if width is None and section.get("width") is not None:
                    val = _coerce_float(section.get("width"), digits=6)
                    width = round(val * 100, 2) if val is not None else None
                if depth is None and section.get("depth") is not None:
                    val = _coerce_float(section.get("depth"), digits=6)
                    depth = round(val * 100, 2) if val is not None else None

        inscr_list = [
            _clean_text(i.get("inscription") if isinstance(i, dict) else i)
            for i in (item.get("inscriptions") or [])
        ]
        inscr_list = [i for i in inscr_list if i]
        inscription_present = True if inscr_list else None

        cit_list = [
            _clean_text(c.get("citation") if isinstance(c, dict) else c)
            for c in (item.get("citations") or [])
        ]
        publications = "; ".join(c for c in cit_list if c) or None

        desc_candidates = [
            strip_html(item.get("description")),
            strip_html(item.get("wall_description")),
            strip_html(item.get("did_you_know")),
            strip_html(item.get("fun_fact")),
            _clean_text(item.get("tombstone")),
        ]
        description = next((d for d in desc_candidates if d), None)
        extra_cma_notes = " ".join(
            d for d in (
                strip_html(item.get("wall_description")),
                strip_html(item.get("did_you_know")),
                strip_html(item.get("fun_fact")),
            )
            if d and d != description
        ) or None

        citation = (
            f"The Cleveland Museum of Art. \"{title}.\" {date_disp}. "
            f"{_clean_text(item.get('technique')) or 'Unknown medium'}. {ext_url or ''}"
        ).strip()

        raw_imgs: List[Tuple[str, str, str]] = []
        web_url = ((item.get("images") or {}).get("web") or {}).get("url")
        if web_url and is_safe_image_url(web_url):
            raw_imgs.append((web_url, "Colour photo", "Front"))
        for idx, alt in enumerate(item.get("alternate_images") or [], start=2):
            if len(raw_imgs) >= 3:
                break
            alt_url = (alt.get("web") or {}).get("url") if isinstance(alt, dict) else None
            if alt_url and is_safe_image_url(alt_url):
                raw_imgs.append((alt_url, "Colour photo", f"View {idx}"))

        images = [
            {
                "file_url": url,
                "image_type": img_type,
                "view_type": view_type,
                "image_sequence": seq,
                "source_identifier": f"CMA {inv or rec_id}" if seq == 1 else f"CMA {inv or rec_id} (alt {seq})",
                "source_citation": citation,
            }
            for seq, (url, img_type, view_type) in enumerate(raw_imgs, start=1)
        ]

        tags = list(culture_list) + [item.get("type"), item.get("department"), matched_kw]

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": rec_id,
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": _clean_text(item.get("technique"), max_len=255),
            "findspot": _clean_text(item.get("find_spot"), max_len=255),
            "production_location": _clean_text(culture_str, max_len=255),
            "present_location": self.present_location,
            "inventory_number": inv,
            "description": description,
            "date_display": date_disp,
            "date_start": item_start if item_start is not None else item_end or 0,
            "date_end": item_end if item_end is not None else item_start or 0,
            "date_basis": _clean_text(culture_str),
            "width": width,
            "height": height,
            "depth": depth,
            "unit": "cm",
            "dimensions_display": _clean_text(item.get("measurements"), max_len=255),
            "weight": None,
            "completeness": infer_completeness(title, description),
            "inscription_present": inscription_present,
            "inscription_1": inscr_list[0] if len(inscr_list) > 0 else None,
            "inscription_2": inscr_list[1] if len(inscr_list) > 1 else None,
            "object_group": _clean_text(item.get("collection") or item.get("department"), max_len=255),
            "publications": publications,
            "external_url": ext_url,
            "tags": tags,
            "images": images,
        })
        return _apply_worker_score(
            candidate,
            subject_tags=[_clean_text(item.get("type"))],
            object_name=_clean_text(item.get("type")),
            extra_description=extra_cma_notes,
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover CMA images via `clevelandart.org/art/...`, source IDs, or inventory number."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        pres_loc = (getattr(obj, "present_location", None) or "").lower()
        inv = (getattr(obj, "inventory_number", None) or "").strip()

        cma_accession: Optional[str] = None
        cma_url_match = re.search(r"clevelandart\.org/art/([^/?#]+)", ext_url, re.IGNORECASE)
        if cma_url_match:
            cma_accession = cma_url_match.group(1)
        if not cma_accession:
            for src_id in source_ids:
                m = re.search(r"CMA\s+([^\s(]+)", src_id, re.IGNORECASE)
                if m:
                    cma_accession = m.group(1)
                    break
        if not cma_accession and "cleveland" in pres_loc and inv:
            cma_accession = inv

        if not cma_accession:
            return []

        try:
            detail = _request_json(
                "GET",
                f"https://openaccess-api.clevelandart.org/api/artworks/{cma_accession}",
                timeout=8,
                allow_404=True,
            )
            if detail:
                item = detail.get("data") if isinstance(detail.get("data"), dict) else detail
                if isinstance(item, dict):
                    raw_cma = [((item.get("images") or {}).get("web") or {}).get("url")]
                    for alt in (item.get("alternate_images") or [])[:2]:
                        if isinstance(alt, dict):
                            raw_cma.append((alt.get("web") or {}).get("url"))
                    return filter_unique_safe_urls(raw_cma)
        except Exception as exc:
            app_logger.warning("Failed CMA image recovery for object %s: %s", getattr(obj, "id", None), exc)
        return []
