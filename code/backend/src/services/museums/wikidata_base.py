"""
Generalized Wikidata Action API + Wikimedia Commons collection adapter.
Allows zero-key museums represented in Wikidata (`P195` collection / `P276` location)
to be added declaratively by specifying `collection_qids`, `source_prefix`, and
optional `preferred_url_domains`.
"""
from __future__ import annotations

import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from ...logger import app_logger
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
    _sanitize_https_url,
    filter_unique_safe_urls,
    infer_completeness,
    strip_html,
)
from ..worker_depiction_scorer import interleave_keyword_buckets, prepare_worker_keywords


class WikidataCollectionAdapter(BaseMuseumAdapter):
    """Reusable adapter for museum collections indexed via Wikidata and Wikimedia Commons."""

    wikidata_api_url = "https://www.wikidata.org/w/api.php"
    commons_api_url = "https://commons.wikimedia.org/w/api.php"

    collection_qids: Tuple[str, ...] = ()
    source_prefix: str = "WD"
    preferred_url_domains: Tuple[str, ...] = ()

    EXCLUDED_INSTANCE_QIDS = frozenset({
        "Q5",         # human
        "Q33506",     # museum
        "Q43229",     # organization
        "Q16521",     # taxon
        "Q13442814",  # scholarly article
        "Q4167410",   # Wikimedia disambiguation page
        "Q4167836",   # Wikimedia category
        "Q11266439",  # Wikimedia template
    })
    LENGTH_TO_CM: Dict[str, float] = {
        "Q174728": 1.0,     # centimetre
        "Q174789": 0.1,     # millimetre
        "Q11573": 100.0,    # metre
        "Q218593": 2.54,    # inch
    }
    MASS_UNITS: Dict[str, str] = {
        "Q11570": "kg",
        "Q41803": "g",
    }
    RASTER_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif")

    @classmethod
    def _build_collection_clause(cls) -> str:
        clean_qids = [q.strip() for q in cls.collection_qids if isinstance(q, str) and q.strip()]
        if not clean_qids:
            raise ValueError(f"{cls.__name__} requires non-empty collection_qids")
        return "|".join(f"P195={qid}|P276={qid}" for qid in clean_qids)

    @staticmethod
    def _sanitize_search_term(kw: str) -> str:
        if not kw or not isinstance(kw, str):
            return ""
        cleaned = re.sub(r'["\'\\:;(){}\[\]~^*?!/|&<>]+', " ", kw)
        tokens = [tok.lstrip("+-") for tok in cleaned.split()]
        tokens = [tok for tok in tokens if tok]
        return " ".join(tokens)

    @staticmethod
    def _ordinal(n: int) -> str:
        if 11 <= (n % 100) <= 13:
            suffix = "th"
        else:
            suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix}"

    @staticmethod
    def _active_claims(claims: Dict[str, Any], prop: str) -> List[Dict[str, Any]]:
        raw = claims.get(prop) or []
        if not isinstance(raw, list):
            return []
        active = [c for c in raw if isinstance(c, dict) and c.get("rank") != "deprecated"]
        rank_order = {"preferred": 0, "normal": 1}
        active.sort(key=lambda c: rank_order.get(c.get("rank", "normal"), 1))
        return active

    @staticmethod
    def _extract_qid(snak: Optional[Dict[str, Any]]) -> Optional[str]:
        if not isinstance(snak, dict) or snak.get("snaktype") != "value":
            return None
        dv = snak.get("datavalue") or {}
        if dv.get("type") != "wikibase-entityid":
            return None
        val = dv.get("value") or {}
        qid = val.get("id")
        if isinstance(qid, str) and qid.startswith("Q"):
            return qid
        num_id = val.get("numeric-id")
        if isinstance(num_id, int):
            return f"Q{num_id}"
        return None

    @staticmethod
    def _extract_string(snak: Optional[Dict[str, Any]]) -> Optional[str]:
        if not isinstance(snak, dict) or snak.get("snaktype") != "value":
            return None
        dv = snak.get("datavalue") or {}
        dv_type = dv.get("type")
        val = dv.get("value")
        if dv_type == "string" and isinstance(val, str):
            return _clean_text(val)
        if dv_type == "monolingualtext" and isinstance(val, dict):
            return _clean_text(val.get("text"))
        if isinstance(val, str):
            return _clean_text(val)
        return None

    @classmethod
    def _parse_wikibase_time(
        cls,
        time_val: Optional[Dict[str, Any]],
    ) -> Tuple[Optional[int], Optional[int], Optional[str]]:
        if not isinstance(time_val, dict):
            return None, None, None
        raw_time = time_val.get("time")
        if not isinstance(raw_time, str):
            return None, None, None
        match = re.match(r"^\s*([+-])0*(\d+)-", raw_time)
        if not match:
            return None, None, None
        sign, digits = match.group(1), match.group(2)
        year = int(digits)
        if sign == "-" and year != 0:
            year = -year

        precision = time_val.get("precision")
        if not isinstance(precision, int):
            precision = 9

        if precision < 6:
            return None, None, None
        if precision >= 9:
            disp = f"{abs(year)} BCE" if year < 0 else f"{year} CE"
            return year, year, disp
        if precision == 8:
            if year >= 0:
                start = (year // 10) * 10
                end = start + 9
                return start, end, f"{start}s CE"
            base = (abs(year) // 10) * 10
            start = -(base + 9)
            end = -base
            return start, end, f"{base}s BCE"
        if precision == 7:
            if year > 0:
                c = (year - 1) // 100 + 1
                start = (c - 1) * 100 + 1
                end = c * 100
                return start, end, f"{cls._ordinal(c)} century CE"
            if year < 0:
                c = (abs(year) - 1) // 100 + 1
                start = -c * 100
                end = -((c - 1) * 100 + 1)
                return start, end, f"{cls._ordinal(c)} century BCE"
            return 0, 99, "1st century CE"
        if year > 0:
            m = (year - 1) // 1000 + 1
            start = (m - 1) * 1000 + 1
            end = m * 1000
            return start, end, f"{cls._ordinal(m)} millennium CE"
        if year < 0:
            m = (abs(year) - 1) // 1000 + 1
            start = -m * 1000
            end = -((m - 1) * 1000 + 1)
            return start, end, f"{cls._ordinal(m)} millennium BCE"
        return 0, 999, "1st millennium CE"

    @staticmethod
    def _format_year_span(start: int, end: int) -> str:
        if start == end:
            return f"{abs(start)} BCE" if start < 0 else f"{start} CE"
        if start < 0 and end < 0:
            return f"{abs(start)}–{abs(end)} BCE"
        if start < 0 <= end:
            return f"{abs(start)} BCE–{end} CE"
        return f"{start}–{end} CE"

    @classmethod
    def _parse_dates(cls, claims: Dict[str, Any]) -> Tuple[Optional[int], Optional[int], str]:
        for claim in cls._active_claims(claims, "P571"):
            qualifiers = claim.get("qualifiers") or {}
            is_circa = any(
                cls._extract_qid(q) == "Q5727902"
                for q in (qualifiers.get("P1480") or [])
            )

            earliest_tuple: Tuple[Optional[int], Optional[int], Optional[str]] = (None, None, None)
            for q in qualifiers.get("P1319") or []:
                if isinstance(q, dict) and q.get("snaktype") == "value" and (q.get("datavalue") or {}).get("type") == "time":
                    earliest_tuple = cls._parse_wikibase_time((q.get("datavalue") or {}).get("value"))
                    if earliest_tuple[0] is not None:
                        break

            latest_tuple: Tuple[Optional[int], Optional[int], Optional[str]] = (None, None, None)
            for q in qualifiers.get("P1326") or []:
                if isinstance(q, dict) and q.get("snaktype") == "value" and (q.get("datavalue") or {}).get("type") == "time":
                    latest_tuple = cls._parse_wikibase_time((q.get("datavalue") or {}).get("value"))
                    if latest_tuple[0] is not None:
                        break

            mainsnak = claim.get("mainsnak") or {}
            main_tuple: Tuple[Optional[int], Optional[int], Optional[str]] = (None, None, None)
            if mainsnak.get("snaktype") == "value" and (mainsnak.get("datavalue") or {}).get("type") == "time":
                main_tuple = cls._parse_wikibase_time((mainsnak.get("datavalue") or {}).get("value"))

            e_start, e_end, e_disp = earliest_tuple
            l_start, l_end, l_disp = latest_tuple
            m_start, m_end, m_disp = main_tuple

            if e_start is not None and l_end is not None:
                start, end = e_start, l_end
                if start > end:
                    start, end = end, start
                if m_disp and m_start is not None and m_end is not None and start <= m_start and m_end <= end:
                    disp = m_disp
                else:
                    disp = cls._format_year_span(start, end)
                if is_circa and not disp.startswith("c."):
                    disp = f"c. {disp}"
                return start, end, disp

            if m_start is not None and m_end is not None:
                disp = m_disp or cls._format_year_span(m_start, m_end)
                if is_circa and not disp.startswith("c."):
                    disp = f"c. {disp}"
                return m_start, m_end, disp

            if e_start is not None and e_end is not None:
                disp = e_disp or cls._format_year_span(e_start, e_end)
                if is_circa and not disp.startswith("c."):
                    disp = f"c. {disp}"
                return e_start, e_end, disp

            if l_start is not None and l_end is not None:
                disp = l_disp or cls._format_year_span(l_start, l_end)
                if is_circa and not disp.startswith("c."):
                    disp = f"c. {disp}"
                return l_start, l_end, disp

        p580_tuple: Tuple[Optional[int], Optional[int], Optional[str]] = (None, None, None)
        for claim in cls._active_claims(claims, "P580"):
            ms = claim.get("mainsnak") or {}
            if ms.get("snaktype") == "value" and (ms.get("datavalue") or {}).get("type") == "time":
                p580_tuple = cls._parse_wikibase_time((ms.get("datavalue") or {}).get("value"))
                if p580_tuple[0] is not None:
                    break

        p582_tuple: Tuple[Optional[int], Optional[int], Optional[str]] = (None, None, None)
        for claim in cls._active_claims(claims, "P582"):
            ms = claim.get("mainsnak") or {}
            if ms.get("snaktype") == "value" and (ms.get("datavalue") or {}).get("type") == "time":
                p582_tuple = cls._parse_wikibase_time((ms.get("datavalue") or {}).get("value"))
                if p582_tuple[0] is not None:
                    break

        s_start, s_end, s_disp = p580_tuple
        e_start, e_end, e_disp = p582_tuple
        if s_start is not None and e_end is not None:
            start, end = s_start, e_end
            if start > end:
                start, end = end, start
            return start, end, cls._format_year_span(start, end)
        if s_start is not None and s_end is not None:
            return s_start, s_end, s_disp or cls._format_year_span(s_start, s_end)
        if e_start is not None and e_end is not None:
            return e_start, e_end, e_disp or cls._format_year_span(e_start, e_end)

        return None, None, "Unknown"

    @classmethod
    def _extract_quantity_cm(cls, claims: Dict[str, Any], prop: str) -> Optional[float]:
        for claim in cls._active_claims(claims, prop):
            ms = claim.get("mainsnak") or {}
            if ms.get("snaktype") != "value":
                continue
            dv = ms.get("datavalue") or {}
            if dv.get("type") != "quantity":
                continue
            val = dv.get("value") or {}
            unit_uri = str(val.get("unit") or "")
            unit_qid = unit_uri.rstrip("/").rsplit("/", 1)[-1]
            factor = cls.LENGTH_TO_CM.get(unit_qid)
            if factor is None:
                continue
            num = _coerce_float(val.get("amount"), digits=6)
            if num is None or num < 0:
                continue
            return round(num * factor, 2)
        return None

    @classmethod
    def _extract_weight(cls, claims: Dict[str, Any]) -> Optional[str]:
        for claim in cls._active_claims(claims, "P2067"):
            ms = claim.get("mainsnak") or {}
            if ms.get("snaktype") != "value":
                continue
            dv = ms.get("datavalue") or {}
            if dv.get("type") != "quantity":
                continue
            val = dv.get("value") or {}
            unit_uri = str(val.get("unit") or "")
            unit_qid = unit_uri.rstrip("/").rsplit("/", 1)[-1]
            unit_label = cls.MASS_UNITS.get(unit_qid)
            if not unit_label:
                continue
            num = _coerce_float(val.get("amount"), digits=2)
            if num is None or num < 0:
                continue
            return f"{num:g} {unit_label}"[:100]
        return None

    @staticmethod
    def _normalize_commons_key(filename: str) -> str:
        cleaned = str(filename or "").strip()
        if cleaned.lower().startswith("file:"):
            cleaned = cleaned[5:]
        return cleaned.replace("_", " ").strip().lower()

    @classmethod
    def _resolve_commons_images(cls, filenames: List[str]) -> Dict[str, Dict[str, Any]]:
        unique_names: List[str] = []
        seen_keys: Set[str] = set()
        for raw in filenames:
            if not raw or not isinstance(raw, str):
                continue
            key = cls._normalize_commons_key(raw)
            if key and key not in seen_keys:
                seen_keys.add(key)
                clean_title = raw.strip()
                if not clean_title.lower().startswith("file:"):
                    clean_title = f"File:{clean_title}"
                unique_names.append(clean_title)

        resolved: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(unique_names), 50):
            batch = unique_names[i:i + 50]
            data = _request_json(
                "GET",
                cls.commons_api_url,
                params={
                    "action": "query",
                    "titles": "|".join(batch),
                    "prop": "imageinfo",
                    "iiprop": "url|extmetadata",
                    "iiurlwidth": 1000,
                    "format": "json",
                },
                timeout=10,
            ) or {}
            query_block = data.get("query") or {}
            norm_map: Dict[str, List[str]] = {}
            for norm in query_block.get("normalized") or []:
                if isinstance(norm, dict) and norm.get("to") and norm.get("from"):
                    to_key = cls._normalize_commons_key(norm["to"])
                    from_key = cls._normalize_commons_key(norm["from"])
                    norm_map.setdefault(to_key, []).append(from_key)

            pages = query_block.get("pages") or {}
            page_iter = pages.values() if isinstance(pages, dict) else pages
            for page in page_iter:
                if not isinstance(page, dict) or page.get("missing") is not None:
                    continue
                title = page.get("title") or ""
                title_key = cls._normalize_commons_key(title)
                ii_list = page.get("imageinfo") or []
                if not title_key or not ii_list or not isinstance(ii_list[0], dict):
                    continue
                ii = ii_list[0]
                chosen = ii.get("thumburl") or ii.get("url")
                if not chosen or not is_safe_image_url(chosen):
                    continue
                parsed_path = urlparse(chosen).path.lower()
                if not parsed_path.endswith(cls.RASTER_EXTENSIONS):
                    orig = ii.get("url")
                    if orig and is_safe_image_url(orig) and urlparse(orig).path.lower().endswith(cls.RASTER_EXTENSIONS):
                        chosen = orig
                    else:
                        continue
                info_payload = {
                    "url": chosen,
                    "extmetadata": ii.get("extmetadata") if isinstance(ii.get("extmetadata"), dict) else {},
                }
                resolved[title_key] = info_payload
                for alias_key in norm_map.get(title_key, ()):
                    resolved[alias_key] = info_payload
        return resolved

    @classmethod
    def _resolve_entity_labels(cls, qids: Set[str]) -> Dict[str, str]:
        sorted_qids = sorted(q for q in qids if isinstance(q, str) and re.match(r"^Q\d+$", q))
        labels: Dict[str, str] = {}
        for i in range(0, len(sorted_qids), 50):
            batch = sorted_qids[i:i + 50]
            data = _request_json(
                "GET",
                cls.wikidata_api_url,
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "languages": "en",
                    "props": "labels",
                    "format": "json",
                },
                timeout=10,
            ) or {}
            for qid, ent in (data.get("entities") or {}).items():
                if not isinstance(ent, dict):
                    continue
                lbl = ((ent.get("labels") or {}).get("en") or {}).get("value")
                cleaned = _clean_text(lbl)
                if cleaned:
                    labels[qid] = cleaned
        return labels

    @classmethod
    def _fetch_entities(cls, qids: List[str]) -> Dict[str, Dict[str, Any]]:
        entities: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(qids), 50):
            batch = qids[i:i + 50]
            data = _request_json(
                "GET",
                cls.wikidata_api_url,
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "languages": "en",
                    "props": "labels|descriptions|claims",
                    "format": "json",
                },
                timeout=10,
            ) or {}
            for qid, ent in (data.get("entities") or {}).items():
                if isinstance(ent, dict) and "missing" not in ent:
                    entities[qid] = ent
        return entities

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
        collection_clause = self._build_collection_clause()
        candidates: List[Dict[str, Any]] = []
        pool: List[Dict[str, Any]] = []
        fetched_count = 0
        duplicates_skipped = 0
        rejected_skipped = 0
        filtered_non_worker = 0
        worker_focused = search_mode == "worker_depictions"
        location_terms = _parse_location_terms(location)
        safe_loc_suffix = ""
        if len(location_terms) == 1:
            cleaned_loc = self._sanitize_search_term(location_terms[0])
            if cleaned_loc:
                safe_loc_suffix = f" {cleaned_loc}"

        queued_qids: List[Tuple[str, str]] = []
        seen_qids: Set[str] = set()
        detail_cap = min(limit * 5, 50) if worker_focused else min(limit * 4, 40)
        page_limit = min(limit * 3, 50)

        def _collect_wd_buckets(kw_list: List[str], *, require_depicts: bool, idx_offset: int, total_q: int, remaining_cap: int) -> List[List[Tuple[str, str]]]:
            nonlocal fetched_count, duplicates_skipped, rejected_skipped
            buckets: List[List[Tuple[str, str]]] = []
            collected = 0
            depicts_clause = " haswbstatement:P180" if require_depicts else ""
            for offset_idx, kw in enumerate(kw_list, start=1):
                if cancel_event and cancel_event.is_set():
                    break
                if collected >= remaining_cap:
                    break
                safe_kw = self._sanitize_search_term(kw)
                if not safe_kw:
                    continue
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
                for page in range(MAX_PAGES_PER_KEYWORD):
                    stop_bucket = False
                    if cancel_event and cancel_event.is_set():
                        break
                    if collected >= remaining_cap:
                        break
                    data = _request_json(
                        "GET",
                        self.wikidata_api_url,
                        params={
                            "action": "query",
                            "list": "search",
                            "srsearch": f"haswbstatement:{collection_clause} haswbstatement:P18{depicts_clause} {safe_kw}{safe_loc_suffix}",
                            "srnamespace": "0",
                            "srlimit": page_limit,
                            "sroffset": page * page_limit,
                            "format": "json",
                        },
                        timeout=10,
                    ) or {}
                    hits = (data.get("query") or {}).get("search") or []
                    unseen_on_page = 0
                    for hit in hits:
                        qid = hit.get("title")
                        if not isinstance(qid, str) or not re.match(r"^Q\d+$", qid) or qid in seen_qids:
                            continue
                        unseen_on_page += 1
                        seen_qids.add(qid)
                        reason = index.match_reason(
                            museum_id=self.museum_id,
                            source_record_id=qid,
                        )
                        if reason is not None:
                            fetched_count += 1
                            duplicates_skipped += 1
                            if reason == "rejected":
                                rejected_skipped += 1
                            continue
                        bucket.append((qid, kw))
                        collected += 1
                        if collected >= remaining_cap:
                            stop_bucket = True
                            break
                    if stop_bucket or len(hits) < page_limit or unseen_on_page == 0:
                        break
                if bucket:
                    buckets.append(bucket)
            return buckets

        if worker_focused:
            search_keywords = prepare_worker_keywords(keywords, worker_focused=True)[:12]
            depicts_buckets = _collect_wd_buckets(
                search_keywords,
                require_depicts=True,
                idx_offset=0,
                total_q=max(1, len(search_keywords) * 2),
                remaining_cap=detail_cap,
            )
            queued_qids = interleave_keyword_buckets(depicts_buckets, detail_cap)
            if len(queued_qids) < detail_cap:
                gen_buckets = _collect_wd_buckets(
                    search_keywords,
                    require_depicts=False,
                    idx_offset=len(search_keywords),
                    total_q=max(1, len(search_keywords) * 2),
                    remaining_cap=detail_cap - len(queued_qids),
                )
                queued_qids.extend(interleave_keyword_buckets(gen_buckets, detail_cap - len(queued_qids)))
        else:
            kw_buckets = _collect_wd_buckets(
                list(keywords),
                require_depicts=False,
                idx_offset=0,
                total_q=max(1, len(keywords)),
                remaining_cap=detail_cap,
            )
            for b in kw_buckets:
                queued_qids.extend(b)
                if len(queued_qids) >= detail_cap:
                    queued_qids = queued_qids[:detail_cap]
                    break

        if not queued_qids or (cancel_event and cancel_event.is_set()):
            return candidates, fetched_count, duplicates_skipped, rejected_skipped, filtered_non_worker

        entities = self._fetch_entities([qid for qid, _ in queued_qids])
        ref_qids: Set[str] = set()
        image_filenames: List[str] = []
        label_props = ("P31", "P186", "P189", "P1071", "P2596", "P2348", "P361", "P1343", "P180", "P921")
        for ent in entities.values():
            claims = ent.get("claims") or {}
            for prop in label_props:
                for claim in self._active_claims(claims, prop):
                    ref_qid = self._extract_qid(claim.get("mainsnak"))
                    if ref_qid:
                        ref_qids.add(ref_qid)
            for claim in self._active_claims(claims, "P18")[:3]:
                fname = self._extract_string(claim.get("mainsnak"))
                if fname:
                    image_filenames.append(fname)

        label_map = self._resolve_entity_labels(ref_qids) if ref_qids else {}
        commons_images = self._resolve_commons_images(image_filenames) if image_filenames else {}

        detail_total = len(queued_qids)
        pool_cap = min(limit * 2, detail_cap) if worker_focused else limit
        for detail_idx, (qid, matched_kw) in enumerate(queued_qids, start=1):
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
            ent = entities.get(qid)
            if not ent:
                continue
            fetched_count += 1
            claims = ent.get("claims") or {}

            instance_qids = [
                self._extract_qid(c.get("mainsnak"))
                for c in self._active_claims(claims, "P31")
            ]
            if any(q in self.EXCLUDED_INSTANCE_QIDS for q in instance_qids if q):
                continue

            item_start, item_end, date_disp = self._parse_dates(claims)
            if not _dates_overlap(item_start, item_end, date_start, date_end):
                continue

            inv = self._extract_inventory_number(claims, qid)
            ext_url = self._extract_external_url(claims, qid)
            en_label = _clean_text(((ent.get("labels") or {}).get("en") or {}).get("value"))
            first_type_label = next(
                (label_map[q] for q in instance_qids if q and q in label_map),
                None,
            )
            title = en_label or first_type_label or "Untitled Artifact"

            reason = index.match_reason(
                museum_id=self.museum_id,
                inventory_number=inv,
                source_record_id=qid,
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

            parsed = self._parse_record(
                ent=ent,
                qid=qid,
                inv=inv,
                title=title,
                date_disp=date_disp,
                item_start=item_start,
                item_end=item_end,
                matched_kw=matched_kw,
                ext_url=ext_url,
                label_map=label_map,
                commons_images=commons_images,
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
                source_record_id=qid,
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

    @classmethod
    def _extract_inventory_number(cls, claims: Dict[str, Any], qid: str) -> str:
        fallback_inv: Optional[str] = None
        for claim in cls._active_claims(claims, "P217"):
            val = cls._extract_string(claim.get("mainsnak"))
            if not val:
                continue
            if fallback_inv is None:
                fallback_inv = val
            qual_collections = (claim.get("qualifiers") or {}).get("P195") or []
            if any(cls._extract_qid(q) in cls.collection_qids for q in qual_collections):
                return val[:100]
        return (fallback_inv or f"{cls.source_prefix}-{qid}")[:100]

    @classmethod
    def _extract_external_url(cls, claims: Dict[str, Any], qid: str) -> str:
        if cls.preferred_url_domains:
            for prop in ("P973", "P2699"):
                for claim in cls._active_claims(claims, prop):
                    candidate = _sanitize_https_url(cls._extract_string(claim.get("mainsnak")))
                    if not candidate:
                        continue
                    host = (urlparse(candidate).hostname or "").lower()
                    if any(domain in host for domain in cls.preferred_url_domains):
                        return candidate
        return f"https://www.wikidata.org/wiki/{qid}"

    def _parse_record(
        self,
        *,
        ent: Dict[str, Any],
        qid: str,
        inv: str,
        title: str,
        date_disp: str,
        item_start: Optional[int],
        item_end: Optional[int],
        matched_kw: str,
        ext_url: str,
        label_map: Dict[str, str],
        commons_images: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        claims = ent.get("claims") or {}

        def _claim_labels(prop: str) -> List[str]:
            seen: Set[str] = set()
            result: List[str] = []
            for c in self._active_claims(claims, prop):
                ref_qid = self._extract_qid(c.get("mainsnak"))
                lbl = label_map.get(ref_qid) if ref_qid else None
                if lbl and lbl.lower() not in seen:
                    seen.add(lbl.lower())
                    result.append(lbl)
            return result

        material_labels = _claim_labels("P186")
        material = _clean_text(", ".join(material_labels), max_len=255)

        findspot_labels = _claim_labels("P189")
        findspot = _clean_text(", ".join(findspot_labels), max_len=255)

        prod_labels = _claim_labels("P1071")
        culture_labels = _claim_labels("P2596")
        production_location = _clean_text(", ".join(prod_labels or culture_labels), max_len=255)

        period_labels = _claim_labels("P2348")
        basis_parts: List[str] = []
        seen_basis: Set[str] = set()
        for p in period_labels + culture_labels:
            if p.lower() not in seen_basis:
                seen_basis.add(p.lower())
                basis_parts.append(p)
        date_basis = "; ".join(basis_parts) or None

        height = self._extract_quantity_cm(claims, "P2048")
        width = self._extract_quantity_cm(claims, "P2049") or self._extract_quantity_cm(claims, "P2386")
        depth = self._extract_quantity_cm(claims, "P2610") or self._extract_quantity_cm(claims, "P2043")
        dim_parts = []
        if height is not None:
            dim_parts.append(f"H. {height:g} cm")
        if width is not None:
            dim_parts.append(f"W. {width:g} cm")
        if depth is not None:
            dim_parts.append(f"D. {depth:g} cm")
        dimensions_display = _clean_text(", ".join(dim_parts), max_len=255)
        weight = self._extract_weight(claims)

        lat: Optional[float] = None
        lon: Optional[float] = None
        for claim in self._active_claims(claims, "P625"):
            ms = claim.get("mainsnak") or {}
            if ms.get("snaktype") != "value":
                continue
            dv = ms.get("datavalue") or {}
            if dv.get("type") != "globecoordinate":
                continue
            val = dv.get("value") or {}
            c_lat = _coerce_float(val.get("latitude"), digits=6)
            c_lon = _coerce_float(val.get("longitude"), digits=6)
            if c_lat is not None and c_lon is not None:
                lat, lon = c_lat, c_lon
                break

        inscr_list = [
            s
            for c in self._active_claims(claims, "P1684")
            for s in [self._extract_string(c.get("mainsnak"))]
            if s
        ]
        inscription_present = True if inscr_list else None

        type_labels = _claim_labels("P31")
        part_of_labels = _claim_labels("P361")
        object_group = _clean_text(", ".join(part_of_labels or type_labels), max_len=255)

        pub_labels = _claim_labels("P1343")
        publications = "; ".join(pub_labels) or None

        citation = (
            f'{self.museum_name}. "{title}." {date_disp}. '
            f"{material or 'Unknown medium'}. {ext_url}"
        ).strip()

        images: List[Dict[str, Any]] = []
        commons_desc: Optional[str] = None
        for claim in self._active_claims(claims, "P18")[:3]:
            fname = self._extract_string(claim.get("mainsnak"))
            if not fname:
                continue
            img_info = commons_images.get(self._normalize_commons_key(fname))
            if not img_info or not img_info.get("url"):
                continue
            if commons_desc is None:
                extmeta = img_info.get("extmetadata") or {}
                raw_desc = (extmeta.get("ImageDescription") or {}).get("value")
                commons_desc = strip_html(raw_desc)
            seq = len(images) + 1
            clean_fname = fname.removeprefix("File:")
            images.append({
                "file_url": img_info["url"],
                "image_type": "Colour photo",
                "view_type": "Front" if seq == 1 else f"View {seq}",
                "image_sequence": seq,
                "source_identifier": f"{self.source_prefix} {qid} / File:{clean_fname}"[:255],
                "source_citation": citation,
            })

        wd_desc = _clean_text(((ent.get("descriptions") or {}).get("en") or {}).get("value"))
        desc_parts: List[str] = []
        if wd_desc:
            desc_parts.append(wd_desc)
        if commons_desc and (not wd_desc or commons_desc.lower() not in wd_desc.lower()):
            if wd_desc and wd_desc.lower() in commons_desc.lower():
                desc_parts = [commons_desc]
            else:
                desc_parts.append(commons_desc)
        description = ". ".join(desc_parts) if desc_parts else None

        depicts_labels = _claim_labels("P180")
        main_subject_labels = _claim_labels("P921")
        tags: List[Optional[str]] = (
            list(depicts_labels)
            + list(main_subject_labels)
            + list(type_labels)
            + material_labels
            + culture_labels
            + period_labels
            + [matched_kw]
        )

        candidate = _finalize_candidate({
            "museum_id": self.museum_id,
            "museum_name": self.museum_name,
            "source_record_id": qid,
            "matched_keyword": matched_kw,
            "object_type": title[:255],
            "material": material,
            "findspot": findspot,
            "production_location": production_location,
            "present_location": self.present_location,
            "latitude": lat,
            "longitude": lon,
            "inventory_number": inv,
            "description": description,
            "date_display": date_disp,
            "date_start": item_start if item_start is not None else item_end or 0,
            "date_end": item_end if item_end is not None else item_start or 0,
            "date_basis": date_basis,
            "width": width,
            "height": height,
            "depth": depth,
            "unit": "cm",
            "dimensions_display": dimensions_display,
            "weight": weight,
            "completeness": infer_completeness(title, description),
            "inscription_present": inscription_present,
            "inscription_1": inscr_list[0] if len(inscr_list) > 0 else None,
            "inscription_2": inscr_list[1] if len(inscr_list) > 1 else None,
            "object_group": object_group,
            "publications": publications,
            "external_url": ext_url,
            "tags": tags,
            "images": images,
        })
        return _apply_worker_score(
            candidate,
            subject_tags=depicts_labels + main_subject_labels,
            object_name=", ".join(type_labels) if type_labels else None,
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Recover image URLs from Wikimedia Commons / Wikidata Q-ID provenance."""
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        pres_loc = (getattr(obj, "present_location", None) or "").lower()
        prefix_pat = re.escape(self.source_prefix)
        file_re = re.compile(rf"\b{prefix_pat}\s+(Q\d+)\s*/\s*(File:.+)", re.IGNORECASE)
        qid_re = re.compile(rf"\b{prefix_pat}\s+(Q\d+)\b", re.IGNORECASE)

        filenames: List[str] = []
        wd_qid: Optional[str] = None
        for src_id in source_ids:
            m_file = file_re.search(src_id)
            if m_file:
                wd_qid = wd_qid or m_file.group(1).upper()
                filenames.append(m_file.group(2).strip())
            elif not wd_qid:
                m_qid = qid_re.search(src_id)
                if m_qid:
                    wd_qid = m_qid.group(1).upper()

        if filenames:
            try:
                resolved = self._resolve_commons_images(filenames[:3])
                raw_urls = [
                    (resolved.get(self._normalize_commons_key(fn)) or {}).get("url")
                    for fn in filenames[:3]
                ]
                filtered = filter_unique_safe_urls(raw_urls)
                if filtered:
                    return filtered
            except Exception as exc:
                app_logger.warning(
                    "Failed %s Commons image recovery for object %s: %s",
                    self.source_prefix,
                    getattr(obj, "id", None),
                    exc,
                )

        if not wd_qid:
            wd_match = re.search(r"wikidata\.org/wiki/(Q\d+)", ext_url, re.IGNORECASE)
            if wd_match:
                matches_museum = (
                    self.museum_id == "bm"
                    or self.present_location.lower() in pres_loc
                    or self.museum_name.lower() in pres_loc
                    or any(d in ext_url.lower() for d in self.preferred_url_domains)
                )
                if matches_museum:
                    wd_qid = wd_match.group(1).upper()

        if wd_qid:
            try:
                entities = self._fetch_entities([wd_qid])
                ent = entities.get(wd_qid)
                if isinstance(ent, dict):
                    p18_names = [
                        name
                        for c in self._active_claims(ent.get("claims") or {}, "P18")[:3]
                        for name in [self._extract_string(c.get("mainsnak"))]
                        if name
                    ]
                    if p18_names:
                        resolved = self._resolve_commons_images(p18_names)
                        raw_urls = [
                            (resolved.get(self._normalize_commons_key(fn)) or {}).get("url")
                            for fn in p18_names
                        ]
                        filtered = filter_unique_safe_urls(raw_urls)
                        if filtered:
                            return filtered
            except Exception as exc:
                app_logger.warning(
                    "Failed %s Wikidata image recovery for object %s: %s",
                    self.source_prefix,
                    getattr(obj, "id", None),
                    exc,
                )

        return []
