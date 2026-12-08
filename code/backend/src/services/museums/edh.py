"""
Epigraphic Database Heidelberg (EDH) Open Data Repository JSON API adapter.
"""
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
    filter_unique_safe_urls,
    infer_completeness,
    strip_html,
)
from ..worker_depiction_scorer import prepare_worker_keywords


def _format_edh_date_display(item_start: Optional[int], item_end: Optional[int]) -> str:
    if item_start is None and item_end is None:
        return "Unknown"
    start = item_start if item_start is not None else item_end
    end = item_end if item_end is not None else item_start
    assert start is not None and end is not None
    if start == end:
        return f"{abs(start)} BCE" if start < 0 else f"{start} CE"
    if start < 0 and end < 0:
        return f"{abs(start)}–{abs(end)} BCE"
    if start < 0 <= end:
        return f"{abs(start)} BCE–{end} CE"
    return f"{start}–{end} CE"


class EdhEpigraphicAdapter(BaseMuseumAdapter):
    """Adapter for the Epigraphic Database Heidelberg (EDH) Open Data API."""

    museum_id: MuseumKey = "edh"
    museum_name = "Epigraphic Database Heidelberg"
    present_location = "Epigraphic Database Heidelberg (EDH)"
    description = "EDH Open Data API (CC BY-SA 4.0 Roman and Late Antique inscriptions with photos and dating)."
    search_url = "https://edh.ub.uni-heidelberg.de/data/api/inschrift/suche"
    photo_url = "https://edh.ub.uni-heidelberg.de/data/api/foto/suche"

    @staticmethod
    def _upgrade_edh_http_url(url: str) -> str:
        trimmed = url.strip()
        if trimmed.lower().startswith("http://"):
            from urllib.parse import urlparse
            hostname = (urlparse(trimmed).hostname or "").lower()
            if hostname in {"edh.ub.uni-heidelberg.de", "edh-www.adw.uni-heidelberg.de"}:
                return re.sub(r"^http://", "https://", trimmed, count=1, flags=re.IGNORECASE)
        return trimmed

    @classmethod
    def _extract_photo_urls(cls, raw_fotos: Any) -> List[str]:
        candidates: List[Optional[str]] = []
        if isinstance(raw_fotos, list):
            for entry in raw_fotos:
                if isinstance(entry, str):
                    candidates.append(cls._upgrade_edh_http_url(entry))
                elif isinstance(entry, dict):
                    for key in ("url", "uri", "foto_url", "image_url", "href", "src"):
                        val = entry.get(key)
                        if isinstance(val, str) and val.strip():
                            candidates.append(cls._upgrade_edh_http_url(val))
                            break
        elif isinstance(raw_fotos, str):
            candidates.append(cls._upgrade_edh_http_url(raw_fotos))
        return filter_unique_safe_urls(candidates, limit=3)

    def _fetch_photos_for_hd(self, hd_nr: str) -> List[str]:
        try:
            data = _request_json(
                "GET",
                self.photo_url,
                params={"hd_nr": hd_nr},
                timeout=8,
                allow_404=True,
            ) or {}
        except Exception as exc:
            app_logger.warning("Failed EDH photo lookup for %s: %s", hd_nr, exc)
            return []

        raw_items = data.get("items") or data.get("fotos") or data.get("data") or []
        return self._extract_photo_urls(raw_items)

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
        evaluated_ids: Set[str] = set()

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
                data = _request_json(
                    "GET",
                    self.search_url,
                    params={
                        "atext1": kw,
                        "dat_jahr_a": date_start,
                        "dat_jahr_e": date_end,
                        "limit": page_limit,
                        "offset": page * page_limit,
                    },
                    timeout=10,
                ) or {}
                items = data.get("items") or []
                unseen_on_page = 0
                for item in items:
                    if cancel_event and cancel_event.is_set():
                        break
                    if (len(pool) if worker_focused else len(candidates)) >= pool_cap or (worker_focused and kw_added >= per_kw_cap):
                        break
                    if not isinstance(item, dict):
                        continue
                    hd_nr = _clean_text(item.get("hd_nr") or item.get("id"), max_len=100)
                    if not hd_nr:
                        continue
                    if hd_nr in seen_page_ids or (worker_focused and hd_nr in evaluated_ids):
                        continue
                    seen_page_ids.add(hd_nr)
                    if worker_focused:
                        evaluated_ids.add(hd_nr)
                    unseen_on_page += 1
                    fetched_count += 1

                    item_start = _coerce_int(item.get("not_before") if item.get("not_before") is not None else item.get("dat_jahr_a"))
                    item_end = _coerce_int(item.get("not_after") if item.get("not_after") is not None else item.get("dat_jahr_e"))
                    if not _dates_overlap(item_start, item_end, date_start, date_end):
                        continue

                    ext_url = f"https://edh.ub.uni-heidelberg.de/edh/inschrift/{hd_nr}"
                    monument_type = _clean_text(item.get("type_of_monument") or item.get("denkmaltyp"))
                    inscr_type = _clean_text(item.get("type_of_inscription") or item.get("inschriftgattung"))
                    title = (
                        _clean_text(item.get("title"))
                        or (f"{monument_type} ({inscr_type})" if monument_type and inscr_type else monument_type or inscr_type)
                        or f"Inscription {hd_nr}"
                    )
                    date_disp = _clean_text(item.get("date_display"), max_len=255) or _format_edh_date_display(item_start, item_end)
                    pres_loc = _clean_text(item.get("repository") or item.get("aufbewahrung"), max_len=255) or self.present_location

                    reason = index.match_reason(
                        museum_id=self.museum_id,
                        inventory_number=hd_nr,
                        source_record_id=hd_nr,
                        external_url=ext_url,
                        object_type=title,
                        present_location=pres_loc,
                        date_display=date_disp,
                    )
                    if reason is not None:
                        duplicates_skipped += 1
                        if reason == "rejected":
                            rejected_skipped += 1
                        continue

                    photo_urls = self._extract_photo_urls(item.get("fotos"))
                    if not photo_urls:
                        photo_urls = self._fetch_photos_for_hd(hd_nr)
                    if not photo_urls:
                        continue

                    parsed = self._parse_record(
                        item=item,
                        hd_nr=hd_nr,
                        title=title,
                        date_disp=date_disp,
                        item_start=item_start,
                        item_end=item_end,
                        pres_loc=pres_loc,
                        matched_kw=kw,
                        ext_url=ext_url,
                        photo_urls=photo_urls,
                    )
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
                        source_record_id=hd_nr,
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
        *,
        item: Dict[str, Any],
        hd_nr: str,
        title: str,
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        pres_loc: str,
        matched_kw: str,
        ext_url: str,
        photo_urls: List[str],
    ) -> Dict[str, Any]:
        material = _clean_text(item.get("material"), max_len=255)
        findspot_parts = [
            _clean_text(item.get(k))
            for k in ("findspot_modern", "fo_modern", "findspot_ancient", "fo_antik", "province", "provinz", "country", "land")
        ]
        findspot = _clean_text(", ".join(dict.fromkeys(p for p in findspot_parts if p)), max_len=255)
        province = _clean_text(item.get("province") or item.get("provinz"), max_len=255)
        monument_type = _clean_text(item.get("type_of_monument") or item.get("denkmaltyp"), max_len=255)
        inscr_type = _clean_text(item.get("type_of_inscription") or item.get("inschriftgattung"), max_len=255)
        transcription = strip_html(item.get("transcription") or item.get("atext1"))
        commentary = strip_html(item.get("commentary") or item.get("kommentar"))

        height = _coerce_float(item.get("height"))
        width = _coerce_float(item.get("width"))
        depth = _coerce_float(item.get("depth"))
        dim_parts = []
        if height is not None:
            dim_parts.append(f"H. {height:g} cm")
        if width is not None:
            dim_parts.append(f"W. {width:g} cm")
        if depth is not None:
            dim_parts.append(f"D. {depth:g} cm")
        dimensions_display = _clean_text(", ".join(dim_parts), max_len=255)

        lat = _coerce_float(item.get("latitude"), digits=6)
        lon = _coerce_float(item.get("longitude"), digits=6)
        if lat is None or lon is None:
            coords = item.get("coordinates")
            if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                lat = _coerce_float(coords[0], digits=6)
                lon = _coerce_float(coords[1], digits=6)

        citation = (
            f'Epigraphic Database Heidelberg (EDH). "{title}" ({hd_nr}). '
            f"{date_disp}. {material or 'Unknown medium'}. {ext_url}"
        ).strip()

        images = [
            {
                "file_url": url,
                "image_type": "Colour photo",
                "view_type": "Front" if seq == 1 else f"View {seq}",
                "image_sequence": seq,
                "source_identifier": f"EDH {hd_nr}" if seq == 1 else f"EDH {hd_nr} (alt {seq})",
                "source_citation": citation,
            }
            for seq, url in enumerate(photo_urls, start=1)
            if is_safe_image_url(url)
        ]

        raw_lit = item.get("literature")
        if isinstance(raw_lit, list):
            publications = "; ".join(p for p in (_clean_text(x) for x in raw_lit) if p) or None
        else:
            publications = _clean_text(raw_lit)

        desc_parts = [
            p for p in (
                commentary,
                f"Monument: {monument_type}" if monument_type else None,
                f"Inscription type: {inscr_type}" if inscr_type else None,
            ) if p
        ]
        description = ". ".join(desc_parts) if desc_parts else None

        tags: List[Optional[str]] = [monument_type, inscr_type, province, material, matched_kw]
        resolved_start = item_start if item_start is not None else (item_end if item_end is not None else 0)
        resolved_end = item_end if item_end is not None else (item_start if item_start is not None else 0)

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": hd_nr,
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": material,
            "findspot": findspot,
            "production_location": province,
            "present_location": pres_loc,
            "latitude": lat,
            "longitude": lon,
            "inventory_number": hd_nr,
            "description": description,
            "date_display": date_disp,
            "date_start": resolved_start,
            "date_end": resolved_end,
            "date_basis": _clean_text(item.get("date_basis") or "Epigraphic dating"),
            "width": width,
            "height": height,
            "depth": depth,
            "unit": "cm",
            "dimensions_display": dimensions_display,
            "weight": None,
            "completeness": infer_completeness(title, description, transcription),
            "inscription_present": True if transcription else None,
            "inscription_1": transcription,
            "inscription_2": None,
            "object_group": inscr_type or monument_type,
            "publications": publications,
            "external_url": ext_url,
            "tags": tags,
            "images": images,
        })
        return _apply_worker_score(
            candidate,
            subject_tags=[monument_type, inscr_type],
            object_name=monument_type,
            extra_description=commentary,
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover EDH photo URLs via `EDH HD...` source_identifier or `edh/inschrift/...` URL."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        hd_nr: Optional[str] = None
        for src_id in source_ids:
            m = re.search(r"\bEDH\s+(HD\d+)\b", src_id, re.IGNORECASE)
            if m:
                hd_nr = m.group(1).upper()
                break
        if not hd_nr:
            m = re.search(r"edh\.ub\.uni-heidelberg\.de/edh/inschrift/(HD\d+)", ext_url, re.IGNORECASE)
            if m:
                hd_nr = m.group(1).upper()
        if not hd_nr:
            return []
        return self._fetch_photos_for_hd(hd_nr)
