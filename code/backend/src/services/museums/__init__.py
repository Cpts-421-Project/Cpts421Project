"""
Museum adapter registry and shared discovery primitives.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ...schemas import MuseumKey
from .aic import ArtInstituteChicagoAdapter
from .arachne import ArachneMuseumAdapter
from .base import (
    COORDINATE_RULES,
    DEFAULT_DATE_END,
    DEFAULT_DATE_START,
    DEFAULT_KEYWORDS,
    DEFAULT_LIMIT_PER_MUSEUM,
    FILLED_FIELD_KEYS,
    LOCATION_SYNONYMS,
    MAX_PAGES_PER_KEYWORD,
    USER_AGENT,
    BaseMuseumAdapter,
    ExistingArtifactIndex,
    ProgressCallback,
    _apply_worker_score,
    _clean_text,
    _coerce_float,
    _coerce_int,
    _dates_overlap,
    _dedupe_tags,
    _emit_progress,
    _finalize_candidate,
    _finalize_ranked_pool,
    _matches_location,
    _parse_location_terms,
    _request_json,
    _sanitize_https_url,
    count_filled_fields,
    filter_unique_safe_urls,
    infer_completeness,
    infer_coordinates,
    strip_html,
)
from .bm import BritishMuseumAdapter
from .cma import ClevelandMuseumAdapter
from .edh import EdhEpigraphicAdapter
from .met import MetMuseumAdapter
from .provenance import (
    MuseumProvenanceRule,
    extract_museum_provenance,
    get_provenance_rules,
    register_provenance_rule,
    unregister_provenance_rule,
)
from .vam import VamMuseumAdapter
from .wikidata_base import WikidataCollectionAdapter
from .wikidata_museums import (
    AshmoleanMuseumAdapter,
    CapitolineMuseumAdapter,
    LouvreMuseumAdapter,
    MannMuseumAdapter,
    VaticanMuseumAdapter,
)

ADAPTERS: Dict[MuseumKey, BaseMuseumAdapter] = {
    "met": MetMuseumAdapter(),
    "cma": ClevelandMuseumAdapter(),
    "aic": ArtInstituteChicagoAdapter(),
    "vam": VamMuseumAdapter(),
    "bm": BritishMuseumAdapter(),
    "mann": MannMuseumAdapter(),
    "vatican": VaticanMuseumAdapter(),
    "louvre": LouvreMuseumAdapter(),
    "ashmolean": AshmoleanMuseumAdapter(),
    "capitoline": CapitolineMuseumAdapter(),
    "edh": EdhEpigraphicAdapter(),
    "arachne": ArachneMuseumAdapter(),
}

PREDEFINED_MUSEUMS: List[Dict[str, Any]] = [
    adapter.to_museum_spec() for adapter in ADAPTERS.values()
]

# Preserves historical image recovery precedence; places generic Wikidata fallback ('bm') last
RECOVERY_ADAPTER_ORDER: Tuple[MuseumKey, ...] = (
    "vam",
    "met",
    "aic",
    "cma",
    "edh",
    "arachne",
    "mann",
    "vatican",
    "louvre",
    "ashmolean",
    "capitoline",
    "bm",
)

__all__ = [
    "ADAPTERS",
    "ArachneMuseumAdapter",
    "ArtInstituteChicagoAdapter",
    "AshmoleanMuseumAdapter",
    "BaseMuseumAdapter",
    "BritishMuseumAdapter",
    "COORDINATE_RULES",
    "CapitolineMuseumAdapter",
    "ClevelandMuseumAdapter",
    "DEFAULT_DATE_END",
    "DEFAULT_DATE_START",
    "DEFAULT_KEYWORDS",
    "DEFAULT_LIMIT_PER_MUSEUM",
    "EdhEpigraphicAdapter",
    "ExistingArtifactIndex",
    "FILLED_FIELD_KEYS",
    "LOCATION_SYNONYMS",
    "LouvreMuseumAdapter",
    "MAX_PAGES_PER_KEYWORD",
    "MannMuseumAdapter",
    "MetMuseumAdapter",
    "MuseumProvenanceRule",
    "PREDEFINED_MUSEUMS",
    "ProgressCallback",
    "RECOVERY_ADAPTER_ORDER",
    "USER_AGENT",
    "VamMuseumAdapter",
    "VaticanMuseumAdapter",
    "WikidataCollectionAdapter",
    "_apply_worker_score",
    "_clean_text",
    "_coerce_float",
    "_coerce_int",
    "_dates_overlap",
    "_dedupe_tags",
    "_emit_progress",
    "_finalize_candidate",
    "_finalize_ranked_pool",
    "_matches_location",
    "_parse_location_terms",
    "_request_json",
    "_sanitize_https_url",
    "count_filled_fields",
    "extract_museum_provenance",
    "filter_unique_safe_urls",
    "get_provenance_rules",
    "infer_completeness",
    "infer_coordinates",
    "register_provenance_rule",
    "strip_html",
    "unregister_provenance_rule",
]
