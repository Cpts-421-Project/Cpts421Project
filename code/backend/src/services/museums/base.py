"""
Shared constants, helpers, deduplication index, and base adapter contract
for predefined open-access museum discovery adapters.
"""
from __future__ import annotations

import re
import threading
from abc import ABC, abstractmethod
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from ...models import Image, Object, RejectedArtifact
from ...schemas import MuseumKey
from ...url_validator import ALLOWED_API_DOMAINS, is_safe_image_url, validate_url
from ..worker_depiction_scorer import score_worker_depiction
from .provenance import extract_museum_provenance, normalize_key, normalize_url

MAX_PAGES_PER_KEYWORD = 3
USER_AGENT = "AcademicArtifactDB/1.0 (https://github.com/Cpts-421-Project/Cpts421Project; Academic Research Project)"
ProgressCallback = Callable[[Dict[str, Any]], None]

DEFAULT_KEYWORDS: List[str] = sorted(
    [
        "craftsman",
        "glass",
        "potter",
        "workshop",
        "weaver",
        "blacksmith",
        "scribe",
        "sculptor",
        "ancient worker",
        "baker",
        "brewer",
        "farmer",
        "butcher",
        "carpenter",
        "apprentice",
        "glass maker",
        "vitrearii",
        "jeweler",
        "carpenters",
        "craft",
        "ergateri",
        "slave",
        "furnace",
        "kiln",
        "oven",
        "cutter",
        "tailor",
        "carver",
        "smith",
        "mold",
        "glassblower",
        "builder",
        "construction",
        "scene",
        "work",
        "saw",
        "tool",
        "bow",
        "drill",
        "midwife",
        "physician",
        "serf",
        "pesant",
        "hephaestus",
        "sow",
        "driver",
        "carvan",
        "smelt",
        "work scene",
        "Daedalus",
        "Icarus",
        "Vulcan",
        "cobbler",
        "maker",
        "painter",
        "shop",
        "merchant",
        "producer",
        "product",
        "press",
        "grain",
        "Pygmalion",
        # Expanded English worker & trade keywords
        "dyer",
        "fullery",
        "glassworker",
        "goldsmith",
        "innkeeper",
        "quarryman",
        "silversmith",
        "smithy",
        "spinner",
        "stonecutter",
        "tannery",
        "vintner",
        "wet nurse",
        # European / Multilingual catalog keywords
        "artigiano",
        "atelier",
        "bottega",
        "fabbro",
        "faber",
        "forgeron",
        "fullo",
        "handwerker",
        "medicus",
        "mercator",
        "negotiator",
        "officina",
        "pistor",
        "potier",
        "schmied",
        "schuster",
        "sutor",
        "tisserand",
        "töpfer",
        "werkstatt",
    ],
    key=lambda kw: (kw.lower(), kw),
)
DEFAULT_DATE_START = 0
DEFAULT_DATE_END = 899
DEFAULT_LIMIT_PER_MUSEUM = 10

