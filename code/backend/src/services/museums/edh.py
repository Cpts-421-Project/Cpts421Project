"""
Epigraphic Database Heidelberg (EDH) Open Data Repository JSON API adapter.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from ...logger import app_logger
from ...schemas import MuseumKey
from .base import (
    _clean_text,
    _coerce_float,
    _coerce_int,
    _request_json,
    build_candidate_images,
    build_scored_candidate,
    filter_unique_safe_urls,
    format_dimensions_cm,
    format_year_span,
    infer_completeness,
    strip_html,
)
from .provenance import MuseumProvenanceRule, _EDH_INV_RE, _EDH_SRC_RE, _EDH_URL_RE
from .rest_bases import PaginatedSearchLibraryAdapter, RecordStub


def _format_edh_date_display(item_start: Optional[int], item_end: Optional[int]) -> str:
    return format_year_span(item_start, item_end)


class EdhEpigraphicAdapter(PaginatedSearchLibraryAdapter):
    """Adapter for the Epigraphic Database Heidelberg (EDH) Open Data API."""

    museum_id: MuseumKey = "edh"
    museum_name = "Epigraphic Database Heidelberg"
    present_location = "Epigraphic Database Heidelberg (EDH)"
    description = "EDH Open Data API (CC BY-SA 4.0 Roman and Late Antique inscriptions with photos and dating)."
    source_prefix = "EDH"
    api_domains = ("edh.ub.uni-heidelberg.de",)
    image_domains = ("edh.ub.uni-heidelberg.de", "edh-www.adw.uni-heidelberg.de")
    recovery_priority = 50
    provenance_rule = MuseumProvenanceRule(
        museum_id="edh",
        url_patterns=(_EDH_URL_RE,),
        source_id_patterns=(_EDH_SRC_RE,),
        inventory_patterns=(_EDH_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("epigraphic database heidelberg",),
    )
    search_url = "https://edh.ub.uni-heidelberg.de/data/api/inschrift/suche"
    photo_url = "https://edh.ub.uni-heidelberg.de/data/api/foto/suche"
    start_page = 0

    @staticmethod
    def _upgrade_edh_http_url(url: str) -> str:
        trimmed = url.strip()
        if trimmed.lower().startswith("http://"):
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

    def _fetch_search_page(
        self,
        keyword: str,
        page: int,
        *,
        page_limit: int,
        date_start: int,
        date_end: int,
        location_terms: List[str],
        worker_focused: bool,
    ) -> Tuple[Sequence[Any], Any]:
        data = _request_json(
            "GET",
            self.search_url,
            params={
                "atext1": keyword,
                "dat_jahr_a": date_start,
                "dat_jahr_e": date_end,
                "limit": page_limit,
                "offset": page * page_limit,
            },
            timeout=10,
            defer_on_lag=True,
        ) or {}
        return data.get("items") or [], None

    def _extract_page_identity(
        self,
        item: Any,
        page_ctx: Any,
    ) -> Optional[Tuple[str, str]]:
        if not isinstance(item, dict):
            return None
        hd_nr = _clean_text(item.get("hd_nr") or item.get("id"), max_len=100)
        if not hd_nr:
            return None
        return hd_nr, hd_nr

    def _extract_item_stub(
        self,
        item: Any,
        rec_id: str,
        page_ctx: Any,
    ) -> RecordStub:
        item_start = _coerce_int(item.get("not_before") if item.get("not_before") is not None else item.get("dat_jahr_a"))
        item_end = _coerce_int(item.get("not_after") if item.get("not_after") is not None else item.get("dat_jahr_e"))
        ext_url = f"https://edh.ub.uni-heidelberg.de/edh/inschrift/{rec_id}"
        monument_type = _clean_text(item.get("type_of_monument") or item.get("denkmaltyp"))
        inscr_type = _clean_text(item.get("type_of_inscription") or item.get("inschriftgattung"))
        title = (
            _clean_text(item.get("title"))
            or (f"{monument_type} ({inscr_type})" if monument_type and inscr_type else monument_type or inscr_type)
            or f"Inscription {rec_id}"
        )
        date_disp = _clean_text(item.get("date_display"), max_len=255) or _format_edh_date_display(item_start, item_end)
        pres_loc = _clean_text(item.get("repository") or item.get("aufbewahrung"), max_len=255) or self.present_location
        return RecordStub(
            source_record_id=rec_id,
            item_start=item_start,
            item_end=item_end,
            inventory_number=rec_id,
            external_url=ext_url,
            title=title,
            date_display=date_disp,
            present_location=pres_loc,
        )

    def _build_candidate(
        self,
        item: Any,
        stub: RecordStub,
        *,
        matched_kw: str,
        page_ctx: Any,
    ) -> Optional[Dict[str, Any]]:
        hd_nr = stub.source_record_id
        photo_urls = self._extract_photo_urls(item.get("fotos"))
        if not photo_urls:
            photo_urls = self._fetch_photos_for_hd(hd_nr)
        if not photo_urls:
            return None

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
        dimensions_display = format_dimensions_cm(height, width, depth)

        lat = _coerce_float(item.get("latitude"), digits=6)
        lon = _coerce_float(item.get("longitude"), digits=6)
        if lat is None or lon is None:
            coords = item.get("coordinates")
            if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                lat = _coerce_float(coords[0], digits=6)
                lon = _coerce_float(coords[1], digits=6)

        citation = (
            f'Epigraphic Database Heidelberg (EDH). "{stub.title}" ({hd_nr}). '
            f"{stub.date_display}. {material or 'Unknown medium'}. {stub.external_url}"
        ).strip()

        images = build_candidate_images(
            photo_urls,
            citation=citation,
            source_prefix=self.source_prefix,
            record_id=hd_nr,
        )
        if not images:
            return None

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

        return build_scored_candidate(
            self,
            source_record_id=hd_nr,
            matched_keyword=matched_kw,
            object_type=stub.title,
            date_display=stub.date_display,
            item_start=stub.item_start,
            item_end=stub.item_end,
            images=images,
            inventory_number=stub.inventory_number,
            material=material,
            findspot=findspot,
            production_location=province,
            present_location=stub.present_location,
            latitude=lat,
            longitude=lon,
            description=description,
            date_basis=_clean_text(item.get("date_basis") or "Epigraphic dating"),
            width=width,
            height=height,
            depth=depth,
            dimensions_display=dimensions_display,
            completeness=infer_completeness(stub.title, description, transcription),
            inscription_present=True if transcription else None,
            inscription_1=transcription,
            object_group=inscr_type or monument_type,
            publications=publications,
            external_url=stub.external_url,
            tags=tags,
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
