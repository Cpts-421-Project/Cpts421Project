"""British Museum adapter powered by Wikidata Linked Open Data & Wikimedia Commons."""
from __future__ import annotations

from ...schemas import MuseumKey
from .provenance import MuseumProvenanceRule, _BM_SRC_RE, _extract_bm_url
from .wikidata_base import WikidataCollectionAdapter


class BritishMuseumAdapter(WikidataCollectionAdapter):
    """Adapter for The British Museum collection via Wikidata Action API and Wikimedia Commons."""

    museum_id: MuseumKey = "bm"
    museum_name = "The British Museum"
    present_location = "The British Museum, London"
    description = "British Museum collection via Wikidata Linked Open Data & Wikimedia Commons (CC/PD artifacts)."
    collection_qids = ("Q6373",)
    source_prefix = "BM"
    preferred_url_domains = ("britishmuseum.org",)
    recovery_priority = 900
    provenance_rule = MuseumProvenanceRule(
        museum_id="bm",
        custom_url_extractor=_extract_bm_url,
        source_id_patterns=(_BM_SRC_RE,),
        uppercase_source_id=True,
        location_substrings=("british museum",),
    )
