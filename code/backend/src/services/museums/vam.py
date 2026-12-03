"""Victoria and Albert Museum API v2 + Framemark IIIF adapter."""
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
from ..worker_depiction_scorer import interleave_keyword_buckets, prepare_worker_keywords


class VamMuseumAdapter(BaseMuseumAdapter):
    """Adapter for the Victoria and Albert Museum API v2."""

    museum_id: MuseumKey = "vam"
    museum_name = "Victoria and Albert Museum"
    present_location = "Victoria and Albert Museum, London"
    description = "V&A Collection API v2 + Framemark IIIF Image Service."
    search_url = "https://api.vam.ac.uk/v2/objects/search"
    detail_url = "https://api.vam.ac.uk/v2/museumobject"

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
        queued: List[Tuple[str, str]] = []
        seen_sys: Set[str] = set()
        detail_cap = min(limit * 5, 45) if worker_focused else min(limit * 3, 30)
        page_limit = min(limit * 2, 25)

        def _collect_vam_buckets(param_name: str, kw_list: List[str], idx_offset: int, total_q: int, remaining_cap: int) -> List[List[Tuple[str, str]]]:
            nonlocal fetched_count, duplicates_skipped, rejected_skipped
            buckets: List[List[Tuple[str, str]]] = []
            collected = 0
            for offset_idx, kw in enumerate(kw_list, start=1):
                if cancel_event and cancel_event.is_set():
                    break
                if collected >= remaining_cap:
                    break
                _emit_progress(progress_callback, {
                    "type": "keyword_searching",
                    "museum_id": self.museum_id,
                    "museum_name": self.museum_name,
                    "keyword": kw,
                    "keyword_index": idx_offset + offset_idx,
                    "total_keywords": total_q,
                    "fetched_count": fetched_count,
                    "new_count": len(pool) if worker_focused else len(candidates),
                    "duplicates_skipped": duplicates_skipped,
                    "rejected_skipped": rejected_skipped,
                    "filtered_non_worker": filtered_non_worker,
                    "message": f'{self.museum_name}: searching "{kw}" ({idx_offset + offset_idx}/{total_q})',
                })
                bucket: List[Tuple[str, str]] = []
                for page in range(1, MAX_PAGES_PER_KEYWORD + 1):
                    stop_bucket = False
                    if cancel_event and cancel_event.is_set():
                        break
                    if collected >= remaining_cap:
                        break
                    params: Dict[str, Any] = {
                        param_name: kw,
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
                    ) or {}
                    records = data.get("records") or []
                    unseen_on_page = 0
                    for rec in records:
                        sn = rec.get("systemNumber")
                        if not sn or sn in seen_sys:
                            continue
                        unseen_on_page += 1
                        seen_sys.add(sn)
                        acc = _clean_text(rec.get("accessionNumber"), max_len=100)
                        reason = index.match_reason(
                            museum_id=self.museum_id,
                            inventory_number=acc,
                            source_record_id=sn,
                        )
                        if reason is not None:
                            fetched_count += 1
                            duplicates_skipped += 1
                            if reason == "rejected":
                                rejected_skipped += 1
                            continue
                        bucket.append((sn, kw))
                        collected += 1
                        if collected >= remaining_cap:
                            stop_bucket = True
                            break
                    if stop_bucket or len(records) < page_limit or unseen_on_page == 0:
                        break
                if bucket:
                    buckets.append(bucket)
            return buckets

        if worker_focused:
            search_keywords = prepare_worker_keywords(keywords, worker_focused=True)[:12]
            title_buckets = _collect_vam_buckets(
                "q_object_title",
                search_keywords,
                idx_offset=0,
                total_q=max(1, len(search_keywords) * 2),
                remaining_cap=detail_cap,
            )
            queued = interleave_keyword_buckets(title_buckets, detail_cap)
            if len(queued) < detail_cap:
                gen_buckets = _collect_vam_buckets(
                    "q",
                    search_keywords,
                    idx_offset=len(search_keywords),
                    total_q=max(1, len(search_keywords) * 2),
                    remaining_cap=detail_cap - len(queued),
                )
                queued.extend(interleave_keyword_buckets(gen_buckets, detail_cap - len(queued)))
        else:
            kw_buckets = _collect_vam_buckets(
                "q",
                list(keywords),
                idx_offset=0,
                total_q=max(1, len(keywords)),
                remaining_cap=detail_cap,
            )
            for b in kw_buckets:
                queued.extend(b)
                if len(queued) >= detail_cap:
                    queued = queued[:detail_cap]
                    break

        detail_total = len(queued)
        pool_cap = min(limit * 2, detail_cap) if worker_focused else limit
        for detail_idx, (sn, matched_kw) in enumerate(queued, start=1):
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
            detail = _request_json("GET", f"{self.detail_url}/{sn}", timeout=8, allow_404=True)
            if not detail or not isinstance(detail.get("record"), dict):
                continue
            fetched_count += 1
            rec = detail["record"]

            item_start, item_end, date_disp, date_basis = self._parse_dates(rec)
            if not _dates_overlap(item_start, item_end, date_start, date_end):
                continue

            inv = _clean_text(rec.get("accessionNumber"), max_len=100) or sn
            ext_url = f"https://collections.vam.ac.uk/item/{sn}"
            titles = rec.get("titles") or []
            primary_title = (
                _clean_text(titles[0].get("title")) if titles and isinstance(titles[0], dict) else None
            )
            title = primary_title or _clean_text(rec.get("objectType")) or "Untitled Artifact"

            reason = index.match_reason(
                museum_id=self.museum_id,
                inventory_number=inv,
                source_record_id=sn,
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

            parsed = self._parse_record(rec, sn, inv, title, date_disp, item_start, item_end, date_basis, matched_kw, ext_url)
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
                source_record_id=sn,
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

    def _parse_record(
        self,
        rec: Dict[str, Any],
        sn: str,
        inv: str,
        title: str,
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        date_basis: Optional[str],
        matched_kw: str,
        ext_url: str,
    ) -> Dict[str, Any]:
        findspot = None
        production_location = None
        for po in rec.get("placesOfOrigin") or []:
            if not isinstance(po, dict):
                continue
            place_name = _clean_text((po.get("place") or {}).get("text"), max_len=255)
            assoc = ((po.get("association") or {}).get("text") or "").lower()
            if not place_name:
                continue
            if "found" in assoc or "excavat" in assoc:
                findspot = findspot or place_name
            elif "made" in assoc or "manufactur" in assoc or "produc" in assoc:
                production_location = production_location or place_name
            else:
                production_location = production_location or place_name

        if not findspot and production_location:
            findspot = production_location

        height = width = depth = None
        weight = None
        unit = "cm"
        dim_notes = []
        for d in rec.get("dimensions") or []:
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
        for m in rec.get("marksAndInscriptions") or []:
            if isinstance(m, dict):
                txt = _clean_text(m.get("content") or m.get("description") or m.get("text"))
                if txt:
                    inscr_texts.append(txt)

        bib_refs = []
        for b in rec.get("bibliographicReferences") or []:
            if isinstance(b, dict):
                txt = _clean_text(b.get("free") or (b.get("reference") or {}).get("text"))
                if txt:
                    bib_refs.append(txt)

        summary = strip_html(rec.get("summaryDescription"))
        physical = strip_html(rec.get("physicalDescription"))
        brief = strip_html(rec.get("briefDescription"))
        description = " ".join(p for p in (summary, physical) if p) or brief or None

        medium = _clean_text(rec.get("materialsAndTechniques"), max_len=255)
        citation = (
            f"Victoria and Albert Museum. \"{title}.\" {date_disp}. "
            f"{medium or 'Unknown medium'}. {ext_url}"
        ).strip()

        images = []
        for seq, img_id in enumerate((rec.get("images") or [])[:3], start=1):
            img_url = f"https://framemark.vam.ac.uk/collections/{img_id}/full/!800,800/0/default.jpg"
            if not is_safe_image_url(img_url):
                continue
            images.append({
                "file_url": img_url,
                "image_type": "Colour photo",
                "view_type": "Front" if seq == 1 else f"View {seq}",
                "image_sequence": len(images) + 1,
                "source_identifier": f"V&A {sn} / {img_id}",
                "source_citation": citation,
            })

        content_people = [
            _clean_text(p.get("name") or p.get("text"))
            for p in (rec.get("contentPerson") or [])
            if isinstance(p, dict)
        ]
        cat_tags: List[Optional[str]] = [
            c.get("text") for c in (rec.get("categories") or []) if isinstance(c, dict)
        ]
        tags: List[Optional[str]] = list(cat_tags) + [p for p in content_people if p]
        tags.extend(m.get("text") for m in (rec.get("materials") or []) if isinstance(m, dict))
        tags.extend(s.get("text") for s in (rec.get("styles") or []) if isinstance(s, dict))
        tags.extend([rec.get("objectType"), matched_kw])

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": sn,
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": medium,
            "findspot": findspot,
            "production_location": production_location,
            "present_location": self.present_location,
            "inventory_number": inv,
            "description": description,
            "date_display": date_disp,
            "date_start": item_start if item_start is not None else item_end or 0,
            "date_end": item_end if item_end is not None else item_start or 0,
            "date_basis": date_basis,
            "width": width,
            "height": height,
            "depth": depth,
            "unit": unit[:20],
            "dimensions_display": _clean_text(rec.get("dimensionsNote") or "; ".join(dim_notes), max_len=255),
            "weight": weight[:100] if weight else None,
            "completeness": infer_completeness(title, description),
            "inscription_present": True if inscr_texts else None,
            "inscription_1": inscr_texts[0] if len(inscr_texts) > 0 else None,
            "inscription_2": inscr_texts[1] if len(inscr_texts) > 1 else None,
            "object_group": _clean_text(rec.get("collectionCode"), max_len=255),
            "publications": "; ".join(bib_refs) if bib_refs else None,
            "external_url": ext_url,
            "tags": tags,
            "images": images,
        })
        vam_subject_tags = [p for p in content_people if p] + [c for c in cat_tags if c]
        return _apply_worker_score(
            candidate,
            subject_tags=vam_subject_tags,
            object_name=_clean_text(rec.get("objectType")),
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
