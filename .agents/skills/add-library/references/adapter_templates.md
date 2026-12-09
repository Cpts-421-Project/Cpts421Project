# Adapter Templates

Choose the template matching the library's upstream access pattern. All helpers shown below are exported from `code/backend/src/services/museums/`.

---

## Template A: `WikidataCollectionAdapter` (Zero-Key Wikidata + Commons)

Place new entries in `code/backend/src/services/museums/wikidata_museums.py` (or a dedicated module for complex overrides):

```python
import re
from ...schemas import MuseumKey
from .wikidata_base import WikidataCollectionAdapter

_EXAMPLE_URL_RE = re.compile(r"example-museum\.org/item/([^/?#]+)", re.IGNORECASE)


class ExampleWikidataAdapter(WikidataCollectionAdapter):
    """Example Museum via Wikidata & Wikimedia Commons."""

    museum_id: MuseumKey = "example"
    museum_name = "Example Archaeological Museum"
    present_location = "Example Archaeological Museum, City"
    description = "Antiquities and craft depictions via Wikidata & Wikimedia Commons."
    collection_qids = ("Q123456",)
    source_prefix = "EXM"
    preferred_url_domains = ("example-museum.org",)
    provenance_url_patterns = (_EXAMPLE_URL_RE,)
    location_substrings = ("example archaeological museum",)
    recovery_priority = 120
```

---

## Template B: `PaginatedSearchLibraryAdapter` (Single-Pass REST API)

Create `code/backend/src/services/museums/<slug>.py`:

```python
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...logger import app_logger
from ...schemas import MuseumKey
from .base import (
    _clean_text,
    _coerce_int,
    _request_json,
    _sanitize_https_url,
    build_candidate_images,
    build_scored_candidate,
    filter_unique_safe_urls,
    format_year_span,
    infer_completeness,
    strip_html,
)
from .provenance import MuseumProvenanceRule
from .rest_bases import PaginatedSearchLibraryAdapter, RecordStub

_SLUG_URL_RE = re.compile(r"library\.example\.org/items/([A-Za-z0-9_-]+)", re.IGNORECASE)
_SLUG_SRC_RE = re.compile(r"\bSLUG\s+([A-Za-z0-9_-]+)\b", re.IGNORECASE)


class ExamplePaginatedAdapter(PaginatedSearchLibraryAdapter):
    museum_id: MuseumKey = "slug"
    museum_name = "Example Digital Library"
    present_location = "Example Digital Library, City"
    description = "Open-access REST API with full item metadata and IIIF images."
    source_prefix = "SLUG"
    api_domains = ("api.library.example.org",)
    image_domains = ("media.library.example.org",)
    # Optional: set api_key_env_var = "EXAMPLE_API_KEY" for Wave 3 API-key sources
    recovery_priority = 65
    provenance_rule = MuseumProvenanceRule(
        museum_id="slug",
        url_patterns=(_SLUG_URL_RE,),
        source_id_patterns=(_SLUG_SRC_RE,),
        location_substrings=("example digital library",),
    )
    search_url = "https://api.library.example.org/v1/search"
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
            "q": keyword,
            "date_from": date_start,
            "date_to": date_end,
            "limit": page_limit,
            "offset": page * page_limit,
        }
        # Optional API key from env/Config (never hardcoded)
        # api_key = os.getenv(self.api_key_env_var or "", "").strip()
        data = _request_json(
            "GET",
            self.search_url,
            params=params,
            timeout=10,
            defer_on_lag=True,
        ) or {}
        return data.get("items") or [], None

    def _extract_page_identity(self, item: Any, page_ctx: Any) -> Optional[Tuple[str, str]]:
        if not isinstance(item, dict):
            return None
        rec_id = _clean_text(item.get("id"), max_len=100)
        if not rec_id:
            return None
        return rec_id, rec_id

    def _extract_item_stub(self, item: Any, rec_id: str, page_ctx: Any) -> RecordStub:
        item_start = _coerce_int(item.get("date_start"))
        item_end = _coerce_int(item.get("date_end"))
        title = _clean_text(item.get("title")) or f"Object {rec_id}"
        date_disp = _clean_text(item.get("date_display"), max_len=255) or format_year_span(item_start, item_end)
        return RecordStub(
            source_record_id=rec_id,
            item_start=item_start,
            item_end=item_end,
            inventory_number=_clean_text(item.get("inventory_number"), max_len=100) or f"SLUG-{rec_id}",
            external_url=_sanitize_https_url(item.get("url")),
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
        citation = f'{self.museum_name}. "{stub.title}." {stub.date_display}. {stub.external_url or ""}'.strip()
        images = build_candidate_images(
            item.get("image_urls") or [],
            citation=citation,
            source_prefix=self.source_prefix,
            record_id=stub.source_record_id,
        )
        if not images:
            return None

        description = strip_html(item.get("description"))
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
            material=_clean_text(item.get("material"), max_len=255),
            findspot=_clean_text(item.get("findspot"), max_len=255),
            description=description,
            completeness=infer_completeness(stub.title, description),
            external_url=stub.external_url,
            tags=[item.get("material"), item.get("category"), matched_kw],
        )

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        ext_url = (getattr(obj, "external_url", None) or "").strip()
        m = _SLUG_URL_RE.search(ext_url)
        if not m:
            return []
        try:
            detail = _request_json(
                "GET",
                f"https://api.library.example.org/v1/items/{m.group(1)}",
                timeout=8,
                allow_404=True,
            ) or {}
            return filter_unique_safe_urls(detail.get("image_urls") or [])
        except Exception as exc:
            app_logger.warning("Failed image recovery for object %s: %s", getattr(obj, "id", None), exc)
        return []
```

---

## Template C: `TwoPhaseDetailLibraryAdapter` (Search IDs -> Detail Fetch)

Subclass `TwoPhaseDetailLibraryAdapter` when search only returns IDs/summaries and full metadata/images live on a per-item endpoint:
1. Implement `_build_search_passes(self, keywords, *, worker_focused)` returning `[SearchPass(terms=..., pass_config=..., interleave=...)]`.
2. Implement `_fetch_id_page(...)` and `_extract_search_hit(raw_hit) -> (rec_id, search_item, optional_inventory)`.
3. Implement `_fetch_detail(rec_id, search_item) -> (detail, detail_ctx)`.
4. Implement `_extract_detail_stub(...) -> RecordStub` and `_build_detail_candidate(...) -> build_scored_candidate(...)`.
5. See `code/backend/src/services/museums/arachne.py`, `met.py`, and `vam.py` for complete examples.

---

## Template D: Offline Corpus -> Bulk Excel Import

For EpiDoc TEI-XML or static corpora without a live JSON search API (`isicily`, `rib`, `irt`):
1. Parse XML/JSON offline into rows matching `BulkImportService` columns (`object_type`, `date_display`, `date_start`, `date_end`, `material`, `findspot`, `present_location`, `inventory_number`, `external_url`, `image_url`, `source_citation`, `tags`).
2. Leave unknown optional fields blank/`None` (never `"Unknown"`), use `https://` allowlisted image URLs or local bucket uploads, and import through `POST /objects/bulk-import`.