# Ordered from specific sites to broad regions for deterministic coordinate inference
COORDINATE_RULES: List[Tuple[Tuple[str, ...], Tuple[float, float]]] = [
    (("thebes", "karnak", "luxor", "sennedjem", "deir el-medina", "nebamun"), (25.7333, 32.6000)),
    (("beni hasan",), (27.9296, 30.8753)),
    (("alexandria",), (31.2001, 29.9187)),
    (("cairo", "fustat", "giza"), (30.0444, 31.2357)),
    (("vulci",), (42.4184, 11.6317)),
    (("pompeii", "herculaneum", "naples", "campania"), (40.7462, 14.4989)),
    (("frascati", "tusculum"), (41.8075, 12.6808)),
    (("ravenna",), (44.4184, 12.2035)),
    (("aquileia",), (45.7697, 13.3700)),
    (("rome", "roman empire", "roman"), (41.9028, 12.4964)),
    (("italy", "etruria", "etruscan"), (42.5000, 12.5000)),
    (("athens", "attica"), (37.9838, 23.7275)),
    (("corinth",), (37.9060, 22.8805)),
    (("boeotia",), (38.3667, 23.1833)),
    (("greece", "greek", "byzantine"), (38.0000, 23.7000)),
    (("constantinople", "istanbul", "byzantium"), (41.0082, 28.9784)),
    (("ephesus",), (37.9390, 27.3410)),
    (("anatolia", "turkey", "asia minor"), (39.0000, 35.0000)),
    (("cyprus", "marion-arsinoe", "cypriot"), (35.0361, 32.4264)),
    (("antioch", "palmyra", "syria", "dura-europos", "damascus"), (34.8021, 38.9968)),
    (("jerusalem", "levant", "palestine", "israel", "jordan", "lebanon"), (31.7683, 35.2137)),
    (("nineveh",), (36.3594, 43.1528)),
    (("babylon", "uruk", "mesopotamia", "iraq"), (31.3260, 45.6360)),
    (("iran", "persia", "sasanian", "sassanian"), (32.4279, 53.6880)),
    (("carthage", "tunisia"), (36.8528, 10.3233)),
    (("north africa",), (34.0000, 9.0000)),
    (("egypt", "coptic"), (26.8206, 30.8025)),
    (("vindolanda",), (54.9912, -2.3607)),
    (("london", "britain", "england", "united kingdom", "anglo-saxon"), (51.5072, -0.1276)),
    (("france", "gaul", "frankish", "merovingian", "carolingian", "paris", "lyon"), (46.2276, 2.2137)),
    (("spain", "hispania", "visigothic"), (40.4637, -3.7492)),
    (("germany", "germania", "cologne", "trier", "rhineland"), (50.9375, 6.9603)),
    (("china", "tang", "han", "sui"), (34.3416, 108.9398)),
    (("india", "gupta", "kushan"), (25.3176, 82.9739)),
    (("japan", "nara", "asuka"), (34.6851, 135.8048)),
    (("peru", "moche", "nazca"), (-8.1116, -79.0288)),
    (("mexico", "maya", "teotihuacan"), (19.6925, -98.8438)),
]

# Synonym expansions for deterministic post-parse location filtering
LOCATION_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "rome": ("rome", "roman"),
    "italy": (
        "italy",
        "italian",
        "rome",
        "roman",
        "pompeii",
        "herculaneum",
        "etruria",
        "etruscan",
        "campania",
        "ravenna",
        "aquileia",
        "vulci",
        "naples",
        "frascati",
        "tusculum",
    ),
    "greece": ("greece", "greek", "athens", "attica", "corinth", "boeotia", "hellenistic"),
    "egypt": (
        "egypt",
        "egyptian",
        "coptic",
        "alexandria",
        "thebes",
        "karnak",
        "luxor",
        "cairo",
        "giza",
        "fustat",
        "beni hasan",
        "deir el-medina",
    ),
    "syria": ("syria", "syrian", "antioch", "palmyra", "dura-europos", "damascus"),
    "levant": ("levant", "jerusalem", "palestine", "israel", "jordan", "lebanon", "syria", "phoenicia"),
    "anatolia": ("anatolia", "turkey", "asia minor", "ephesus", "constantinople", "byzantium", "byzantine"),
    "turkey": ("turkey", "anatolia", "asia minor", "ephesus", "constantinople", "istanbul"),
    "byzantine": ("byzantine", "byzantium", "constantinople", "eastern roman"),
    "mesopotamia": ("mesopotamia", "iraq", "babylon", "babylonian", "assyria", "assyrian", "nineveh", "uruk"),
    "persia": ("persia", "persian", "iran", "iranian", "sasanian", "sassanian"),
    "iran": ("iran", "iranian", "persia", "persian", "sasanian", "sassanian"),
    "north africa": ("north africa", "carthage", "tunisia", "libya", "algeria", "morocco"),
    "britain": ("britain", "british", "england", "united kingdom", "anglo-saxon", "vindolanda", "london", "romano-british"),
    "gaul": ("gaul", "france", "french", "frankish", "merovingian", "carolingian"),
    "france": ("france", "french", "gaul", "frankish", "merovingian", "carolingian", "paris", "lyon"),
    "spain": ("spain", "spanish", "hispania", "visigothic", "iberia"),
    "germany": ("germany", "german", "germania", "cologne", "trier", "rhineland"),
}

