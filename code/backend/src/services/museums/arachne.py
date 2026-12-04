"""
iDAI.objects Arachne (German Archaeological Institute) REST API adapter.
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

_GERMAN_CENTURY_RE = re.compile(
    r"(\d+)\.\s*Jh\.?\s*(v\.\s*Chr\.|n\.\s*Chr\.|BC|BCE|AD|CE)?",
    re.IGNORECASE,
)
_ENGLISH_CENTURY_RE = re.compile(
    r"(\d+)(?:st|nd|rd|th)\s+century\s*(BCE|BC|CE|AD)?",
    re.IGNORECASE,
)
_YEAR_RANGE_RE = re.compile(
    r"(\d+)\s*[-–]\s*(\d+)\s*(v\.\s*Chr\.|BCE|BC|n\.\s*Chr\.|CE|AD)?",
    re.IGNORECASE,
)
_SINGLE_YEAR_RE = re.compile(
    r"\b(\d+)\s*(v\.\s*Chr\.|BCE|BC|n\.\s*Chr\.|CE|AD)\b",
    re.IGNORECASE,
)


def _is_bce_marker(marker: Optional[str]) -> bool:
    if not marker:
        return False
    low = marker.lower()
    return "v." in low or "bc" in low


def _parse_text_date_span(text: Optional[str]) -> Tuple[Optional[int], Optional[int], Optional[str]]:
    """Extract `(start_year, end_year, display)` from German/English Arachne date strings."""
    cleaned = _clean_text(text)
    if not cleaned:
        return None, None, None

    for pattern in (_GERMAN_CENTURY_RE, _ENGLISH_CENTURY_RE):
        m = pattern.search(cleaned)
        if m:
            century = int(m.group(1))
            if century <= 0:
                continue
            if _is_bce_marker(m.group(2)):
                start = -century * 100
                end = -((century - 1) * 100 + 1)
            else:
                start = (century - 1) * 100 + 1
                end = century * 100
            return start, end, m.group(0).strip()

    m_range = _YEAR_RANGE_RE.search(cleaned)
    if m_range:
        y1, y2 = int(m_range.group(1)), int(m_range.group(2))
        if _is_bce_marker(m_range.group(3)):
            y1, y2 = -y1, -y2
        if y1 > y2:
            y1, y2 = y2, y1
        return y1, y2, m_range.group(0).strip()

    m_single = _SINGLE_YEAR_RE.search(cleaned)
    if m_single:
        yr = int(m_single.group(1))
        if _is_bce_marker(m_single.group(2)):
            yr = -yr
        return yr, yr, m_single.group(0).strip()

    return None, None, None


class ArachneMuseumAdapter(BaseMuseumAdapter):
    """Adapter for the iDAI.objects Arachne REST API."""

    museum_id: MuseumKey = "arachne"
    museum_name = "iDAI.objects Arachne"
    present_location = "iDAI.objects Arachne (DAI)"
    description = "German Archaeological Institute REST API (ancient Mediterranean sculptures, reliefs, and artifacts)."
    search_url = "https://arachne.dainst.org/data/search"
    entity_url = "https://arachne.dainst.org/data/entity"
    image_base_url = "https://arachne.dainst.org/data/image"

    @staticmethod
    def _extract_dates(detail: Dict[str, Any], subtitle: Optional[str]) -> Tuple[Optional[int], Optional[int], str]:
        for entry in detail.get("dates") or []:
            if not isinstance(entry, dict):
                continue
            start = _coerce_int(entry.get("minYear") if entry.get("minYear") is not None else entry.get("start"))
            end = _coerce_int(entry.get("maxYear") if entry.get("maxYear") is not None else entry.get("end"))
            label = _clean_text(entry.get("label"))
            if start is not None or end is not None:
                s = start if start is not None else end
                e = end if end is not None else start
                assert s is not None and e is not None
                if s > e:
                    s, e = e, s
                if not label:
                    if s == e:
                        label = f"{abs(s)} BCE" if s < 0 else f"{s} CE"
                    elif s < 0 and e < 0:
                        label = f"{abs(s)}–{abs(e)} BCE"
                    elif s < 0 <= e:
                        label = f"{abs(s)} BCE–{e} CE"
                    else:
                        label = f"{s}–{e} CE"
                return s, e, label
            if label:
                ps, pe, _ = _parse_text_date_span(label)
                if ps is not None or pe is not None:
                    return ps, pe, label

        for candidate_str in (
            _clean_text(detail.get("dating")),
            _clean_text(detail.get("date")),
            subtitle,
        ):
            ps, pe, disp = _parse_text_date_span(candidate_str)
            if ps is not None or pe is not None:
                return ps, pe, disp or str(candidate_str)

        return None, None, "Unknown"

    @staticmethod
    def _extract_section_text(detail: Dict[str, Any], *target_labels: str) -> Optional[str]:
        targets = {t.lower() for t in target_labels}
        for sec in detail.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            label = (_clean_text(sec.get("label")) or "").lower()
            if label in targets:
                val = sec.get("value")
                if isinstance(val, list):
                    parts = [p for p in (_clean_text(x) for x in val) if p]
                    if parts:
                        return ", ".join(parts)
                else:
                    cleaned = strip_html(str(val)) if val is not None else None
                    if cleaned:
                        return cleaned
            for child in sec.get("content") or []:
                if not isinstance(child, dict):
                    continue
                c_label = (_clean_text(child.get("label")) or "").lower()
                if c_label in targets:
                    c_val = child.get("value")
                    cleaned = strip_html(str(c_val)) if c_val is not None else None
                    if cleaned:
                        return cleaned
        return None

    def _build_image_entries(
        self,
        detail: Dict[str, Any],
        search_item: Dict[str, Any],
        entity_id: str,
        citation: str,
    ) -> List[Dict[str, Any]]:
        image_ids: List[str] = []
        for img in detail.get("images") or []:
            if isinstance(img, dict):
                img_id = _clean_text(img.get("imageId") or img.get("id"))
            else:
                img_id = _clean_text(img)
            if img_id and img_id not in image_ids:
                image_ids.append(img_id)
            if len(image_ids) >= 3:
                break

        if not image_ids:
            thumb_id = _clean_text(detail.get("thumbnailId") or search_item.get("thumbnailId"))
            if thumb_id:
                image_ids.append(thumb_id)

        images: List[Dict[str, Any]] = []
        for seq, img_id in enumerate(image_ids, start=1):
            img_url = f"{self.image_base_url}/{img_id}"
            if not is_safe_image_url(img_url):
                continue
            images.append({
                "file_url": img_url,
                "image_type": "Colour photo",
                "view_type": "Front" if seq == 1 else f"View {seq}",
                "image_sequence": len(images) + 1,
                "source_identifier": f"Arachne {entity_id} / {img_id}",
                "source_citation": citation,
            })
        return images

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
            prepare_worker_keywords(keywords, worker_focused=True)[:12]
            if worker_focused
            else list(keywords)
        )
        detail_cap = min(limit * 4, 40) if worker_focused else min(limit * 3, 30)
        page_limit = min(limit * 2, 25)
        total_keywords = len(search_keywords)

        queued: List[Tuple[str, Dict[str, Any], str]] = []
        seen_ids: Set[str] = set()

        for kw_idx, kw in enumerate(search_keywords, start=1):
            if cancel_event and cancel_event.is_set():
                break
            if len(queued) >= detail_cap:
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
            for page in range(MAX_PAGES_PER_KEYWORD):
                stop_kw = False
                if cancel_event and cancel_event.is_set():
                    break
                if len(queued) >= detail_cap:
                    break
                data = _request_json(
                    "GET",
                    self.search_url,
                    params={"q": kw, "limit": page_limit, "offset": page * page_limit},
                    timeout=10,
                ) or {}
                entities = data.get("entities") or []
                unseen_on_page = 0
                for ent in entities:
                    if not isinstance(ent, dict):
                        continue
                    ent_id = _clean_text(ent.get("entityId") or ent.get("id"))
                    if not ent_id or ent_id in seen_ids:
                        continue
                    unseen_on_page += 1
                    seen_ids.add(ent_id)
                    reason = index.match_reason(
                        museum_id=self.museum_id,
                        source_record_id=ent_id,
                    )
                    if reason is not None:
                        fetched_count += 1
                        duplicates_skipped += 1
                        if reason == "rejected":
                            rejected_skipped += 1
                        continue
                    queued.append((ent_id, ent, kw))
                    if len(queued) >= detail_cap:
                        stop_kw = True
                        break
                if stop_kw or len(entities) < page_limit or unseen_on_page == 0:
                    break

        detail_total = len(queued)
        pool_cap = min(limit * 2, detail_cap) if worker_focused else limit
        for detail_idx, (ent_id, search_item, matched_kw) in enumerate(queued, start=1):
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
            detail = _request_json("GET", f"{self.entity_url}/{ent_id}", timeout=8, allow_404=True)
            if not detail or not isinstance(detail, dict):
                continue
            fetched_count += 1

            subtitle = _clean_text(detail.get("subtitle") or search_item.get("subtitle"))
            item_start, item_end, date_disp = self._extract_dates(detail, subtitle)
            if not _dates_overlap(item_start, item_end, date_start, date_end):
                continue

            title = (
                _clean_text(detail.get("title") or search_item.get("title"))
                or _clean_text(detail.get("type") or search_item.get("type"))
                or f"Arachne Object {ent_id}"
            )
            inv = (
                _clean_text(detail.get("inventoryNumber") or self._extract_section_text(detail, "Inventarnummer", "Inventory Number"), max_len=100)
                or f"ARACHNE-{ent_id}"[:100]
            )
            ext_url = f"https://arachne.dainst.org/entity/{ent_id}"
            pres_loc = (
                _clean_text(detail.get("repository") or self._extract_section_text(detail, "Aufbewahrungsort", "Repository"), max_len=255)
                or self.present_location
            )

            reason = index.match_reason(
                museum_id=self.museum_id,
                inventory_number=inv,
                source_record_id=ent_id,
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

            parsed = self._parse_record(
                detail=detail,
                search_item=search_item,
                ent_id=ent_id,
                inv=inv,
                title=title,
                subtitle=subtitle,
                date_disp=date_disp,
                item_start=item_start,
                item_end=item_end,
                pres_loc=pres_loc,
                matched_kw=matched_kw,
                ext_url=ext_url,
            )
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
                source_record_id=ent_id,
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
        *,
        detail: Dict[str, Any],
        search_item: Dict[str, Any],
        ent_id: str,
        inv: str,
        title: str,
        subtitle: Optional[str],
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        pres_loc: str,
        matched_kw: str,
        ext_url: str,
    ) -> Dict[str, Any]:
        material = _clean_text(
            detail.get("material") or self._extract_section_text(detail, "Material"),
            max_len=255,
        )

        places = detail.get("places") or []
        place_names: List[str] = []
        lat = lon = None
        for place in places:
            if not isinstance(place, dict):
                continue
            pname = _clean_text(place.get("name") or place.get("title"))
            if pname:
                place_names.append(pname)
            loc = place.get("location")
            if isinstance(loc, dict) and lat is None and lon is None:
                lat = _coerce_float(loc.get("lat"), digits=6)
                lon = _coerce_float(loc.get("lon"), digits=6)

        findspot = _clean_text(
            ", ".join(dict.fromkeys(place_names))
            or self._extract_section_text(detail, "Fundort", "Findspot"),
            max_len=255,
        )

        dims = detail.get("dimensions") if isinstance(detail.get("dimensions"), dict) else {}
        height = _coerce_float(dims.get("height"))
        width = _coerce_float(dims.get("width") or dims.get("diameter"))
        depth = _coerce_float(dims.get("depth"))
        dimensions_display = _clean_text(
            detail.get("dimensionsText") or self._extract_section_text(detail, "Maße", "Dimensions"),
            max_len=255,
        )

        desc_parts = [
            p for p in (
                strip_html(detail.get("description")),
                subtitle,
            ) if p
        ]
        description = ". ".join(dict.fromkeys(desc_parts)) or None

        citation = (
            f'iDAI.objects Arachne. "{title}." {date_disp}. '
            f"{material or 'Unknown medium'}. {ext_url}"
        ).strip()
        images = self._build_image_entries(detail, search_item, ent_id, citation)

        obj_type_cat = _clean_text(detail.get("type") or search_item.get("type"), max_len=255)
        tags: List[Optional[str]] = [obj_type_cat, material, matched_kw]
        for cat in detail.get("categories") or []:
            if isinstance(cat, str):
                tags.append(cat)

        resolved_start = item_start if item_start is not None else (item_end if item_end is not None else 0)
        resolved_end = item_end if item_end is not None else (item_start if item_start is not None else 0)

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": ent_id,
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": material,
            "findspot": findspot,
            "production_location": findspot,
            "present_location": pres_loc,
            "latitude": lat,
            "longitude": lon,
            "inventory_number": inv,
            "description": description,
            "date_display": date_disp,
            "date_start": resolved_start,
            "date_end": resolved_end,
            "date_basis": _clean_text(detail.get("dateBasis")),
            "width": width,
            "height": height,
            "depth": depth,
            "unit": "cm",
            "dimensions_display": dimensions_display,
            "weight": None,
            "completeness": infer_completeness(title, description),
            "inscription_present": None,
            "inscription_1": None,
            "inscription_2": None,
            "object_group": obj_type_cat,
            "publications": _clean_text(self._extract_section_text(detail, "Literatur", "Bibliography")),
            "external_url": ext_url,
            "tags": tags,
            "images": images,
        })
        return _apply_worker_score(
            candidate,
            subject_tags=[obj_type_cat],
            object_name=obj_type_cat,
            extra_description=subtitle,
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover Arachne image URLs from `Arachne <eid> / <img_id>` or entity lookup."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        direct_urls: List[Optional[str]] = []
        for src_id in source_ids:
            m = re.search(r"\bArachne\s+\d+\s*/\s*(\d+)\b", src_id, re.IGNORECASE)
            if m:
                direct_urls.append(f"{self.image_base_url}/{m.group(1)}")
        filtered = filter_unique_safe_urls(direct_urls)
        if filtered:
            return filtered

        ent_match = re.search(r"arachne\.dainst\.org/(?:entity|data/entity)/(\d+)", ext_url, re.IGNORECASE)
        if not ent_match:
            return []

        ent_id = ent_match.group(1)
        try:
            detail = _request_json("GET", f"{self.entity_url}/{ent_id}", timeout=8, allow_404=True)
            if isinstance(detail, dict):
                raw_urls: List[Optional[str]] = []
                for img in (detail.get("images") or [])[:3]:
                    img_id = _clean_text(img.get("imageId") or img.get("id")) if isinstance(img, dict) else _clean_text(img)
                    if img_id:
                        raw_urls.append(f"{self.image_base_url}/{img_id}")
                if not raw_urls and detail.get("thumbnailId"):
                    raw_urls.append(f"{self.image_base_url}/{detail['thumbnailId']}")
                return filter_unique_safe_urls(raw_urls)
        except Exception as exc:
            app_logger.warning("Failed Arachne image recovery for object %s: %s", getattr(obj, "id", None), exc)
        return []
