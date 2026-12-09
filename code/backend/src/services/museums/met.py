"""The Metropolitan Museum of Art Open Access API v1.1 adapter."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from ..worker_depiction_scorer import expand_met_subject_tags, prepare_worker_keywords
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
)
from .provenance import MuseumProvenanceRule, _MET_SRC_RE, _MET_URL_RE
from .rest_bases import RecordStub, SearchPass, TwoPhaseDetailLibraryAdapter


class MetMuseumAdapter(TwoPhaseDetailLibraryAdapter):
    """Adapter for The Metropolitan Museum of Art Collection API v1.1."""

    museum_id: MuseumKey = "met"
    museum_name = "The Metropolitan Museum of Art"
    present_location = "The Metropolitan Museum of Art, New York"
    description = "Met Collection Open Access API v1.1 (CC0 public domain antiquities and medieval art)."
    source_prefix = "Met Object ID"
    api_domains = ("collectionapi.metmuseum.org",)
    image_domains = ("images.metmuseum.org",)
    recovery_priority = 20
    provenance_rule = MuseumProvenanceRule(
        museum_id="met",
        url_patterns=(_MET_URL_RE,),
        source_id_patterns=(_MET_SRC_RE,),
        location_substrings=("metropolitan museum",),
    )
    search_url = "https://collectionapi.metmuseum.org/public/collection/v1.1/search"
    object_url = "https://collectionapi.metmuseum.org/public/collection/v1/objects"
    start_page = 0
    page_limit_multiplier = 3
    page_limit_max = 50
    broad_detail_multiplier = 4
    broad_detail_max = 40
    worker_detail_multiplier = 5
    worker_detail_max = 60

    def _build_search_passes(
        self,
        keywords: List[str],
        *,
        worker_focused: bool,
    ) -> List[SearchPass]:
        if worker_focused:
            effective_keywords = prepare_worker_keywords(keywords, worker_focused=True)
            aat_tags = expand_met_subject_tags(
                effective_keywords,
                max_tags=min(40, max(12, len(effective_keywords) * 2)),
            )
            return [
                SearchPass(terms=aat_tags, pass_config=True, interleave=True),
                SearchPass(terms=effective_keywords, pass_config=False, interleave=True),
            ]
        return [SearchPass(terms=list(keywords), pass_config=False, interleave=False)]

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
            "hasImages": "true",
            "q": term,
            "dateBegin": date_start,
            "dateEnd": date_end,
            "limit": page_limit,
            "offset": page * page_limit,
        }
        if pass_config:
            params["tags"] = "true"
        if location_terms:
            params["geoLocation"] = "|".join(location_terms)
        data = _request_json(
            "GET",
            self.search_url,
            params=params,
            timeout=10,
            defer_on_lag=True,
        ) or {}
        return data.get("objectIDs") or []

    def _extract_search_hit(
        self,
        raw_hit: Any,
    ) -> Optional[Tuple[str, Any, Optional[str]]]:
        if raw_hit is None:
            return None
        return str(raw_hit), None, None

    def _fetch_detail(
        self,
        rec_id: str,
        search_item: Any,
    ) -> Optional[Tuple[Any, Any]]:
        obj_data = _request_json(
            "GET",
            f"{self.object_url}/{rec_id}",
            timeout=8,
            allow_404=True,
            defer_on_lag=True,
        )
        if not obj_data:
            return None
        return obj_data, None

    def _should_include_detail(
        self,
        detail: Any,
        search_item: Any,
        detail_ctx: Any,
    ) -> bool:
        return detail.get("isPublicDomain") is not False

    def _extract_detail_stub(
        self,
        detail: Any,
        rec_id: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> RecordStub:
        item_start = _coerce_int(detail.get("objectBeginDate"))
        item_end = _coerce_int(detail.get("objectEndDate"))
        inv = _clean_text(detail.get("accessionNumber"), max_len=100) or rec_id
        ext_url = _sanitize_https_url(detail.get("objectURL"))
        title = _clean_text(detail.get("title")) or _clean_text(detail.get("objectName")) or "Untitled Artifact"
        date_disp = _clean_text(detail.get("objectDate"), max_len=255) or f"{item_start}–{item_end}"
        return RecordStub(
            source_record_id=rec_id,
            item_start=item_start,
            item_end=item_end,
            inventory_number=inv,
            external_url=ext_url,
            title=title,
            date_display=date_disp,
            present_location=_clean_text(detail.get("repository"), max_len=255) or self.present_location,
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
        medium = _clean_text(detail.get("medium"), max_len=255)
        findspot_parts = [
            _clean_text(detail.get(k))
            for k in ("excavation", "locale", "city", "region", "country")
        ]
        findspot = ", ".join(dict.fromkeys(p for p in findspot_parts if p)) or None
        culture = _clean_text(detail.get("culture"), max_len=255)
        period = _clean_text(detail.get("period"))
        dynasty = _clean_text(detail.get("dynasty"))
        reign = _clean_text(detail.get("reign"))
        date_basis = "; ".join(p for p in (period, dynasty, reign, culture) if p) or None

        height = width = depth = None
        weight = None
        for m in detail.get("measurements") or []:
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

        classification = _clean_text(detail.get("classification"))
        credit = _clean_text(detail.get("creditLine"))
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

        artist = _clean_text(detail.get("artistDisplayName"))
        citation = (
            f"{artist + '. ' if artist else ''}{stub.title}. {stub.date_display}. "
            f"{medium or 'Unknown medium'}. {self.present_location}. {stub.external_url or ''}"
        ).strip()

        raw_imgs: List[str] = []
        primary = detail.get("primaryImage") or detail.get("primaryImageSmall")
        if isinstance(primary, str):
            raw_imgs.append(primary)
        for add_url in detail.get("additionalImages") or []:
            if isinstance(add_url, str):
                raw_imgs.append(add_url)

        images = build_candidate_images(
            raw_imgs,
            citation=citation,
            source_prefix=self.source_prefix,
            record_id=stub.source_record_id,
        )
        if not images:
            return None

        subject_tags = [t.get("term") for t in (detail.get("tags") or []) if isinstance(t, dict)]
        tags = list(subject_tags)
        tags.extend([culture, period, matched_kw])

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
            findspot=_clean_text(findspot, max_len=255),
            production_location=culture,
            present_location=stub.present_location,
            description=description,
            date_basis=date_basis,
            width=width,
            height=height,
            depth=depth,
            dimensions_display=_clean_text(detail.get("dimensions"), max_len=255),
            weight=weight,
            completeness=infer_completeness(stub.title, detail.get("objectName"), description),
            object_group=_clean_text(detail.get("department"), max_len=255),
            external_url=stub.external_url,
            tags=tags,
            subject_tags=subject_tags,
            object_name=_clean_text(detail.get("objectName")),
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