FILLED_FIELD_KEYS = (
    "object_type",
    "material",
    "findspot",
    "production_location",
    "present_location",
    "inventory_number",
    "description",
    "date_display",
    "date_basis",
    "width",
    "height",
    "depth",
    "dimensions_display",
    "weight",
    "completeness",
    "inscription_present",
    "inscription_1",
    "inscription_2",
    "object_group",
    "publications",
    "external_url",
    "images",
    "tags",
)


def _emit_progress(progress_callback: Optional[ProgressCallback], event: Dict[str, Any]) -> None:
    """Safely deliver a progress update when a streaming callback is registered."""
    if progress_callback is not None:
        progress_callback(event)


def strip_html(raw: Optional[str]) -> Optional[str]:
    """Strip HTML tags and collapse redundant whitespace."""
    if not raw or not isinstance(raw, str):
        return None
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


def _clean_text(value: Any, max_len: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    if not text:
        return None
    if max_len is not None and len(text) > max_len:
        return text[:max_len].rstrip()
    return text


def infer_coordinates(
    findspot: Optional[str],
    production_location: Optional[str] = None,
) -> Tuple[Optional[float], Optional[float]]:
    """Infer representative map coordinates from findspot or production location text."""
    for candidate_text in (findspot, production_location):
        if not candidate_text or not isinstance(candidate_text, str):
            continue
        lowered = candidate_text.lower()
        for tokens, coords in COORDINATE_RULES:
            if any(tok in lowered for tok in tokens):
                return coords
    return None, None


def _parse_location_terms(location: Optional[str]) -> List[str]:
    """Split a comma/semicolon-separated location filter into deduplicated non-empty terms."""
    if not location or not isinstance(location, str):
        return []
    seen: Set[str] = set()
    terms: List[str] = []
    for part in re.split(r"[,;]", location):
        cleaned = re.sub(r"\s+", " ", part).strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if low not in seen:
            seen.add(low)
            terms.append(cleaned)
    return terms


def _matches_location(candidate: Dict[str, Any], location: Optional[str]) -> bool:
    """Return True if no location filter is active or candidate findspot/production_location matches any term/synonym."""
    terms = _parse_location_terms(location)
    if not terms:
        return True
    parts = [
        str(val).strip()
        for val in (candidate.get("findspot"), candidate.get("production_location"))
        if isinstance(val, str) and val.strip()
    ]
    if not parts:
        return False
    haystack = " ".join(parts).lower()
    for term in terms:
        low = term.lower()
        if low in haystack:
            return True
        for syn in LOCATION_SYNONYMS.get(low, ()):
            if syn in haystack:
                return True
    return False


def infer_completeness(*texts: Optional[str]) -> Optional[str]:
    """Detect whether scholarly titles or descriptions indicate a fragment."""
    combined = " ".join(t.lower() for t in texts if isinstance(t, str) and t.strip())
    if "fragment" in combined:
        return "Fragmentary"
    return None


def count_filled_fields(candidate: Dict[str, Any]) -> int:
    """Count how many 2_excel fields are populated on a discovered artifact."""
    filled = 0
    for key in FILLED_FIELD_KEYS:
        val = candidate.get(key)
        if val is None or val == "" or val == []:
            continue
        filled += 1
    return filled


def _sanitize_https_url(url: Optional[str]) -> Optional[str]:
    cleaned = _clean_text(url, max_len=500)
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    return cleaned


def _dedupe_tags(raw_tags: List[Optional[str]], max_tags: int = 12) -> List[str]:
    seen: Set[str] = set()
    cleaned: List[str] = []
    for raw in raw_tags:
        tag = _clean_text(raw, max_len=100)
        if not tag:
            continue
        low = tag.lower()
        if low not in seen:
            seen.add(low)
            cleaned.append(tag)
    return sorted(cleaned[:max_tags], key=lambda t: (t.lower(), t))


def _finalize_candidate(candidate: Dict[str, Any]) -> Dict[str, Any]:
    """Attach inferred coordinates, assembled caption, and filled field count."""
    from ..object_service import build_assembled_caption

    if candidate.get("latitude") is None or candidate.get("longitude") is None:
        lat, lon = infer_coordinates(candidate.get("findspot"), candidate.get("production_location"))
        candidate["latitude"] = lat
        candidate["longitude"] = lon

    candidate["external_url"] = _sanitize_https_url(candidate.get("external_url"))
    candidate["tags"] = _dedupe_tags(candidate.get("tags") or [])
    candidate["assembled_caption"] = build_assembled_caption(SimpleNamespace(**candidate))
    candidate["filled_fields_count"] = count_filled_fields(candidate)
    return candidate


def _apply_worker_score(
    candidate: Dict[str, Any],
    *,
    subject_tags: Optional[Sequence[Optional[str]]] = None,
    visual_alt_text: Optional[str] = None,
    object_name: Optional[str] = None,
    extra_description: Optional[str] = None,
) -> Dict[str, Any]:
    """Attach ancient worker depiction score, confidence tier, and matched signal reasons."""
    inscr_parts = [p for p in (candidate.get("inscription_1"), candidate.get("inscription_2")) if p]
    desc_parts = [p for p in (candidate.get("description"), extra_description) if p]
    images = candidate.get("images") or []
    has_image = any(
        isinstance(img, dict) and bool((img.get("file_url") or "").strip())
        for img in images
    )
    scored = score_worker_depiction(
        title=candidate.get("object_type"),
        description=" ".join(desc_parts) if desc_parts else None,
        subject_tags=subject_tags,
        visual_alt_text=visual_alt_text,
        object_name=object_name,
        inscriptions=" ; ".join(inscr_parts) if inscr_parts else None,
        material=candidate.get("material"),
        has_image=has_image,
        filled_fields_count=candidate.get("filled_fields_count"),
    )
    candidate["worker_relevance_score"] = scored.score
    candidate["worker_confidence"] = scored.confidence
    candidate["worker_signals"] = scored.signals
    return candidate


def _finalize_ranked_pool(
    pool: List[Dict[str, Any]],
    *,
    limit: int,
    index: "ExistingArtifactIndex",
    progress_callback: Optional[ProgressCallback],
    museum_id: MuseumKey,
    museum_name: str,
    fetched_count: int,
    duplicates_skipped: int,
    rejected_skipped: int,
    filtered_non_worker: int,
) -> List[Dict[str, Any]]:
    """Sort passing candidates by worker depiction relevance, register kept rows, and emit events."""
    pool.sort(key=lambda c: (-c.get("worker_relevance_score", 0), -c.get("filled_fields_count", 0)))
    candidates: List[Dict[str, Any]] = []
    for parsed in pool[:limit]:
        index.register(
            museum_id=museum_id,
            inventory_number=parsed.get("inventory_number"),
            source_record_id=str(parsed.get("source_record_id") or ""),
            external_url=parsed.get("external_url"),
            object_type=parsed.get("object_type"),
            present_location=parsed.get("present_location"),
            date_display=parsed.get("date_display"),
        )
        candidates.append(parsed)
        _emit_progress(progress_callback, {
            "type": "candidate_found",
            "museum_id": museum_id,
            "museum_name": museum_name,
            "object_type": parsed["object_type"],
            "matched_keyword": parsed.get("matched_keyword"),
            "fetched_count": fetched_count,
            "new_count": len(candidates),
            "duplicates_skipped": duplicates_skipped,
            "rejected_skipped": rejected_skipped,
            "filtered_non_worker": filtered_non_worker,
            "message": f'Found "{parsed["object_type"]}" at {museum_name}',
        })
    return candidates


def filter_unique_safe_urls(urls: List[Optional[str]], limit: int = 3) -> List[str]:
    """Deduplicate candidate image URLs and enforce SSRF allowlist safety."""
    seen: Set[str] = set()
    result: List[str] = []
    for url in urls:
        if not url or not isinstance(url, str):
            continue
        cleaned = url.strip()
        if cleaned and cleaned not in seen and is_safe_image_url(cleaned):
            seen.add(cleaned)
            result.append(cleaned)
            if len(result) >= limit:
                break
    return result


class ExistingArtifactIndex:
    """In-memory index of existing & rejected artifacts to guarantee zero duplicates or re-discoveries."""

    def __init__(self, db: Session):
        self.museum_record_keys: Set[Tuple[str, str]] = set()
        self.inventory_numbers: Set[str] = set()
        self.external_urls: Set[str] = set()
        self.fallback_signatures: Set[Tuple[str, str, str]] = set()

        self.rejected_museum_record_keys: Set[Tuple[str, str]] = set()
        self.rejected_inventory_numbers: Set[str] = set()
        self.rejected_external_urls: Set[str] = set()
        self.rejected_fallback_signatures: Set[Tuple[str, str, str]] = set()

        src_ids_by_obj: Dict[int, List[str]] = {}
        img_rows = (
            db.query(Image.object_id, Image.source_identifier)
            .filter(Image.source_identifier.isnot(None))
            .all()
        )
        for obj_id, src_id in img_rows:
            if obj_id is not None and src_id and str(src_id).strip():
                src_ids_by_obj.setdefault(obj_id, []).append(str(src_id).strip())

        obj_rows = db.query(
            Object.id,
            Object.inventory_number,
            Object.external_url,
            Object.object_type,
            Object.present_location,
            Object.date_display,
            Object.review_status,
        ).all()

        for obj_id, inv, ext_url, obj_type, pres_loc, date_disp, review_status in obj_rows:
            mid, sid = extract_museum_provenance(
                external_url=ext_url,
                source_identifiers=src_ids_by_obj.get(obj_id, ()),
                present_location=pres_loc,
                inventory_number=inv,
            )
            self.register(
                museum_id=mid,
                source_record_id=sid,
                inventory_number=inv,
                external_url=ext_url,
                object_type=obj_type,
                present_location=pres_loc,
                date_display=date_disp,
                is_rejected=(review_status == "rejected"),
            )

        rej_rows = db.query(
            RejectedArtifact.museum_id,
            RejectedArtifact.source_record_id,
            RejectedArtifact.inventory_number,
            RejectedArtifact.external_url,
            RejectedArtifact.object_type,
            RejectedArtifact.present_location,
            RejectedArtifact.date_display,
        ).all()

        for mid, sid, inv, ext_url, obj_type, pres_loc, date_disp in rej_rows:
            if not mid or not sid:
                inferred_mid, inferred_sid = extract_museum_provenance(
                    external_url=ext_url,
                    present_location=pres_loc,
                    inventory_number=inv,
                )
                mid = mid or inferred_mid
                sid = sid or inferred_sid
            self.register(
                museum_id=mid,
                source_record_id=sid,
                inventory_number=inv,
                external_url=ext_url,
                object_type=obj_type,
                present_location=pres_loc,
                date_display=date_disp,
                is_rejected=True,
            )

    def match_reason(
        self,
        *,
        museum_id: Optional[str] = None,
        inventory_number: Optional[str] = None,
        source_record_id: Optional[str] = None,
        external_url: Optional[str] = None,
        object_type: Optional[str] = None,
        present_location: Optional[str] = None,
        date_display: Optional[str] = None,
    ) -> Optional[str]:
        """Return 'rejected', 'existing', or None for a candidate artifact."""
        norm_mid = normalize_key(museum_id)
        norm_src = normalize_key(source_record_id)
        norm_inv = normalize_key(inventory_number)
        norm_ext = normalize_url(external_url)
        sig = (
            object_type.strip().lower(),
            (present_location or "").strip().lower(),
            (date_display or "").strip().lower(),
        ) if (not norm_inv and object_type) else None

        if norm_mid and norm_src and (norm_mid, norm_src) in self.rejected_museum_record_keys:
            return "rejected"
        if norm_inv and norm_inv in self.rejected_inventory_numbers:
            return "rejected"
        if norm_src and norm_src in self.rejected_inventory_numbers:
            return "rejected"
        if norm_ext and norm_ext in self.rejected_external_urls:
            return "rejected"
        if sig and sig in self.rejected_fallback_signatures:
            return "rejected"

        if norm_mid and norm_src and (norm_mid, norm_src) in self.museum_record_keys:
            return "existing"
        if norm_inv and norm_inv in self.inventory_numbers:
            return "existing"
        if norm_src and norm_src in self.inventory_numbers:
            return "existing"
        if norm_ext and norm_ext in self.external_urls:
            return "existing"
        if sig and sig in self.fallback_signatures:
            return "existing"
        return None

    def contains(
        self,
        *,
        museum_id: Optional[str] = None,
        inventory_number: Optional[str] = None,
        source_record_id: Optional[str] = None,
        external_url: Optional[str] = None,
        object_type: Optional[str] = None,
        present_location: Optional[str] = None,
        date_display: Optional[str] = None,
    ) -> bool:
        return (
            self.match_reason(
                museum_id=museum_id,
                inventory_number=inventory_number,
                source_record_id=source_record_id,
                external_url=external_url,
                object_type=object_type,
                present_location=present_location,
                date_display=date_display,
            )
            is not None
        )

    def register(
        self,
        *,
        museum_id: Optional[str] = None,
        inventory_number: Optional[str] = None,
        source_record_id: Optional[str] = None,
        external_url: Optional[str] = None,
        object_type: Optional[str] = None,
        present_location: Optional[str] = None,
        date_display: Optional[str] = None,
        is_rejected: bool = False,
    ) -> None:
        norm_mid = normalize_key(museum_id)
        norm_src = normalize_key(source_record_id)
        norm_inv = normalize_key(inventory_number)
        norm_ext = normalize_url(external_url)

        if norm_inv:
            self.inventory_numbers.add(norm_inv)
            if is_rejected:
                self.rejected_inventory_numbers.add(norm_inv)

        if norm_src:
            if norm_mid:
                key = (norm_mid, norm_src)
                self.museum_record_keys.add(key)
                if is_rejected:
                    self.rejected_museum_record_keys.add(key)
            else:
                self.inventory_numbers.add(norm_src)
                if is_rejected:
                    self.rejected_inventory_numbers.add(norm_src)

        if norm_ext:
            self.external_urls.add(norm_ext)
            if is_rejected:
                self.rejected_external_urls.add(norm_ext)

        if object_type:
            sig = (
                object_type.strip().lower(),
                (present_location or "").strip().lower(),
                (date_display or "").strip().lower(),
            )
            self.fallback_signatures.add(sig)
            if is_rejected:
                self.rejected_fallback_signatures.add(sig)


def _request_json(
    method: str,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    timeout: int = 10,
    allow_404: bool = False,
) -> Optional[Dict[str, Any]]:
    """Perform an SSRF-validated outbound API request returning parsed JSON."""
    validate_url(url, ALLOWED_API_DOMAINS)
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    if method == "POST":
        resp = requests.post(url, json=json_body, headers=headers, timeout=timeout)
    else:
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)

    if allow_404 and resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


