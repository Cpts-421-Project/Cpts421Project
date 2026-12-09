"""Victoria and Albert Museum API v2 + Framemark IIIF adapter."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from ..worker_depiction_scorer import prepare_worker_keywords
from .base import (
    _clean_text,
    _coerce_float,
    _request_json,
    build_candidate_images,
    build_scored_candidate,
    filter_unique_safe_urls,
    infer_completeness,
    strip_html,
)
from .provenance import MuseumProvenanceRule, _VAM_SRC_RE, _VAM_URL_RE
from .rest_bases import RecordStub, SearchPass, TwoPhaseDetailLibraryAdapter


class VamMuseumAdapter(TwoPhaseDetailLibraryAdapter):
    """Adapter for the Victoria and Albert Museum API v2."""

    museum_id: MuseumKey = "vam"
    museum_name = "Victoria and Albert Museum"
    present_location = "Victoria and Albert Museum, London"
    description = "V&A Collection API v2 + Framemark IIIF Image Service."
    source_prefix = "V&A"
    api_domains = ("api.vam.ac.uk",)
    image_domains = ("framemark.vam.ac.uk",)
    recovery_priority = 10
    provenance_rule = MuseumProvenanceRule(
        museum_id="vam",
        url_patterns=(_VAM_URL_RE,),
        source_id_patterns=(_VAM_SRC_RE,),
        location_substrings=("victoria and albert",),
    )
    search_url = "https://api.vam.ac.uk/v2/objects/search"
    detail_url = "https://api.vam.ac.uk/v2/museumobject"
    start_page = 1

    def _build_search_passes(
        self,
        keywords: List[str],
        *,
        worker_focused: bool,
    ) -> List[SearchPass]:
        if worker_focused:
            search_keywords = prepare_worker_keywords(keywords, worker_focused=True)
            return [
                SearchPass(terms=search_keywords, pass_config="q_object_title", interleave=True),
                SearchPass(terms=search_keywords, pass_config="q", interleave=True),
            ]
        return [SearchPass(terms=list(keywords), pass_config="q", interleave=False)]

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
        params: Dict[str, Any] = {
            pass_config: term,
            "year_made_from": date_start,
            "year_made_to": date_end,
            "images_exist": 1,
            "page_size": page_limit,
        }
        if page > 1:
            params["page"] = page
        if len(location_terms) == 1:
            params["q_place_name"] = location_terms[0]
        data = _request_json(
            "GET",
            self.search_url,
            params=params,
            timeout=10,
            defer_on_lag=True,
        ) or {}
        return data.get("records") or []

    def _extract_search_hit(
        self,
        raw_hit: Any,
    ) -> Optional[Tuple[str, Any, Optional[str]]]:
        if not isinstance(raw_hit, dict):
            return None
        sn = raw_hit.get("systemNumber")
        if not sn:
            return None
        acc = _clean_text(raw_hit.get("accessionNumber"), max_len=100)
        return sn, None, acc

    def _fetch_detail(
        self,
        rec_id: str,
        search_item: Any,
    ) -> Optional[Tuple[Any, Any]]:
        detail = _request_json(
            "GET",
            f"{self.detail_url}/{rec_id}",
            timeout=8,
            allow_404=True,
            defer_on_lag=True,
        )
        if not detail or not isinstance(detail.get("record"), dict):
            return None
        rec = detail["record"]
        return rec, self._parse_dates(rec)

    def _extract_detail_stub(
        self,
        detail: Any,
        rec_id: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> RecordStub:
        item_start, item_end, date_disp, _date_basis = detail_ctx
        inv = _clean_text(detail.get("accessionNumber"), max_len=100) or rec_id
        ext_url = f"https://collections.vam.ac.uk/item/{rec_id}"
        titles = detail.get("titles") or []
        primary_title = (
            _clean_text(titles[0].get("title")) if titles and isinstance(titles[0], dict) else None
        )
        title = primary_title or _clean_text(detail.get("objectType")) or "Untitled Artifact"
        return RecordStub(
            source_record_id=rec_id,
            item_start=item_start,
            item_end=item_end,
            inventory_number=inv,
            external_url=ext_url,
            title=title,
            date_display=date_disp,
        )

    @staticmethod
    def _parse_iso_year(raw: Any) -> Optional[int]:
        if not raw:
            return None
        match = re.match(r"^\s*(-?\d+)", str(raw))
        return int(match.group(1)) if match else None

    def _parse_dates(self, rec: Dict[str, Any]) -> Tuple[Optional[int], Optional[int], str, Optional[str]]:
        prod_dates = rec.get("productionDates") or []
        if prod_dates and isinstance(prod_dates[0], dict):
            date_obj = prod_dates[0].get("date") or {}
            assoc_obj = prod_dates[0].get("association") or {}
            earliest = self._parse_iso_year(date_obj.get("earliest"))
            latest = self._parse_iso_year(date_obj.get("latest"))
            text = _clean_text(date_obj.get("text"), max_len=255) or f"{earliest}–{latest}"
            basis = _clean_text(assoc_obj.get("text"))
            return earliest, latest, text, basis
        return None, None, "Unknown", None

    def _build_detail_candidate(
        self,
        detail: Any,
        stub: RecordStub,
        *,
        matched_kw: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> Optional[Dict[str, Any]]:
        _item_start, _item_end, _date_disp, date_basis = detail_ctx
        sn = stub.source_record_id
        findspot = None
        production_location = None
        for po in detail.get("placesOfOrigin") or []:
            if not isinstance(po, dict):
                continue
            place_name = _clean_text((po.get("place") or {}).get("text"), max_len=255)
            assoc = ((po.get("association") or {}).get("text") or "").lower()
            if not place_name:
                continue
            if "found" in assoc or "excavat" in assoc:
                findspot = findspot or place_name
            else:
                production_location = production_location or place_name

        if not findspot and production_location:
            findspot = production_location

        height = width = depth = None
        weight = None
        unit = "cm"
        dim_notes = []
        for d in detail.get("dimensions") or []:
            if not isinstance(d, dict):
                continue
            dim_name = (d.get("dimension") or "").lower()
            dim_val = _coerce_float(d.get("value"))
            dim_unit = _clean_text(d.get("unit")) or "cm"
            if d.get("value"):
                dim_notes.append(f"{d.get('dimension')}: {d.get('value')} {dim_unit}".strip())
            if dim_name == "height" and height is None:
                height = dim_val
                unit = dim_unit
            elif dim_name in ("width", "diameter") and width is None:
                width = dim_val
            elif dim_name == "depth" and depth is None:
                depth = dim_val
            elif dim_name == "weight" and weight is None and d.get("value"):
                weight = f"{d.get('value')} {dim_unit}".strip()

        inscr_texts = []
        for m in detail.get("marksAndInscriptions") or []:
            if isinstance(m, dict):
                txt = _clean_text(m.get("content") or m.get("description") or m.get("text"))
                if txt:
                    inscr_texts.append(txt)

        bib_refs = []
        for b in detail.get("bibliographicReferences") or []:
            if isinstance(b, dict):
                txt = _clean_text(b.get("free") or (b.get("reference") or {}).get("text"))
                if txt:
                    bib_refs.append(txt)

        summary = strip_html(detail.get("summaryDescription"))
        physical = strip_html(detail.get("physicalDescription"))
        brief = strip_html(detail.get("briefDescription"))
        description = " ".join(p for p in (summary, physical) if p) or brief or None

        medium = _clean_text(detail.get("materialsAndTechniques"), max_len=255)
        citation = (
            f"Victoria and Albert Museum. \"{stub.title}.\" {stub.date_display}. "
            f"{medium or 'Unknown medium'}. {stub.external_url}"
        ).strip()

        raw_img_entries = [
            (
                f"https://framemark.vam.ac.uk/collections/{img_id}/full/!800,800/0/default.jpg",
                f"V&A {sn} / {img_id}",
            )
            for img_id in (detail.get("images") or [])[:3]
            if img_id
        ]
        images = build_candidate_images(raw_img_entries, citation=citation)
        if not images:
            return None

        content_people = [
            _clean_text(p.get("name") or p.get("text"))
            for p in (detail.get("contentPerson") or [])
            if isinstance(p, dict)
        ]
        cat_tags: List[Optional[str]] = [
            c.get("text") for c in (detail.get("categories") or []) if isinstance(c, dict)
        ]
        tags: List[Optional[str]] = list(cat_tags) + [p for p in content_people if p]
        tags.extend(m.get("text") for m in (detail.get("materials") or []) if isinstance(m, dict))
        tags.extend(s.get("text") for s in (detail.get("styles") or []) if isinstance(s, dict))
        tags.extend([detail.get("objectType"), matched_kw])

        vam_subject_tags = [p for p in content_people if p] + [c for c in cat_tags if c]
        return build_scored_candidate(
            self,
            source_record_id=sn,
            matched_keyword=matched_kw,
            object_type=stub.title,
            date_display=stub.date_display,
            item_start=stub.item_start,
            item_end=stub.item_end,
            images=images,
            inventory_number=stub.inventory_number,
            material=medium,
            findspot=findspot,
            production_location=production_location,
            description=description,
            date_basis=date_basis,
            width=width,
            height=height,
            depth=depth,
            unit=unit[:20],
            dimensions_display=_clean_text(detail.get("dimensionsNote") or "; ".join(dim_notes), max_len=255),
            weight=weight[:100] if weight else None,
            completeness=infer_completeness(stub.title, description),
            inscription_present=True if inscr_texts else None,
            inscription_1=inscr_texts[0] if len(inscr_texts) > 0 else None,
            inscription_2=inscr_texts[1] if len(inscr_texts) > 1 else None,
            object_group=_clean_text(detail.get("collectionCode"), max_len=255),
            publications="; ".join(bib_refs) if bib_refs else None,
            external_url=stub.external_url,
            tags=tags,
            subject_tags=vam_subject_tags,
            object_name=_clean_text(detail.get("objectType")),
            extra_description=brief if brief and brief != description else None,
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover V&A Framemark IIIF image URLs from source IDs or `collections.vam.ac.uk` URL."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        vam_urls: List[Optional[str]] = []
        for src_id in source_ids:
            m = re.search(r"V&A\s+\S+\s*/\s*([A-Za-z0-9_-]+)", src_id)
            if m:
                vam_urls.append(
                    f"https://framemark.vam.ac.uk/collections/{m.group(1)}/full/!800,800/0/default.jpg"
                )
        filtered_vam = filter_unique_safe_urls(vam_urls)
        if filtered_vam:
            return filtered_vam

        vam_ext_match = re.search(r"collections\.vam\.ac\.uk/item/([A-Za-z0-9_-]+)", ext_url, re.IGNORECASE)
        if not vam_ext_match:
            return []

        sn = vam_ext_match.group(1)
        try:
            detail = _request_json("GET", f"{self.detail_url}/{sn}", timeout=8, allow_404=True)
            rec = (detail or {}).get("record") or {}
            api_vam_urls = [
                f"https://framemark.vam.ac.uk/collections/{img_id}/full/!800,800/0/default.jpg"
                for img_id in (rec.get("images") or [])[:3]
                if img_id
            ]
            return filter_unique_safe_urls(api_vam_urls)
        except Exception as exc:
            app_logger.warning("Failed V&A image recovery for object %s: %s", getattr(obj, "id", None), exc)
        return []
