"""
Declarative Wave 1 museum adapters powered by Wikidata Linked Open Data
(`P195` collection / `P276` location) and Wikimedia Commons.
"""
from __future__ import annotations

from ...schemas import MuseumKey
from .provenance import (
    _ASHM_URL_RE,
    _CAP_URL_RE,
    _LOUVRE_URL_RE,
    _MANN_URL_RE,
    _VAT_URL_RE,
)
from .wikidata_base import WikidataCollectionAdapter


class MannMuseumAdapter(WikidataCollectionAdapter):
    """Museo Archeologico Nazionale di Napoli (Naples) via Wikidata & Wikimedia Commons."""

    museum_id: MuseumKey = "mann"
    museum_name = "Museo Archeologico Nazionale di Napoli"
    present_location = "Museo Archeologico Nazionale di Napoli, Naples"
    description = "Pompeii, Herculaneum, and Roman craft depictions via Wikidata & Wikimedia Commons."
    collection_qids = ("Q637248",)
    source_prefix = "MANN"
    preferred_url_domains = ("mann-napoli.it",)
    provenance_url_patterns = (_MANN_URL_RE,)
    location_substrings = ("archeologico nazionale di napoli",)
    recovery_priority = 70


class VaticanMuseumAdapter(WikidataCollectionAdapter):
    """Vatican Museums (Vatican City) via Wikidata & Wikimedia Commons."""

    museum_id: MuseumKey = "vatican"
    museum_name = "Vatican Museums"
    present_location = "Vatican Museums, Vatican City"
    description = "Roman and Early Christian reliefs and gold-glass collections via Wikidata & Wikimedia Commons."
    collection_qids = ("Q182955",)
    source_prefix = "VAT"
    preferred_url_domains = ("museivaticani.va", "vatican.va")
    provenance_url_patterns = (_VAT_URL_RE,)
    location_substrings = ("vatican museums", "musei vaticani")
    recovery_priority = 80


class LouvreMuseumAdapter(WikidataCollectionAdapter):
    """Musée du Louvre (Paris) via Wikidata & Wikimedia Commons."""

    museum_id: MuseumKey = "louvre"
    museum_name = "Musée du Louvre"
    present_location = "Musée du Louvre, Paris"
    description = "Egyptian, Mesopotamian, Greek, Roman, Coptic, and Byzantine antiquities via Wikidata & Wikimedia Commons."
    collection_qids = ("Q19675",)
    source_prefix = "LOUVRE"
    preferred_url_domains = ("collections.louvre.fr", "louvre.fr")
    provenance_url_patterns = (_LOUVRE_URL_RE,)
    location_substrings = ("louvre",)
    recovery_priority = 90


class AshmoleanMuseumAdapter(WikidataCollectionAdapter):
    """Ashmolean Museum (Oxford) via Wikidata & Wikimedia Commons."""

    museum_id: MuseumKey = "ashmolean"
    museum_name = "Ashmolean Museum"
    present_location = "Ashmolean Museum, Oxford"
    description = "Roman Britain, Egyptian, Greek, and Near Eastern artifacts via Wikidata & Wikimedia Commons."
    collection_qids = ("Q636400",)
    source_prefix = "ASHM"
    preferred_url_domains = ("collections.ashmolean.org", "ashmolean.org")
    provenance_url_patterns = (_ASHM_URL_RE,)
    location_substrings = ("ashmolean",)
    recovery_priority = 100


class CapitolineMuseumAdapter(WikidataCollectionAdapter):
    """Capitoline Museums (Rome) via Wikidata & Wikimedia Commons."""

    museum_id: MuseumKey = "capitoline"
    museum_name = "Capitoline Museums"
    present_location = "Capitoline Museums, Rome"
    description = "Roman and Ostian funerary occupational reliefs and inscriptions via Wikidata & Wikimedia Commons."
    collection_qids = ("Q333906",)
    source_prefix = "CAP"
    preferred_url_domains = ("museicapitolini.org",)
    provenance_url_patterns = (_CAP_URL_RE,)
    location_substrings = ("capitoline", "musei capitolini")
    recovery_priority = 110
