"""
iDAI.objects Arachne (German Archaeological Institute) REST API adapter.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from ..worker_depiction_scorer import prepare_worker_keywords
from .base import (
    _clean_text,
    _coerce_float,
    _coerce_int,
    _request_json,
    build_candidate_images,
    build_scored_candidate,
    filter_unique_safe_urls,
    format_year_span,
    infer_completeness,
    strip_html,
)
from .provenance import MuseumProvenanceRule, _ARACHNE_INV_RE, _ARACHNE_SRC_RE, _ARACHNE_URL_RE
from .rest_bases import RecordStub, SearchPass, TwoPhaseDetailLibraryAdapter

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


class ArachneMuseumAdapter(TwoPhaseDetailLibraryAdapter):
    """Adapter for the iDAI.objects Arachne REST API."""

    museum_id: MuseumKey = "arachne"
    museum_name = "iDAI.objects Arachne"
    present_location = "iDAI.objects Arachne (DAI)"
    description = "German Archaeological Institute REST API (ancient Mediterranean sculptures, reliefs, and artifacts)."
    source_prefix = "Arachne"
    api_domains = ("arachne.dainst.org",)
    image_domains = ("arachne.dainst.org",)
    recovery_priority = 60
    provenance_rule = MuseumProvenanceRule(
        museum_id="arachne",
        url_patterns=(_ARACHNE_URL_RE,),
        source_id_patterns=(_ARACHNE_SRC_RE,),
        inventory_patterns=(_ARACHNE_INV_RE,),
        location_substrings=("idai.objects arachne", "arachne"),
    )
    search_url = "https://arachne.dainst.org/data/search"
    entity_url = "https://arachne.dainst.org/data/entity"
    image_base_url = "https://arachne.dainst.org/data/image"
    start_page = 0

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
                    label = format_year_span(s, e)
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

        raw_entries = [
            (f"{self.image_base_url}/{img_id}", f"Arachne {entity_id} / {img_id}")
            for img_id in image_ids
        ]
        return build_candidate_images(raw_entries, citation=citation)

    def _build_search_passes(
        self,
        keywords: List[str],
        *,
        worker_focused: bool,
    ) -> List[SearchPass]:
        search_keywords = (
            prepare_worker_keywords(keywords, worker_focused=True)
            if worker_focused
            else list(keywords)
        )
        return [SearchPass(terms=search_keywords, pass_config=None, interleave=False)]

    def _fetch_id_page(
        self,
        term: str,
        page: int,
        *,
        page_limit: int,
        date_start: int,
        date_end: int,
        location_terms: List[str],
        pass_config: Any,
    ) -> Sequence[Any]:
        data = _request_json(
            "GET",
            self.search_url,
            params={"q": term, "limit": page_limit, "offset": page * page_limit},
            timeout=10,
            defer_on_lag=True,
        ) or {}
        return data.get("entities") or []

    def _extract_search_hit(
        self,
        raw_hit: Any,
    ) -> Optional[Tuple[str, Any, Optional[str]]]:
        if not isinstance(raw_hit, dict):
            return None
        ent_id = _clean_text(raw_hit.get("entityId") or raw_hit.get("id"))
        if not ent_id:
            return None
        return ent_id, raw_hit, None

    def _fetch_detail(
        self,
        rec_id: str,
        search_item: Any,
    ) -> Optional[Tuple[Any, Any]]:
        detail = _request_json(
            "GET",
            f"{self.entity_url}/{rec_id}",
            timeout=8,
            allow_404=True,
            defer_on_lag=True,
        )
        if not detail or not isinstance(detail, dict):
            return None
        subtitle = _clean_text(detail.get("subtitle") or (search_item or {}).get("subtitle"))
        return detail, subtitle

    def _extract_detail_stub(
        self,
        detail: Any,
        rec_id: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> RecordStub:
        subtitle = detail_ctx
        item_start, item_end, date_disp = self._extract_dates(detail, subtitle)
        search_dict = search_item if isinstance(search_item, dict) else {}
        title = (
            _clean_text(detail.get("title") or search_dict.get("title"))
            or _clean_text(detail.get("type") or search_dict.get("type"))
            or f"Arachne Object {rec_id}"
        )
        inv = (
            _clean_text(
                detail.get("inventoryNumber")
                or self._extract_section_text(detail, "Inventarnummer", "Inventory Number"),
                max_len=100,
            )
            or f"ARACHNE-{rec_id}"[:100]
        )
        ext_url = f"https://arachne.dainst.org/entity/{rec_id}"
        pres_loc = (
            _clean_text(
                detail.get("repository")
                or self._extract_section_text(detail, "Aufbewahrungsort", "Repository"),
                max_len=255,
            )
            or self.present_location
        )
        return RecordStub(
            source_record_id=rec_id,
            item_start=item_start,
            item_end=item_end,
            inventory_number=inv,
            external_url=ext_url,
            title=title,
            date_display=date_disp,
            present_location=pres_loc,
        )

    def _build_detail_candidate(
        self,
        detail: Any,
        stub: RecordStub,
        *,
        matched_kw: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> Optional[Dict[str, Any]]:
        subtitle = detail_ctx
        search_dict = search_item if isinstance(search_item, dict) else {}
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
            f'iDAI.objects Arachne. "{stub.title}." {stub.date_display}. '
            f"{material or 'Unknown medium'}. {stub.external_url}"
        ).strip()
        images = self._build_image_entries(detail, search_dict, stub.source_record_id, citation)
        if not images:
            return None

        obj_type_cat = _clean_text(detail.get("type") or search_dict.get("type"), max_len=255)
        tags: List[Optional[str]] = [obj_type_cat, material, matched_kw]
        for cat in detail.get("categories") or []:
            if isinstance(cat, str):
                tags.append(cat)

        return build_scored_candidate(
            self,
            source_record_id=stub.source_record_id,
            matched_keyword=matched_kw,
            object_type=stub.title,
            date_display=stub.date_display,
            item_start=stub.item_start,
            item_end=stub.item_end,
            images=images,
            inventory_number=stub.inventory_number,
            material=material,
            findspot=findspot,
            production_location=findspot,
            present_location=stub.present_location,
            latitude=lat,
            longitude=lon,
            description=description,
            date_basis=_clean_text(detail.get("dateBasis")),
            width=width,
            height=height,
            depth=depth,
            dimensions_display=dimensions_display,
            completeness=infer_completeness(stub.title, description),
            object_group=obj_type_cat,
            publications=_clean_text(self._extract_section_text(detail, "Literatur", "Bibliography")),
            external_url=stub.external_url,
            tags=tags,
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
