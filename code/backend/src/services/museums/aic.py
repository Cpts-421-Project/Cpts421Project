"""The Art Institute of Chicago Public Collection API v1 adapter."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from .base import (
    USER_AGENT,
    _clean_text,
    _coerce_float,
    _coerce_int,
    _request_json,
    build_candidate_images,
    build_scored_candidate,
    filter_unique_safe_urls,
    infer_completeness,
    strip_html,
)
from .provenance import MuseumProvenanceRule, _AIC_URL_RE
from .rest_bases import PaginatedSearchLibraryAdapter, RecordStub


class ArtInstituteChicagoAdapter(PaginatedSearchLibraryAdapter):
    """Adapter for The Art Institute of Chicago Public Collection API v1."""

    museum_id: MuseumKey = "aic"
    museum_name = "Art Institute of Chicago"
    present_location = "The Art Institute of Chicago, Chicago"
    description = "AIC Public Collection API v1 + IIIF Image Service (public domain works)."
    source_prefix = "AIC"
    api_domains = ("api.artic.edu",)
    image_domains = ("www.artic.edu",)
    recovery_priority = 30
    provenance_rule = MuseumProvenanceRule(
        museum_id="aic",
        url_patterns=(_AIC_URL_RE,),
        location_substrings=("art institute of chicago",),
    )
    search_url = "https://api.artic.edu/api/v1/artworks/search"
    start_page = 1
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
                                    "query": keyword,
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
                "q": keyword,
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
            defer_on_lag=True,
        ) or {}
        iiif_base = ((data.get("config") or {}).get("iiif_url") or "https://www.artic.edu/iiif/2").rstrip("/")
        return data.get("data") or [], iiif_base

    def _extract_page_identity(
        self,
        item: Any,
        page_ctx: Any,
    ) -> Optional[Tuple[str, str]]:
        rec_id = str(item.get("id") or "")
        page_key = rec_id or _clean_text(item.get("main_reference_number")) or _clean_text(item.get("title")) or ""
        return rec_id, page_key

    def _extract_item_stub(
        self,
        item: Any,
        rec_id: str,
        page_ctx: Any,
    ) -> RecordStub:
        item_start = _coerce_int(item.get("date_start"))
        item_end = _coerce_int(item.get("date_end"))
        inv = _clean_text(item.get("main_reference_number"), max_len=100) or (f"AIC-{rec_id}" if rec_id else None)
        ext_url = f"https://www.artic.edu/artworks/{rec_id}" if rec_id else None
        title = _clean_text(item.get("title")) or _clean_text(item.get("artwork_type_title")) or "Untitled Artifact"
        date_disp = _clean_text(item.get("date_display"), max_len=255) or f"{item_start}–{item_end}"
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
        iiif_base = str(page_ctx or "https://www.artic.edu/iiif/2")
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
            f"The Art Institute of Chicago. \"{stub.title}.\" {stub.date_display}. "
            f"{medium or 'Unknown medium'}. {stub.external_url or ''}"
        ).strip()

        img_ids: List[str] = []
        if item.get("image_id"):
            img_ids.append(str(item["image_id"]))
        for alt_id in item.get("alt_image_ids") or []:
            if len(img_ids) >= 3:
                break
            if alt_id and str(alt_id) not in img_ids:
                img_ids.append(str(alt_id))

        raw_urls = [f"{iiif_base}/{img_id}/full/843,/0/default.jpg" for img_id in img_ids]
        images = build_candidate_images(
            raw_urls,
            citation=citation,
            source_prefix=self.source_prefix,
            record_id=stub.inventory_number or stub.source_record_id,
        )
        if not images:
            return None

        subject_titles = list(item.get("subject_titles") or [])
        raw_tags = list(subject_titles[:4]) + list((item.get("term_titles") or [])[:8])
        raw_tags.extend([item.get("style_title"), item.get("artwork_type_title"), matched_kw])
        thumb_obj = item.get("thumbnail") if isinstance(item.get("thumbnail"), dict) else {}
        visual_alt_text = _clean_text(thumb_obj.get("alt_text"))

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
            material=medium,
            findspot=origin,
            production_location=origin,
            description=description,
            date_basis=_clean_text(item.get("style_title")),
            width=width,
            height=height,
            depth=depth,
            dimensions_display=_clean_text(item.get("dimensions"), max_len=255),
            completeness=infer_completeness(stub.title, description),
            inscription_present=True if inscr_text else None,
            inscription_1=inscr_text,
            object_group=_clean_text(item.get("artwork_type_title"), max_len=255),
            publications=strip_html(item.get("publication_history")),
            external_url=stub.external_url,
            tags=raw_tags,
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
