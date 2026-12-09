"""
Registry-driven museum provenance extraction helpers.
Maps stored artifact URLs, image source identifiers, inventory numbers,
and location strings back to canonical `(museum_id, source_record_id)` tuples.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Tuple

_MET_URL_RE = re.compile(r"metmuseum\.org/art/collection/search/(\d+)", re.IGNORECASE)
_MET_SRC_RE = re.compile(r"Met Object ID\s+(\d+)", re.IGNORECASE)
_VAM_URL_RE = re.compile(r"collections\.vam\.ac\.uk/item/([A-Za-z0-9_-]+)", re.IGNORECASE)
_VAM_SRC_RE = re.compile(r"V&A\s+([A-Za-z0-9_-]+)", re.IGNORECASE)
_AIC_URL_RE = re.compile(r"artic\.edu/artworks/(\d+)", re.IGNORECASE)
_CMA_URL_RE = re.compile(r"clevelandart\.org/art/([^/?#]+)", re.IGNORECASE)
_CMA_INV_RE = re.compile(r"^CMA-(\d+)$", re.IGNORECASE)
_BM_URL_RE = re.compile(r"britishmuseum\.org/collection/object/([^/?#]+)", re.IGNORECASE)
_BM_SRC_RE = re.compile(r"\bBM\s+(Q\d+)\b", re.IGNORECASE)
_BM_WIKIDATA_URL_RE = re.compile(r"wikidata\.org/wiki/(Q\d+)", re.IGNORECASE)
_MANN_SRC_RE = re.compile(r"\bMANN\s+(Q\d+)\b", re.IGNORECASE)
_MANN_INV_RE = re.compile(r"^MANN-(Q\d+)$", re.IGNORECASE)
_MANN_URL_RE = re.compile(r"mann-napoli\.it/(?:en/)?opera/([^/?#]+)", re.IGNORECASE)
_VAT_SRC_RE = re.compile(r"\bVAT\s+(Q\d+)\b", re.IGNORECASE)
_VAT_INV_RE = re.compile(r"^VAT-(Q\d+)$", re.IGNORECASE)
_VAT_URL_RE = re.compile(r"(?:museivaticani|vatican)\.va/.+?/([^/?#]+)$", re.IGNORECASE)
_LOUVRE_SRC_RE = re.compile(r"\bLOUVRE\s+(Q\d+)\b", re.IGNORECASE)
_LOUVRE_INV_RE = re.compile(r"^LOUVRE-(Q\d+)$", re.IGNORECASE)
_LOUVRE_URL_RE = re.compile(r"collections\.louvre\.fr/(?:en/)?ark:/\d+/([^/?#]+)", re.IGNORECASE)
_ASHM_SRC_RE = re.compile(r"\bASHM\s+(Q\d+)\b", re.IGNORECASE)
_ASHM_INV_RE = re.compile(r"^ASHM-(Q\d+)$", re.IGNORECASE)
_ASHM_URL_RE = re.compile(r"(?:collections\.)?ashmolean\.org/(?:object|collection)/([^/?#]+)", re.IGNORECASE)
_CAP_SRC_RE = re.compile(r"\bCAP\s+(Q\d+)\b", re.IGNORECASE)
_CAP_INV_RE = re.compile(r"^CAP-(Q\d+)$", re.IGNORECASE)
_CAP_URL_RE = re.compile(r"museicapitolini\.org/.+?/([^/?#]+)$", re.IGNORECASE)
_EDH_URL_RE = re.compile(r"edh\.ub\.uni-heidelberg\.de/edh/inschrift/(HD\d+)", re.IGNORECASE)
_EDH_SRC_RE = re.compile(r"\bEDH\s+(HD\d+)\b", re.IGNORECASE)
_EDH_INV_RE = re.compile(r"^(HD\d+)$", re.IGNORECASE)
_ARACHNE_URL_RE = re.compile(r"arachne\.dainst\.org/(?:entity|data/entity)/(\d+)", re.IGNORECASE)
_ARACHNE_SRC_RE = re.compile(r"\bArachne\s+(\d+)\b", re.IGNORECASE)
_ARACHNE_INV_RE = re.compile(r"^ARACHNE-(\d+)$", re.IGNORECASE)

CustomUrlExtractor = Callable[
    [str, Iterable[Optional[str]], str],
    Optional[Tuple[str, Optional[str]]],
]


@dataclass(frozen=True)
class MuseumProvenanceRule:
    """Declarative provenance matching rule for a registered museum."""

    museum_id: str
    url_patterns: Tuple[re.Pattern, ...] = ()
    source_id_patterns: Tuple[re.Pattern, ...] = ()
    inventory_patterns: Tuple[re.Pattern, ...] = ()
    location_substrings: Tuple[str, ...] = ()
    uppercase_source_id: bool = False
    custom_url_extractor: Optional[CustomUrlExtractor] = None


def _extract_cma_url(
    url: str,
    source_identifiers: Iterable[Optional[str]],
    inventory_number: str,
) -> Optional[Tuple[str, Optional[str]]]:
    match = _CMA_URL_RE.search(url)
    if not match:
        return None
    cma_token = match.group(1)
    cma_match = _CMA_INV_RE.match(cma_token)
    if cma_match:
        return "cma", cma_match.group(1)
    inv_match = _CMA_INV_RE.match(inventory_number)
    return "cma", (inv_match.group(1) if inv_match else None)


def _extract_bm_url(
    url: str,
    source_identifiers: Iterable[Optional[str]],
    inventory_number: str,
) -> Optional[Tuple[str, Optional[str]]]:
    match = _BM_URL_RE.search(url)
    if match:
        for raw_src in source_identifiers or ():
            if isinstance(raw_src, str):
                src_match = _BM_SRC_RE.search(raw_src.strip())
                if src_match:
                    return "bm", src_match.group(1).upper()
        return "bm", match.group(1)
    return None


_BUILTIN_PROVENANCE_RULES: Tuple[MuseumProvenanceRule, ...] = (
    MuseumProvenanceRule(
        museum_id="met",
        url_patterns=(_MET_URL_RE,),
        source_id_patterns=(_MET_SRC_RE,),
        location_substrings=("metropolitan museum",),
    ),
    MuseumProvenanceRule(
        museum_id="vam",
        url_patterns=(_VAM_URL_RE,),
        source_id_patterns=(_VAM_SRC_RE,),
        location_substrings=("victoria and albert",),
    ),
    MuseumProvenanceRule(
        museum_id="aic",
        url_patterns=(_AIC_URL_RE,),
        location_substrings=("art institute of chicago",),
    ),
    MuseumProvenanceRule(
        museum_id="cma",
        custom_url_extractor=_extract_cma_url,
        inventory_patterns=(_CMA_INV_RE,),
        location_substrings=("cleveland museum",),
    ),
    MuseumProvenanceRule(
        museum_id="edh",
        url_patterns=(_EDH_URL_RE,),
        source_id_patterns=(_EDH_SRC_RE,),
        inventory_patterns=(_EDH_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("epigraphic database heidelberg",),
    ),
    MuseumProvenanceRule(
        museum_id="arachne",
        url_patterns=(_ARACHNE_URL_RE,),
        source_id_patterns=(_ARACHNE_SRC_RE,),
        inventory_patterns=(_ARACHNE_INV_RE,),
        location_substrings=("idai.objects arachne", "arachne"),
    ),
    MuseumProvenanceRule(
        museum_id="mann",
        url_patterns=(_MANN_URL_RE,),
        source_id_patterns=(_MANN_SRC_RE,),
        inventory_patterns=(_MANN_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("archeologico nazionale di napoli",),
    ),
    MuseumProvenanceRule(
        museum_id="vatican",
        url_patterns=(_VAT_URL_RE,),
        source_id_patterns=(_VAT_SRC_RE,),
        inventory_patterns=(_VAT_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("vatican museums", "musei vaticani"),
    ),
    MuseumProvenanceRule(
        museum_id="louvre",
        url_patterns=(_LOUVRE_URL_RE,),
        source_id_patterns=(_LOUVRE_SRC_RE,),
        inventory_patterns=(_LOUVRE_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("louvre",),
    ),
    MuseumProvenanceRule(
        museum_id="ashmolean",
        url_patterns=(_ASHM_URL_RE,),
        source_id_patterns=(_ASHM_SRC_RE,),
        inventory_patterns=(_ASHM_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("ashmolean",),
    ),
    MuseumProvenanceRule(
        museum_id="capitoline",
        url_patterns=(_CAP_URL_RE,),
        source_id_patterns=(_CAP_SRC_RE,),
        inventory_patterns=(_CAP_INV_RE,),
        uppercase_source_id=True,
        location_substrings=("capitoline", "musei capitolini"),
    ),
    MuseumProvenanceRule(
        museum_id="bm",
        custom_url_extractor=_extract_bm_url,
        source_id_patterns=(_BM_SRC_RE,),
        uppercase_source_id=True,
        location_substrings=("british museum",),
    ),
)

_PROVENANCE_RULES: List[MuseumProvenanceRule] = list(_BUILTIN_PROVENANCE_RULES)
_RULE_INDEX: Dict[str, int] = {
    rule.museum_id: idx for idx, rule in enumerate(_PROVENANCE_RULES)
}


def register_provenance_rule(rule: MuseumProvenanceRule) -> None:
    """Register or replace a museum provenance matching rule idempotently (keeping 'bm' last)."""
    existing_idx = _RULE_INDEX.get(rule.museum_id)
    if existing_idx is not None:
        _PROVENANCE_RULES[existing_idx] = rule
        return
    if rule.museum_id != "bm" and "bm" in _RULE_INDEX:
        bm_idx = _RULE_INDEX["bm"]
        _PROVENANCE_RULES.insert(bm_idx, rule)
        _RULE_INDEX.clear()
        for idx, item in enumerate(_PROVENANCE_RULES):
            _RULE_INDEX[item.museum_id] = idx
    else:
        _RULE_INDEX[rule.museum_id] = len(_PROVENANCE_RULES)
        _PROVENANCE_RULES.append(rule)


def unregister_provenance_rule(museum_id: str) -> None:
    """Remove a registered provenance rule by museum_id if present."""
    if museum_id not in _RULE_INDEX:
        return
    _PROVENANCE_RULES[:] = [r for r in _PROVENANCE_RULES if r.museum_id != museum_id]
    _RULE_INDEX.clear()
    for idx, rule in enumerate(_PROVENANCE_RULES):
        _RULE_INDEX[rule.museum_id] = idx


def get_provenance_rules() -> Tuple[MuseumProvenanceRule, ...]:
    """Return all registered provenance rules in evaluation order."""
    return tuple(_PROVENANCE_RULES)


def normalize_key(val: Optional[str]) -> Optional[str]:
    """Normalize an identifier key for case-insensitive matching."""
    if not val or not isinstance(val, str):
        return None
    cleaned = val.strip().lower()
    return cleaned or None


def normalize_url(url: Optional[str]) -> Optional[str]:
    """Normalize an external URL by trimming whitespace and trailing slashes."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip().rstrip("/").lower()
    return cleaned or None


