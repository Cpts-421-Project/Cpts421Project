"""British Museum adapter powered by Wikidata Linked Open Data & Wikimedia Commons."""
from __future__ import annotations

from ...schemas import MuseumKey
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
