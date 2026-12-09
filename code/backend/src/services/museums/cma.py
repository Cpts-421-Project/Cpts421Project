"""The Cleveland Museum of Art Open Access API adapter."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from .base import (
    _clean_text,
    _coerce_float,
    _coerce_int,
    _request_json,
    _sanitize_https_url,
    build_candidate_images,
    build_scored_candidate,
    filter_unique_safe_urls,
    infer_completeness,
    strip_html,
)
from .provenance import MuseumProvenanceRule, _CMA_INV_RE, _extract_cma_url
from .rest_bases import PaginatedSearchLibraryAdapter, RecordStub


class ClevelandMuseumAdapter(PaginatedSearchLibraryAdapter):
    """Adapter for The Cleveland Museum of Art Open Access API."""

    museum_id: MuseumKey = "cma"
    museum_name = "Cleveland Museum of Art"
    present_location = "The Cleveland Museum of Art, Cleveland"
    description = "CMA Open Access API (CC0 artworks with measurements, provenance, and inscriptions)."
    source_prefix = "CMA"
    api_domains = ("openaccess-api.clevelandart.org",)
    image_domains = ("openaccess-cdn.clevelandart.org",)
    recovery_priority = 40
    provenance_rule = MuseumProvenanceRule(
        museum_id="cma",
        custom_url_extractor=_extract_cma_url,
        inventory_patterns=(_CMA_INV_RE,),
        location_substrings=("cleveland museum",),
    )
    search_url = "https://openaccess-api.clevelandart.org/api/artworks/"
    start_page = 0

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
        params: Dict[str, Any] = {
            "q": f"{keyword} {location_terms[0]}" if len(location_terms) == 1 else keyword,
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
            defer_on_lag=True,
        ) or {}
        return data.get("data") or [], None

    def _extract_page_identity(
        self,
        item: Any,
        page_ctx: Any,
    ) -> Optional[Tuple[str, str]]:
        rec_id = str(item.get("id") or "")
        page_key = rec_id or _clean_text(item.get("accession_number")) or _clean_text(item.get("title")) or ""
        return rec_id, page_key

    def _extract_item_stub(
        self,
        item: Any,
        rec_id: str,
        page_ctx: Any,
    ) -> RecordStub:
        item_start = _coerce_int(item.get("creation_date_earliest"))
        item_end = _coerce_int(item.get("creation_date_latest"))
        inv = _clean_text(item.get("accession_number"), max_len=100) or (f"CMA-{rec_id}" if rec_id else None)
        ext_url = _sanitize_https_url(item.get("url"))
        title = _clean_text(item.get("title")) or _clean_text(item.get("type")) or "Untitled Artifact"
        date_disp = _clean_text(item.get("creation_date") or item.get("date_text"), max_len=255) or f"{item_start}–{item_end}"
        return RecordStub(
            source_record_id=rec_id,
            item_start=item_start,
            item_end=item_end,
            inventory_number=inv,
            external_url=ext_url,
            title=title,
            date_display=date_disp,
        )

    def _build_candidate(
        self,
        item: Any,
        stub: RecordStub,
        *,
        matched_kw: str,
        page_ctx: Any,
    ) -> Optional[Dict[str, Any]]:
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
            f"The Cleveland Museum of Art. \"{stub.title}.\" {stub.date_display}. "
            f"{_clean_text(item.get('technique')) or 'Unknown medium'}. {stub.external_url or ''}"
        ).strip()

        raw_imgs: List[str] = []
        web_url = ((item.get("images") or {}).get("web") or {}).get("url")
        if isinstance(web_url, str):
            raw_imgs.append(web_url)
        for alt in item.get("alternate_images") or []:
            alt_url = (alt.get("web") or {}).get("url") if isinstance(alt, dict) else None
            if isinstance(alt_url, str):
                raw_imgs.append(alt_url)

        images = build_candidate_images(
            raw_imgs,
            citation=citation,
            source_prefix=self.source_prefix,
            record_id=stub.inventory_number or stub.source_record_id,
        )
        if not images:
            return None

        tags = list(culture_list) + [item.get("type"), item.get("department"), matched_kw]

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
            material=_clean_text(item.get("technique"), max_len=255),
            findspot=_clean_text(item.get("find_spot"), max_len=255),
            production_location=_clean_text(culture_str, max_len=255),
            description=description,
            date_basis=_clean_text(culture_str),
            width=width,
            height=height,
            depth=depth,
            dimensions_display=_clean_text(item.get("measurements"), max_len=255),
            completeness=infer_completeness(stub.title, description),
            inscription_present=True if inscr_list else None,
            inscription_1=inscr_list[0] if len(inscr_list) > 0 else None,
            inscription_2=inscr_list[1] if len(inscr_list) > 1 else None,
            object_group=_clean_text(item.get("collection") or item.get("department"), max_len=255),
            publications=publications,
            external_url=stub.external_url,
            tags=tags,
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