def _dates_overlap(
    item_start: Optional[int],
    item_end: Optional[int],
    filter_start: int,
    filter_end: int,
) -> bool:
    if item_start is None and item_end is None:
        return False
    start = item_start if item_start is not None else item_end
    end = item_end if item_end is not None else item_start
    if start > end:
        start, end = end, start
    return end >= filter_start and start <= filter_end


def _coerce_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        match = re.search(r"-?\d+", str(value))
        return int(match.group(0)) if match else None


def _coerce_float(value: Any, digits: int = 2) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), digits)
    except (ValueError, TypeError):
        return None


class BaseMuseumAdapter(ABC):
    """Contract implemented by every predefined open-access museum adapter."""

    museum_id: MuseumKey
    museum_name: str
    present_location: str
    description: str = ""

    def to_museum_spec(self, default_keywords: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """Serialize museum metadata for `/admin/discovery/museums`."""
        return {
            "id": self.museum_id,
            "name": self.museum_name,
            "present_location": self.present_location,
            "description": self.description,
            "default_keywords": list(default_keywords) if default_keywords is not None else list(DEFAULT_KEYWORDS),
            "default_date_start": DEFAULT_DATE_START,
            "default_date_end": DEFAULT_DATE_END,
            "default_limit": DEFAULT_LIMIT_PER_MUSEUM,
        }

    @abstractmethod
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
        """Search the museum API and return `(candidates, fetched, dupes, rejected, filtered)`."""

    def recover_images(self, obj: Any, source_ids: List[str]) -> List[str]:
        """Return SSRF-validated recovery image URLs for an existing object, if applicable."""
        return []
