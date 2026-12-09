"""
Museum & digital library adapter registry, shared discovery primitives, and contract validator.
"""
from __future__ import annotations

import ipaddress
from typing import Any, Dict, List, Tuple, get_args

from ...schemas import DiscoverySearchRequest, ImageResponse, MuseumKey
from ...url_validator import ALLOWED_API_DOMAINS, ALLOWED_IMAGE_DOMAINS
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
    MAX_DEFERRED_WAIT_SECONDS,
    MAX_PAGES_PER_KEYWORD,
    USER_AGENT,
    BaseMuseumAdapter,
    ExistingArtifactIndex,
    ProgressCallback,
    TransientApiLagError,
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
    build_candidate_images,
    build_scored_candidate,
    count_filled_fields,
    filter_unique_safe_urls,
    format_dimensions_cm,
    format_year_span,
    infer_completeness,
    infer_coordinates,
    iterate_with_lag_deferral,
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
from .rest_bases import (
    DiscoveryRunState,
    PaginatedSearchLibraryAdapter,
    RecordStub,
    SearchPass,
    TwoPhaseDetailLibraryAdapter,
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

ADAPTERS: Dict[MuseumKey, BaseMuseumAdapter] = {}
PREDEFINED_MUSEUMS: List[Dict[str, Any]] = []
RECOVERY_ADAPTER_ORDER: Tuple[MuseumKey, ...] = ()
_REGISTRATION_INDEX: Dict[str, int] = {}


def _refresh_derived_registries() -> None:
    global RECOVERY_ADAPTER_ORDER
    PREDEFINED_MUSEUMS[:] = [adapter.to_museum_spec() for adapter in ADAPTERS.values()]
    ordered = sorted(
        ADAPTERS.values(),
        key=lambda ad: (ad.recovery_priority, _REGISTRATION_INDEX.get(ad.museum_id, 0)),
    )
    RECOVERY_ADAPTER_ORDER = tuple(ad.museum_id for ad in ordered)


def get_recovery_adapter_order() -> Tuple[MuseumKey, ...]:
    """Return adapter IDs sorted by `recovery_priority` (lowest first, fallback last)."""
    return RECOVERY_ADAPTER_ORDER


def register_adapter(adapter: BaseMuseumAdapter) -> BaseMuseumAdapter:
    """
    Register a museum/library adapter, sync its provenance rule, and refresh
    derived catalog & recovery registries.
    """
    if adapter.museum_id not in _REGISTRATION_INDEX:
        _REGISTRATION_INDEX[adapter.museum_id] = len(_REGISTRATION_INDEX)
    ADAPTERS[adapter.museum_id] = adapter
    rule = adapter.get_provenance_rule()
    if rule is not None:
        register_provenance_rule(rule)
    _refresh_derived_registries()
    return adapter


def _is_valid_hostname(host: str) -> bool:
    if not host or "://" in host or "/" in host or any(ch.isspace() for ch in host):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return "." in host


def validate_library_registry() -> List[str]:
    """
    Verify registry completeness, SSRF domain allowlists, schema limits,
    provenance rules, and image URL preservation across all registered libraries.

    Returns a list of human-readable violation strings (empty when healthy).
    """
    from ..object_service import _normalize_image_url

    errors: List[str] = []
    schema_keys = set(get_args(MuseumKey))
    adapter_keys = set(ADAPTERS.keys())

    missing_adapters = sorted(schema_keys - adapter_keys)
    extra_adapters = sorted(adapter_keys - schema_keys)
    if missing_adapters:
        errors.append(f"MuseumKey values missing from ADAPTERS: {missing_adapters}")
    if extra_adapters:
        errors.append(f"ADAPTERS keys missing from schemas.MuseumKey: {extra_adapters}")

    museums_field = DiscoverySearchRequest.model_fields.get("museums")
    max_len = None
    if museums_field is not None:
        for meta in museums_field.metadata:
            if hasattr(meta, "max_length"):
                max_len = meta.max_length
                break
    if max_len is None or max_len < len(ADAPTERS):
        errors.append(
            f"DiscoverySearchRequest.museums max_length ({max_len}) must be >= {len(ADAPTERS)}"
        )

    provenance_by_id = {rule.museum_id: rule for rule in get_provenance_rules()}

    for key, adapter in ADAPTERS.items():
        if not (adapter.museum_name or "").strip():
            errors.append(f"Adapter '{key}' has empty museum_name")
        if not (adapter.present_location or "").strip():
            errors.append(f"Adapter '{key}' has empty present_location")
        if not (adapter.description or "").strip():
            errors.append(f"Adapter '{key}' has empty description")

        for host in adapter.api_domains:
            if not _is_valid_hostname(host):
                errors.append(f"Adapter '{key}' api_domain '{host}' is not a valid public hostname")
            elif host not in ALLOWED_API_DOMAINS:
                errors.append(
                    f"Adapter '{key}' api_domain '{host}' is missing from url_validator.ALLOWED_API_DOMAINS"
                )

        for host in adapter.image_domains:
            if not _is_valid_hostname(host):
                errors.append(f"Adapter '{key}' image_domain '{host}' is not a valid public hostname")
            elif host not in ALLOWED_IMAGE_DOMAINS:
                errors.append(
                    f"Adapter '{key}' image_domain '{host}' is missing from url_validator.ALLOWED_IMAGE_DOMAINS"
                )
            else:
                sample_url = f"https://{host}/sample_test_image.jpg"
                if ImageResponse.normalize_file_url(sample_url) != sample_url:
                    errors.append(
                        f"ImageResponse.normalize_file_url rewrote sample URL for '{key}' ({sample_url})"
                    )
                if _normalize_image_url(sample_url, inventory_number="SAMPLE-1") != sample_url:
                    errors.append(
                        f"object_service._normalize_image_url rewrote sample URL for '{key}' ({sample_url})"
                    )

        if key not in provenance_by_id:
            errors.append(
                f"Adapter '{key}' has no provenance rule registered in provenance.py"
            )

    rules = get_provenance_rules()
    if "bm" in provenance_by_id and rules and rules[-1].museum_id != "bm":
        errors.append(
            f"Provenance rule 'bm' must be last in evaluation order (found '{rules[-1].museum_id}')"
        )
    if "bm" in ADAPTERS and RECOVERY_ADAPTER_ORDER and RECOVERY_ADAPTER_ORDER[-1] != "bm":
        errors.append(
            f"Adapter 'bm' must be last in RECOVERY_ADAPTER_ORDER (found '{RECOVERY_ADAPTER_ORDER[-1]}')"
        )

    return errors


for _builtin_adapter in (
    MetMuseumAdapter(),
    ClevelandMuseumAdapter(),
    ArtInstituteChicagoAdapter(),
    VamMuseumAdapter(),
    BritishMuseumAdapter(),
    MannMuseumAdapter(),
    VaticanMuseumAdapter(),
    LouvreMuseumAdapter(),
    AshmoleanMuseumAdapter(),
    CapitolineMuseumAdapter(),
    EdhEpigraphicAdapter(),
    ArachneMuseumAdapter(),
):
    register_adapter(_builtin_adapter)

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
    "DiscoveryRunState",
    "EdhEpigraphicAdapter",
    "ExistingArtifactIndex",
    "FILLED_FIELD_KEYS",
    "LOCATION_SYNONYMS",
    "LouvreMuseumAdapter",
    "MAX_DEFERRED_WAIT_SECONDS",
    "MAX_PAGES_PER_KEYWORD",
    "MannMuseumAdapter",
    "MetMuseumAdapter",
    "MuseumProvenanceRule",
    "PREDEFINED_MUSEUMS",
    "PaginatedSearchLibraryAdapter",
    "ProgressCallback",
    "RECOVERY_ADAPTER_ORDER",
    "RecordStub",
    "SearchPass",
    "TransientApiLagError",
    "TwoPhaseDetailLibraryAdapter",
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
    "build_candidate_images",
    "build_scored_candidate",
    "count_filled_fields",
    "extract_museum_provenance",
    "filter_unique_safe_urls",
    "format_dimensions_cm",
    "format_year_span",
    "get_provenance_rules",
    "get_recovery_adapter_order",
    "infer_completeness",
    "infer_coordinates",
    "iterate_with_lag_deferral",
    "register_adapter",
    "register_provenance_rule",
    "strip_html",
    "unregister_provenance_rule",
    "validate_library_registry",
]