def _format_match(value: str, uppercase: bool) -> str:
    return value.upper() if uppercase else value


def extract_museum_provenance(
    *,
    external_url: Optional[str] = None,
    source_identifiers: Optional[Iterable[Optional[str]]] = None,
    present_location: Optional[str] = None,
    inventory_number: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Infer `(museum_id, source_record_id)` from stored object provenance fields."""
    url = (external_url or "").strip()
    inv = (inventory_number or "").strip()
    loc = (present_location or "").lower()
    src_list = list(source_identifiers or ())
    rules = get_provenance_rules()

    if url:
        for rule in rules:
            if rule.custom_url_extractor is not None:
                extracted = rule.custom_url_extractor(url, src_list, inv)
                if extracted is not None:
                    return extracted
            for pattern in rule.url_patterns:
                match = pattern.search(url)
                if match:
                    return rule.museum_id, _format_match(match.group(1), rule.uppercase_source_id)
        wd_match = _BM_WIKIDATA_URL_RE.search(url)
        if wd_match:
            qid = wd_match.group(1).upper()
            for raw_src in src_list:
                if not raw_src or not isinstance(raw_src, str):
                    continue
                src = raw_src.strip()
                if not src:
                    continue
                for rule in rules:
                    for pattern in rule.source_id_patterns:
                        if pattern.search(src):
                            return rule.museum_id, qid
            if loc:
                for rule in rules:
                    if any(sub in loc for sub in rule.location_substrings):
                        return rule.museum_id, qid
            return "bm", qid

    for raw_src in src_list:
        if not raw_src or not isinstance(raw_src, str):
            continue
        src = raw_src.strip()
        if not src:
            continue
        for rule in rules:
            for pattern in rule.source_id_patterns:
                match = pattern.search(src)
                if match:
                    return rule.museum_id, _format_match(match.group(1), rule.uppercase_source_id)

    if inv:
        for rule in rules:
            for pattern in rule.inventory_patterns:
                match = pattern.match(inv)
                if match:
                    return rule.museum_id, _format_match(match.group(1), rule.uppercase_source_id)

    if loc:
        for rule in rules:
            if any(sub in loc for sub in rule.location_substrings):
                return rule.museum_id, None

    return None, None
