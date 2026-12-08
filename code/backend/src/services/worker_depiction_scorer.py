"""
Pure, stateless scoring and keyword-planning utilities for discovering museum
artifacts that visually depict ancient workers (artisans, agricultural laborers,
scribes, merchants, enslaved people, medical practitioners, and workshop scenes).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Literal, Optional, Sequence, Tuple

WorkerConfidence = Literal["high", "medium", "low", "none"]

MAX_SCORED_TEXT_LEN = 20_000

WORKER_SEARCH_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "all_ancient_workers",
        "name": "All Ancient Workers",
        "description": "High-precision worker roles, workshops, tomb models, and labor scenes across trades.",
        "keywords": sorted(
            [
                "work scene",
                "potter",
                "weaver",
                "blacksmith",
                "scribe",
                "baker",
                "farmer",
                "carpenter",
                "sculptor",
                "shoemaker",
                "fisherman",
                "shepherd",
                "merchant",
                "slave",
                "physician",
                "glassblower",
                "ushabti",
                "hephaestus",
            ],
            key=lambda kw: (kw.lower(), kw),
        ),
        "recommended_date_start": -3000,
        "recommended_date_end": 899,
    },
    {
        "id": "artisans_workshops",
        "name": "Artisans & Workshops",
        "description": "Potters, smiths, weavers, sculptors, shoemakers, glassblowers, and ancient workshop scenes.",
        "keywords": sorted(
            [
                "potter",
                "blacksmith",
                "weaver",
                "sculptor",
                "carpenter",
                "shoemaker",
                "cobbler",
                "jeweler",
                "glassblower",
                "glassworker",
                "goldsmith",
                "silversmith",
                "dyer",
                "spinner",
                "stonecutter",
                "vitrearii",
                "fuller",
                "fullery",
                "tanner",
                "tannery",
                "smithy",
                "stonemason",
                "carver",
                "woodworker",
                "metalworker",
                "workshop",
                "ergasterion",
                "hephaestus",
                "vulcan",
            ],
            key=lambda kw: (kw.lower(), kw),
        ),
        "recommended_date_start": -2500,
        "recommended_date_end": 899,
    },
    {
        "id": "agriculture_food",
        "name": "Agriculture & Food Production",
        "description": "Farmers, harvesters, bakers, brewers, butchers, shepherds, and rural estate labor.",
        "keywords": sorted(
            [
                "farmer",
                "baker",
                "brewer",
                "butcher",
                "shepherd",
                "fisherman",
                "harvester",
                "plowman",
                "winemaker",
                "vintner",
                "miller",
                "herdsman",
                "peasant",
                "bakery",
                "brewery",
                "olive harvest",
                "vintage",
                "grain harvest",
            ],
            key=lambda kw: (kw.lower(), kw),
        ),
        "recommended_date_start": -3000,
        "recommended_date_end": 899,
    },
    {
        "id": "scribes_trade_maritime",
        "name": "Scribes, Medicine & Trade",
        "description": "Scribes, physicians, midwives, merchants, sailors, shipwrights, and market scenes.",
        "keywords": sorted(
            [
                "scribe",
                "merchant",
                "trader",
                "innkeeper",
                "physician",
                "midwife",
                "doctor",
                "sailor",
                "rower",
                "shipwright",
                "boatbuilder",
                "banker",
                "shopkeeper",
                "caravan",
                "barber",
                "weighing",
            ],
            key=lambda kw: (kw.lower(), kw),
        ),
        "recommended_date_start": -3000,
        "recommended_date_end": 899,
    },
    {
        "id": "enslaved_monumental",
        "name": "Enslaved Labor & Monumental Work",
        "description": "Enslaved workers, servants, porters, miners, brickmakers, builders, and funerary ushabti figures.",
        "keywords": sorted(
            [
                "slave",
                "enslaved",
                "servant",
                "attendant",
                "porter",
                "bearer",
                "miner",
                "quarryman",
                "brickmaker",
                "builder",
                "laborer",
                "serf",
                "captive",
                "ushabti",
                "shabti",
                "apprentice",
                "wet nurse",
            ],
            key=lambda kw: (kw.lower(), kw),
        ),
        "recommended_date_start": -3000,
        "recommended_date_end": 899,
    },
    {
        "id": "european_multilingual",
        "name": "European & Latin Catalogs",
        "description": "Latin, German, French, and Italian artisan, trade, and workshop terms for EDH, Arachne, Louvre, Vatican, MANN, and Capitoline.",
        "keywords": sorted(
            [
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
        ),
        "recommended_date_start": -500,
        "recommended_date_end": 899,
    },
]

TYPO_CORRECTIONS: Dict[str, str] = {
    "pesant": "peasant",
    "carvan": "caravan",
    "ergateri": "ergasterion",
}

LOW_PRECISION_GENERIC_KEYWORDS: FrozenSet[str] = frozenset({
    "glass",
    "craft",
    "tool",
    "mold",
    "mould",
    "bow",
    "saw",
    "press",
    "grain",
    "scene",
    "work",
    "product",
    "producer",
    "maker",
    "shop",
    "sow",
    "driver",
    "construction",
    "cutter",
    "painter",
    "kiln",
    "oven",
    "furnace",
    "drill",
    "smelt",
})

HIGH_PRECISION_WORKER_TERMS: FrozenSet[str] = frozenset({
    "ancient worker",
    "work scene",
    "glass maker",
    "olive harvest",
    "grain harvest",
    "tomb model",
    "craftsman",
    "craftsmen",
    "craftworker",
    "craftworkers",
    "artisan",
    "artisans",
    "potter",
    "potters",
    "weaver",
    "weavers",
    "blacksmith",
    "blacksmiths",
    "scribe",
    "scribes",
    "sculptor",
    "sculptors",
    "baker",
    "bakers",
    "brewer",
    "brewers",
    "farmer",
    "farmers",
    "butcher",
    "butchers",
    "carpenter",
    "carpenters",
    "apprentice",
    "jeweler",
    "jewelers",
    "goldsmith",
    "silversmith",
    "glassblower",
    "vitrearii",
    "ergasterion",
    "slave",
    "slaves",
    "enslaved",
    "servant",
    "servants",
    "attendant",
    "porter",
    "bearer",
    "shoemaker",
    "cobbler",
    "tailor",
    "carver",
    "smith",
    "builder",
    "midwife",
    "physician",
    "doctor",
    "serf",
    "peasant",
    "merchant",
    "trader",
    "shopkeeper",
    "banker",
    "fisherman",
    "shepherd",
    "herdsman",
    "sailor",
    "rower",
    "shipwright",
    "boatbuilder",
    "mason",
    "stonemason",
    "fuller",
    "tanner",
    "miner",
    "brickmaker",
    "harvester",
    "plowman",
    "winemaker",
    "miller",
    "barber",
    "laborer",
    "labourer",
    "captive",
    "ushabti",
    "shabti",
    "workshop",
    "caravan",
    "hephaestus",
    "vulcan",
    "daedalus",
    "pygmalion",
    "woodworker",
    "metalworker",
    "dyer",
    "fullery",
    "glassworker",
    "innkeeper",
    "quarryman",
    "smithy",
    "spinner",
    "stonecutter",
    "tannery",
    "vintner",
    "wet nurse",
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
})

_MET_TAG_RULES: List[Tuple[Tuple[str, ...], Tuple[str, ...]]] = [
    (("scribe",), ("Scribes",)),
    (("potter", "pottery", "kiln", "töpfer", "potier", "vasaio"), ("Pottery", "Working")),
    (("weaver", "weaving", "spinner", "spinning", "loom", "tisserand"), ("Weaving", "Spinning")),
    (("blacksmith", "smith", "metalworker", "smithy", "forge", "schmied", "forgeron", "fabbro", "faber"), ("Blacksmiths", "Working")),
    (("carpenter", "woodworker", "carpentry", "shipwright", "boatbuilder"), ("Carpenters", "Working")),
    (("sculptor", "stonemason", "mason", "carver", "stonecutter", "quarryman"), ("Sculptors",)),
    (("baker", "bakery", "pistor"), ("Bakers", "Working")),
    (("brewer", "brewery", "brewing"), ("Brewing", "Working")),
    (("butcher", "slaughterhouse"), ("Butchers", "Working")),
    (("farmer", "peasant", "harvester", "plowman", "harvest", "agriculture", "vintner", "winemaker"), ("Farmers", "Harvesting", "Agriculture")),
    (("shepherd", "herdsman"), ("Shepherds",)),
    (("fisherman", "fishing"), ("Fishermen", "Fishing")),
    (("sailor", "rower"), ("Sailors",)),
    (("slave", "enslaved", "captive", "miner", "brickmaker", "porter", "bearer", "builder"), ("Slaves", "Servants", "Working")),
    (("servant", "attendant", "ushabti", "shabti", "wet nurse"), ("Servants",)),
    (("physician", "doctor", "midwife", "medicus"), ("Doctors",)),
    (("merchant", "trader", "shopkeeper", "banker", "caravan", "weighing", "innkeeper", "mercator", "negotiator"), ("Merchants",)),
    (("hephaestus",), ("Hephaestus",)),
    (("vulcan",), ("Vulcan",)),
    (("daedalus",), ("Daedalus",)),
    (
        (
            "ancient worker",
            "work scene",
            "worker",
            "craftsman",
            "craftsmen",
            "craftworker",
            "workshop",
            "ergasterion",
            "apprentice",
            "laborer",
            "labourer",
            "serf",
            "shoemaker",
            "cobbler",
            "jeweler",
            "glassblower",
            "glass maker",
            "vitrearii",
            "fuller",
            "tanner",
            "tailor",
            "barber",
            "miller",
            "dyer",
            "fullery",
            "tannery",
            "glassworker",
            "goldsmith",
            "silversmith",
            "handwerker",
            "artigiano",
            "schuster",
            "sutor",
            "werkstatt",
            "atelier",
            "bottega",
            "officina",
            "fullo",
        ),
        ("Working", "Craftworkers"),
    ),
]

_WEAK_CONTROLLED_SUBJECT_TERMS: FrozenSet[str] = frozenset({
    "servant",
    "servants",
    "attendant",
    "attendants",
})

# Controlled museum subject-tag terms indicating depicted labor or workers
_CONTROLLED_SUBJECT_TERMS: FrozenSet[str] = frozenset({
    "working",
    "worker",
    "workers",
    "craftworker",
    "craftworkers",
    "craftsman",
    "craftsmen",
    "artisan",
    "artisans",
    "scribe",
    "scribes",
    "farmer",
    "farmers",
    "farming",
    "baker",
    "bakers",
    "baking",
    "brewer",
    "brewers",
    "brewing",
    "weaving",
    "weaver",
    "weavers",
    "spinning",
    "spinner",
    "blacksmith",
    "blacksmiths",
    "smith",
    "smiths",
    "carpenter",
    "carpenters",
    "carpentry",
    "sculptor",
    "sculptors",
    "potter",
    "potters",
    "pottery making",
    "shepherd",
    "shepherds",
    "fisherman",
    "fishermen",
    "fishing",
    "sailor",
    "sailors",
    "slave",
    "slaves",
    "slavery",
    "enslaved",
    "merchant",
    "merchants",
    "doctor",
    "doctors",
    "physician",
    "physicians",
    "midwife",
    "butcher",
    "butchers",
    "shoemaker",
    "shoemakers",
    "cobbler",
    "mason",
    "masons",
    "stonemason",
    "harvesting",
    "harvest",
    "agriculture",
    "plowing",
    "ploughing",
    "plowman",
    "ushabti",
    "shabti",
    "hephaestus",
    "vulcan",
    "daedalus",
    "workshop",
    "workshops",
    "laborer",
    "labourer",
    "laborers",
    "labourers",
    "miner",
    "miners",
    "mining",
    "fuller",
    "tanner",
    "porter",
    "porters",
    "miller",
    "winemaker",
    "brickmaker",
    "rowing",
    "rower",
    "rowers",
    "shipwright",
    "peasant",
    "peasants",
    "glassblower",
    "glassworker",
    "dyer",
    "innkeeper",
    "quarryman",
    "stonecutter",
    "vintner",
    "wet nurse",
    "jeweler",
    "goldsmith",
    "silversmith",
    "weighing",
})

# Regex patterns to strip maker/artist attribution boilerplate BEFORE lowercasing
_CASE_SENSITIVE_ATTR_RE = re.compile(
    r"\b(?:the\s+)?(?:[A-Z][A-Za-z0-9'\-]{1,35}\s+){1,3}Painter\b"
)
_CASE_SENSITIVE_HONORIFIC_RE = re.compile(
    r"\bDr\.\s+(?:[A-Z][A-Za-z'\-]+\s+){0,2}[A-Z][A-Za-z'\-]+"
)
_ATTRIBUTION_BOILERPLATE_RE = re.compile(
    r"(?:"
    r"\battributed to\b[^.;,\n]{0,90}"
    r"|\b(?:in the\s+)?(?:manner|circle|follower|school|workshop|studio|group|class) of\b[^.;,\n]{0,80}"
    r"|\bunknown (?:maker|artist|craftsman|potter|painter|sculptor|weaver|smith|artisan)s?\b"
    r"|\bsigned by\b[^.;,\n]{0,60}\b(?:potter|painter|maker)\b"
    r"|\b(?:made|fashioned|crafted|thrown|blown|cast|forged|woven|painted) (?:by|from|of|in)\b[^.;,\n]{0,55}"
    r"|\b(?:artist|maker|potter|painter)\s*:\s*[^.;\n]{0,80}"
    r")",
    re.IGNORECASE,
)
_PROVENANCE_AND_USAGE_RE = re.compile(
    r"(?:"
    r"\b(?:purchased|acquired|bought|obtained)\s+from\b[^.;,\n]{0,80}"
    r"|\b(?:gift|bequest|collection|formerly in the collection|ex-collection|property)\s+of\b[^.;,\n]{0,80}"
    r"|\b(?:donated|lent|excavated)\s+by\b[^.;,\n]{0,80}"
    r"|\b(?:used|worn|carried|owned|commissioned|dedicated|offered|employed|utilized|utilised)\s+by\b[^.;,\n]{0,65}"
    r"|\bmade\s+by\s+(?:forging|casting|hammering|moulding|molding|blowing|weaving|carving|turning|throwing)\b"
    r"|\blost-?wax\s+casting\b"
    r"|\b(?:hollow|solid)-?cast\b"
    r"|\b(?:standard|torch|cup|shield|armou?r|spear|flag|sword)-?bearers?\b"
    r"|\bforging\s+an?\s+(?:alliance|treaty|link|bond|empire|peace)\b"
    r")",
    re.IGNORECASE,
)
_COMPOUND_NOISE_RE = re.compile(
    r"\b(?:"
    r"works? of art"
    r"|open-?work|metal-?work|wood-?work|stone-?work|gold-?work|silver-?work|iron-?work"
    r"|lace-?work|needle-?work|net-?work|frame-?work|earth-?work|art-?work|master-?work|inlay-?work|basket-?work"
    r"|craftsmanship|workmanship"
    r"|mou?ld-?blown|free-?blown|wheel-?thrown|hand-?built|press-?mou?lded"
    r"|bow (?:fibula|brooch|harp|lyre)s?"
    r"|rain-?bows?"
    r"|saw-?tooth"
    r"|wood grain|grain of"
    r"|glass-?making technique"
    r")\b",
    re.IGNORECASE,
)
_NEGATIVE_TAG_RE = re.compile(
    r"\b(?:non-?working|unworked|not\s+working|collection|bequest|gift\s+of|"
    r"attributed\s+to|workshop\s+of|school\s+of|circle\s+of|manner\s+of|modern)\b",
    re.IGNORECASE,
)
_MODERN_REPRO_RE = re.compile(
    r"\b(?:modern\s+(?:copy|cast|replica|reproduction|forgery)|plaster\s+cast\s+after|"
    r"after\s+the\s+antique|19th[- ]century\s+copy|electrotype)\b",
    re.IGNORECASE,
)

# Ambiguous/elite-context terms scored conservatively compared to explicit craft/labor roles
_WEAK_WORKER_TERMS: Tuple[str, ...] = (
    "attendant",
    "attendants",
    "bearer",
    "bearers",
    "captive",
    "captives",
    "servant",
    "servants",
    "builder",
    "builders",
)

# Worker terms anchored strictly to occupations, actions, and mythic artisans (English + Latin/DE/FR/IT)
_WORKER_OCCUPATION_TERMS: Tuple[str, ...] = (
    "ancient worker",
    "ancient workers",
    "worker",
    "workers",
    "workmen",
    "workman",
    "workwomen",
    "workwoman",
    "craftworker",
    "craftworkers",
    "craftsman",
    "craftsmen",
    "artisan",
    "artisans",
    "potter",
    "potters",
    "weaver",
    "weavers",
    "blacksmith",
    "blacksmiths",
    "scribe",
    "scribes",
    "sculptor",
    "sculptors",
    "baker",
    "bakers",
    "brewer",
    "brewers",
    "farmer",
    "farmers",
    "butcher",
    "butchers",
    "carpenter",
    "carpenters",
    "shoemaker",
    "shoemakers",
    "cobbler",
    "cobblers",
    "jeweler",
    "jewelers",
    "jeweller",
    "goldsmith",
    "goldsmiths",
    "silversmith",
    "silversmiths",
    "bronzesmith",
    "ironsmith",
    "glassblower",
    "glassblowers",
    "glassworker",
    "glassworkers",
    "dyer",
    "dyers",
    "innkeeper",
    "innkeepers",
    "quarryman",
    "quarrymen",
    "stonecutter",
    "stonecutters",
    "vintner",
    "vintners",
    "wet nurse",
    "wet nurses",
    "glassmaker",
    "glass maker",
    "vitrearius",
    "vitrearii",
    "fuller",
    "fullers",
    "tanner",
    "tanners",
    "stonemason",
    "stonemasons",
    "mason",
    "masons",
    "woodworker",
    "metalworker",
    "tailor",
    "tailors",
    "carver",
    "carvers",
    "apprentice",
    "apprentices",
    "merchant",
    "merchants",
    "trader",
    "traders",
    "shopkeeper",
    "shopkeepers",
    "banker",
    "bankers",
    "slave",
    "slaves",
    "enslaved",
    "offering bearer",
    "offering bearers",
    "porter",
    "porters",
    "miner",
    "miners",
    "brickmaker",
    "brickmakers",
    "laborer",
    "laborers",
    "labourer",
    "labourers",
    "serf",
    "serfs",
    "peasant",
    "peasants",
    "physician",
    "physicians",
    "midwife",
    "midwives",
    "doctor",
    "doctors",
    "surgeon",
    "barber",
    "shepherd",
    "shepherds",
    "herdsman",
    "herdsmen",
    "fisherman",
    "fishermen",
    "sailor",
    "sailors",
    "mariner",
    "mariners",
    "rower",
    "rowers",
    "oarsman",
    "oarsmen",
    "shipwright",
    "boatbuilder",
    "harvester",
    "harvesters",
    "plowman",
    "ploughman",
    "winemaker",
    "miller",
    "millers",
    "ushabti",
    "shabti",
    "hephaestus",
    "vulcan",
    "daedalus",
    "pygmalion",
    "work gang",
    "work scene",
    "working scene",
    "kneading dough",
    "spinning wool",
    "weaving at a loom",
    "harvesting olives",
    "harvesting grain",
    "harvesting wheat",
    "treading grapes",
    "making bricks",
    "brick-making",
    "smelting bronze",
    "bronze foundry",
    "hammering iron",
    "forging iron",
    "forging metal",
    "blacksmith forging",
    "smith forging",
    "throwing on a wheel",
    "shaping pottery",
    "quarrying",
    "reaping",
    "threshing",
    "winnowing",
    "plowing",
    "ploughing",
    "slaughterhouse",
    "women weaving",
    "woman weaving",
    "weaving wool",
    "spinning thread",
    "men harvesting",
    "men plowing",
    "men ploughing",
    "baking bread",
    "brewing beer",
    "blowing glass",
    "mending nets",
    "making shoes",
    # German
    "handwerker",
    "schmied",
    "schmiede",
    "goldschmied",
    "silberschmied",
    "töpfer",
    "toepfer",
    "weber",
    "weberin",
    "schuster",
    "schusters",
    "schuhmacher",
    "schuhmachers",
    "zimmermann",
    "schreiner",
    "bäcker",
    "baecker",
    "fleischer",
    "metzger",
    "bildhauer",
    "steinmetz",
    "bauer",
    "bauern",
    "fischer",
    "hirte",
    "hirten",
    "schreiber",
    "arzt",
    "ärztin",
    "hebamme",
    "kaufmann",
    "händler",
    "haendler",
    "sklave",
    "sklavin",
    "sklaven",
    "glasbläser",
    "glasblaeser",
    "walker",
    "gerber",
    "bergmann",
    "barbier",
    "seemann",
    "matrose",
    "schiffbauer",
    "müller",
    "mueller",
    "winzer",
    "arbeiter",
    "arbeitsszene",
    "handwerkerszene",
    # French
    "forgeron",
    "orfèvre",
    "orfevre",
    "potier",
    "tisserand",
    "tisserande",
    "cordonnier",
    "charpentier",
    "menuisier",
    "boulanger",
    "boucher",
    "sculpteur",
    "tailleur de pierre",
    "maçon",
    "macon",
    "paysan",
    "agriculteur",
    "pêcheur",
    "pecheur",
    "berger",
    "médecin",
    "medecin",
    "sage-femme",
    "marchand",
    "commerçant",
    "esclave",
    "esclaves",
    "verrier",
    "foulon",
    "tanneur",
    "mineur",
    "marin",
    "rameur",
    "meunier",
    "vigneron",
    "ouvrier",
    "travailleur",
    "scène de travail",
    "scene de travail",
    "scène d'atelier",
    # Italian
    "artigiano",
    "artigiani",
    "fabbro",
    "orefice",
    "vasaio",
    "tessitore",
    "tessitrice",
    "calzolaio",
    "falegname",
    "carpentiere",
    "fornaio",
    "panettiere",
    "macellaio",
    "scultore",
    "scalpellino",
    "muratore",
    "contadino",
    "agricoltore",
    "pescatore",
    "pastore",
    "scriba",
    "medico",
    "ostetrica",
    "mercante",
    "commerciante",
    "schiavo",
    "schiava",
    "schiavi",
    "vetraio",
    "fullone",
    "conciatore",
    "minatore",
    "marinaio",
    "rematore",
    "mugnaio",
    "vendemmiatore",
    "operaio",
    "lavoratore",
    "scena di lavoro",
    "scena di bottega",
    # Latin
    "sutor",
    "faber",
    "pistor",
    "medicus",
    "medica",
    "obstetrix",
    "pictor",
    "fullo",
    "figulus",
    "textor",
    "textrix",
    "aurifex",
    "argentarius",
    "ferrarius",
    "lignarius",
    "lapidarius",
    "marmorarius",
    "artifex",
    "opifex",
    "mercator",
    "negotiator",
    "institor",
    "caupo",
    "tonsor",
    "piscator",
    "agricola",
    "pastor",
    "navicularius",
    "nauta",
    "mensor",
    "servus",
    "serva",
    "ancilla",
    "metallarius",
    "lanarius",
    "coriarius",
    "tinctor",
    "caligarius",
    "vestiarius",
)

_WORKPLACE_TERMS: Tuple[str, ...] = (
    "workshop",
    "workshops",
    "ergasterion",
    "bakery",
    "brewery",
    "smithy",
    "forge",
    "granary",
    "fullery",
    "tannery",
    "boatyard",
    "carpenter's shop",
    "potter's shop",
    # German
    "werkstatt",
    "bäckerei",
    "töpferei",
    "weberei",
    # French
    "atelier",
    "boulangerie",
    "tannerie",
    "foulonnerie",
    # Italian
    "bottega",
    "fucina",
    "forno",
    "panificio",
    "conceria",
    # Latin
    "officina",
    "taberna",
    "pistrinum",
    "fullonica",
    "figlina",
)

_OCCUPATION_PATTERN = "|".join(
    sorted((re.escape(term) for term in _WORKER_OCCUPATION_TERMS), key=len, reverse=True)
)
_WEAK_PATTERN = "|".join(
    sorted((re.escape(term) for term in _WEAK_WORKER_TERMS), key=len, reverse=True)
)
_WORKPLACE_PATTERN = "|".join(
    sorted((re.escape(term) for term in _WORKPLACE_TERMS), key=len, reverse=True)
)

_WORKER_TERM_RE = re.compile(rf"\b(?:{_OCCUPATION_PATTERN})\b", re.IGNORECASE)
_WEAK_TERM_RE = re.compile(rf"\b(?:{_WEAK_PATTERN})\b", re.IGNORECASE)
_WORKPLACE_TERM_RE = re.compile(rf"\b(?:{_WORKPLACE_PATTERN})\b", re.IGNORECASE)

_DEPICTION_CUES = (
    r"depicting|depicts|depiction of|showing|shows|represented|representing|"
    r"scene(?:s)?(?: of| with)?|tomb model|funerary model|model of|"
    r"relief(?:s)?(?: of| with)?|stele|stela|figurine|statuette|statue|"
    r"figure(?:s)? of|fresco|wall painting|painting|mosaic|plaque|"
    r"sarcophagus|portrait|bust|gravestone|tombstone|epitaph|group of|"
    r"darstellung|zeigt|abgebildet|grabrelief|weihrelief|marmorrelief|"
    r"représentant|representant|représentation|montrant|scène de|scene de|stèle|bas-relief|"
    r"raffigurante|raffigurazione|mostra|scena di|rilievo|bassorilievo"
)
_TITLE_DEPICT_WORKER_RE = re.compile(
    rf"\b(?:{_DEPICTION_CUES})\b[^.;]{{0,70}}\b(?:{_OCCUPATION_PATTERN}|{_WORKPLACE_PATTERN})\b"
    rf"|\b(?:{_OCCUPATION_PATTERN})\b[^.;]{{0,50}}\b(?:relief|stele|stela|figurine|statuette|statue|fresco|mosaic|model|painting|ushabti|shabti|grabrelief|weihrelief|stèle|rilievo)\b",
    re.IGNORECASE,
)
_TITLE_DEPICT_WEAK_RE = re.compile(
    rf"\b(?:{_DEPICTION_CUES})\b[^.;]{{0,70}}\b(?:{_WEAK_PATTERN})\b"
    rf"|\b(?:{_WEAK_PATTERN})\b[^.;]{{0,50}}\b(?:relief|stele|stela|figurine|statuette|statue|fresco|mosaic|model|painting|ushabti|shabti|grabrelief|weihrelief|stèle|rilievo)\b",
    re.IGNORECASE,
)
_DESC_DEPICT_CUE_PREFIX = (
    r"(?:"
    r"\b(?:depicting|depicts|depiction of|showing|shows|scene(?:s)?(?: of| with)?|"
    r"model of|tomb model|funerary model|relief of|painting of|fresco of|mosaic of|"
    r"figure of|portraying|darstellung(?:\s+eines|\s+einer|\s+von)?|zeigt|abgebildet|"
    r"représentant|representant|représentation(?:\s+de)?|montrant|scène de|scene de|"
    r"raffigurante|raffigurazione(?:\s+di)?|mostra|scena di)\b"
    r"|(?:représentation\s+d|scène\s+d|scene\s+d)['’]"
    r")"
)
_DESC_DEPICT_PHRASE_RE = re.compile(
    rf"{_DESC_DEPICT_CUE_PREFIX}"
    rf"[^.;\n]{{0,90}}\b(?P<term>{_OCCUPATION_PATTERN}|{_WORKPLACE_PATTERN})\b",
    re.IGNORECASE,
)
_DESC_WEAK_DEPICT_PHRASE_RE = re.compile(
    rf"{_DESC_DEPICT_CUE_PREFIX}"
    rf"[^.;\n]{{0,90}}\b(?P<term>{_WEAK_PATTERN})\b",
    re.IGNORECASE,
)
_FIGURATIVE_MEDIUM_RE = re.compile(
    r"\b(?:"
    r"relief|stele|stela|fresco|wall painting|mosaic|tomb model|funerary model|"
    r"figurine|statuette|statue|ushabti|shabti|amphora|kylix|krater|lekythos|pelike|"
    r"hydria|skyphos|oinochoe|vase|alabastron|sarcophagus|plaque|gem|intaglio|cameo|"
    r"seal|gold-glass|roundel|ostracon|papyrus|painting|medallion|terracotta lamp(?!\s+mou?ld)|"
    r"grabrelief|weihrelief|marmorrelief|wandmalerei|mosaik|sarkophag|grabstein|terrakottafigur|"
    r"stèle|bas-relief|fresque|peinture murale|mosaïque|mosaique|sarcophage|"
    r"rilievo|bassorilievo|affresco|pittura parietale|mosaico|sarcofago|statuetta"
    r")\b",
    re.IGNORECASE,
)
_OCCUPATIONAL_INSCRIPTION_RE = re.compile(
    r"\b(?:"
    r"sutor(?:i|is|e|em|es|ibus)?|faber|fabr[oi]|fabrum|pistor(?:i|is|e|em|es)?|"
    r"medic[ou]s?|medici|medico|medica(?:e|m)?|obstetrix|pictor(?:i|is|e|es)?|"
    r"vitreari[ou]s?|vitrearii|vitreario|fullo(?:n[ei]s?|ni)?|ergasterion|"
    r"figul[ou]s?|figuli|figulo|textor(?:i|is|e|es)?|textrix|"
    r"aurifex|aurific[ie]s?|aurifici|argentari[ou]s?|argentarii|argentario|"
    r"ferrari[ou]s?|ferrarii|lignari[ou]s?|lignarii|lapidari[ou]s?|lapidarii|lapidario|"
    r"marmorari[ou]s?|marmorarii|marmorario|artifex|opifex|"
    r"mercator(?:i|is|e|em|es|ibus)?|negotiator(?:i|is|e|em|es|ibus)?|institor(?:i|is)?|"
    r"caupo(?:n[ei]s?)?|tonsor(?:i|is|e)?|piscator(?:i|is|e|es)?|agricola(?:e|m)?|pastor(?:i|is)?|"
    r"naviculari[ou]s?|navicularii|nauta(?:e|m)?|mensor(?:i|is)?|"
    r"serv[ou]s?|servi|servo|serva(?:e|m)?|ancilla(?:e|m)?|"
    r"metallari[ou]s?|lanari[ou]s?|coriari[ou]s?|tinctor(?:i|is)?|caligari[ou]s?|vestiari[ou]s?|"
    r"officina(?:e|m)?|taberna(?:e|m)?|pistrin[ou]m|fullonica|figlina|"
    r"shoemaker|blacksmith|scribe|physician|baker|potter|weaver|carpenter|sculptor|merchant|craftsman|workshop|"
    r"schuster|schmied|bäcker|töpfer|weber|arzt|kaufmann|werkstatt|"
    r"forgeron|cordonnier|boulanger|potier|médecin|marchand|atelier|"
    r"fabbro|calzolaio|fornaio|vasaio|medico|mercante|bottega"
    r")\b",
    re.IGNORECASE,
)

_PLAIN_TOOL_RE = re.compile(
    r"\b(?:"
    r"loom[- ]?weights?|spindle[- ]?whorls?|iron saw|bronze saw|handsaw|saw blade|"
    r"bronze drill|bow drill|chisel|adze|awl|fish ?hook|net sinker|"
    r"scale weight|balance weight|stylus|stilus|wax tablet|"
    r"casting mou?ld|lamp[- ]?mou?lds?|terracotta lamp[- ]?mou?lds?|glass mou?ld|"
    r"millstone|quern|mortar and pestle|"
    r"sickle|plowshare|ploughshare|hoe|spade|trowel|plumb bob|anvil|tongs|"
    r"crucible|shuttle|bobbin|shears|cleaver|pickaxe|"
    r"brick stamps?|bread stamps?|pottery stamps?|coin dies?|matrices"
    r")\b",
    re.IGNORECASE,
)
_GENERIC_SINGLE_TOOL_WORDS: FrozenSet[str] = frozenset({
    "saw",
    "mold",
    "mould",
    "tool",
    "needle",
    "hammer",
    "axe",
    "drill",
    "stylus",
    "weight",
})


@dataclass
class WorkerDepictionResult:
    """Structured relevance score and explanation for an artifact's depiction of ancient workers."""

    score: int
    confidence: WorkerConfidence
    signals: List[str] = field(default_factory=list)
    is_plain_tool: bool = False


def _safe_str(val: Any) -> str:
    if not isinstance(val, str):
        return ""
    cleaned = re.sub(r"\s+", " ", val).strip()
    if len(cleaned) > MAX_SCORED_TEXT_LEN:
        return cleaned[:MAX_SCORED_TEXT_LEN]
    return cleaned


def _scrub_noise(text: str) -> str:
    """Strip maker/artist credits, provenance, usage boilerplate, and non-worker compounds before scoring."""
    if not text:
        return ""
    scrubbed = _CASE_SENSITIVE_ATTR_RE.sub(" ", text)
    scrubbed = _CASE_SENSITIVE_HONORIFIC_RE.sub(" ", scrubbed)
    scrubbed = _ATTRIBUTION_BOILERPLATE_RE.sub(" ", scrubbed)
    scrubbed = _PROVENANCE_AND_USAGE_RE.sub(" ", scrubbed)
    scrubbed = _COMPOUND_NOISE_RE.sub(" ", scrubbed)
    return re.sub(r"\s+", " ", scrubbed).strip()


def prepare_worker_keywords(keywords: Sequence[str], worker_focused: bool = True) -> List[str]:
    """Normalize typos, collapse singular/plural dupes, and prioritize worker-depiction keywords."""
    cleaned_raw: List[str] = []
    seen_exact: set[str] = set()
    for raw in keywords:
        if not isinstance(raw, str):
            continue
        norm = re.sub(r"\s+", " ", raw).strip()
        if not norm:
            continue
        if worker_focused:
            norm = TYPO_CORRECTIONS.get(norm.lower(), norm)
        low = norm.lower()
        if low not in seen_exact:
            seen_exact.add(low)
            cleaned_raw.append(norm)

    if not worker_focused:
        return cleaned_raw

    lower_set = {kw.lower() for kw in cleaned_raw}
    deduped: List[str] = []
    for kw in cleaned_raw:
        low = kw.lower()
        if len(low) > 3 and low.endswith("s") and low[:-1] in lower_set:
            continue
        if len(low) > 4 and low.endswith("es") and low[:-2] in lower_set:
            continue
        deduped.append(kw)

    tier_phrases: List[str] = []
    tier_worker_roles: List[str] = []
    tier_generic: List[str] = []

    for kw in deduped:
        low = kw.lower()
        if low in LOW_PRECISION_GENERIC_KEYWORDS:
            tier_generic.append(kw)
        elif " " in low or low in HIGH_PRECISION_WORKER_TERMS:
            if " " in low and any(term in low for term in ("worker", "scene", "harvest", "model", "maker")):
                tier_phrases.append(kw)
            else:
                tier_worker_roles.append(kw)
        else:
            tier_worker_roles.append(kw)

    prioritized = tier_phrases + tier_worker_roles
    if len(prioritized) >= 3:
        return prioritized
    return prioritized + tier_generic


def expand_met_subject_tags(keywords: Sequence[str], max_tags: int = 12) -> List[str]:
    """Map user keywords to Met Collection API Getty AAT depicted subject tags (`tags=true`)."""
    selected: List[str] = []
    seen: set[str] = set()

    def _add(tag: str) -> None:
        low = tag.lower()
        if low not in seen and len(selected) < max_tags:
            seen.add(low)
            selected.append(tag)

    for raw in keywords:
        if not isinstance(raw, str):
            continue
        norm = TYPO_CORRECTIONS.get(raw.strip().lower(), raw.strip().lower())
        if not norm:
            continue
        tokens = set(re.findall(r"[a-z]+", norm))
        for triggers, aat_tags in _MET_TAG_RULES:
            if any(
                trig == norm or (trig in tokens) or (" " in trig and trig in norm)
                for trig in triggers
            ):
                for tag in aat_tags:
                    _add(tag)
        if len(selected) >= max_tags:
            break

    return selected


def interleave_keyword_buckets(buckets: Sequence[Sequence[Any]], cap: int) -> List[Any]:
    """Interleave queued items across keyword buckets in round-robin order up to `cap`."""
    if cap <= 0 or not buckets:
        return []
    result: List[Any] = []
    max_len = max((len(b) for b in buckets), default=0)
    for idx in range(max_len):
        for bucket in buckets:
            if idx < len(bucket):
                result.append(bucket[idx])
                if len(result) >= cap:
                    return result
    return result


def score_worker_depiction(
    *,
    title: Optional[str] = None,
    description: Optional[str] = None,
    subject_tags: Optional[Sequence[Optional[str]]] = None,
    visual_alt_text: Optional[str] = None,
    object_name: Optional[str] = None,
    inscriptions: Optional[str] = None,
    material: Optional[str] = None,  # noqa: ARG001 - accepted for signature uniformity; intentionally excluded from positive scoring
    has_image: Optional[bool] = None,
    filled_fields_count: Optional[int] = None,
) -> WorkerDepictionResult:
    """
    Score how strongly an artifact depicts an ancient worker or labor scene (0-100).

    Controlled depiction metadata (`subject_tags`), visual alt-text, cleaned titles,
    scholarly descriptions, and image/metadata completeness contribute to the score;
    artist/maker attributions, provenance/usage boilerplate, modern reproductions,
    and plain utilitarian tools are suppressed.
    """
    raw_title = _safe_str(title)
    raw_object_name = _safe_str(object_name)
    raw_description = _safe_str(description)
    raw_alt = _safe_str(visual_alt_text)
    raw_inscr = _safe_str(inscriptions)

    clean_title = _scrub_noise(raw_title)
    clean_obj_name = _scrub_noise(raw_object_name)
    title_combined = " ".join(p for p in (clean_title, clean_obj_name) if p).strip()

    clean_visual = _scrub_noise(" ".join(p for p in (raw_alt, raw_description) if p))

    score = 0
    signals: List[str] = []

    def _add_signal(msg: str) -> None:
        if msg not in signals and len(signals) < 6:
            signals.append(msg)

    # 1. Controlled depiction subject tags (scrubbed, split into strong vs. weak terms)
    strong_subject_tags: List[str] = []
    weak_subject_tags: List[str] = []
    seen_subject_low: set[str] = set()
    for raw_tag in subject_tags or ():
        tag = _safe_str(raw_tag)
        if not tag or _NEGATIVE_TAG_RE.search(tag):
            continue
        cleaned_tag = _scrub_noise(tag)
        if not cleaned_tag:
            continue
        low_tag = cleaned_tag.lower()
        if low_tag in seen_subject_low:
            continue
        tag_tokens = set(re.findall(r"[a-z]+", low_tag))
        if (
            low_tag in _CONTROLLED_SUBJECT_TERMS
            or (tag_tokens & _CONTROLLED_SUBJECT_TERMS)
            or _WORKER_TERM_RE.search(cleaned_tag)
        ):
            seen_subject_low.add(low_tag)
            strong_subject_tags.append(cleaned_tag)
            if len(strong_subject_tags) >= 2:
                break
        elif (
            low_tag in _WEAK_CONTROLLED_SUBJECT_TERMS
            or (tag_tokens & _WEAK_CONTROLLED_SUBJECT_TERMS)
            or _WEAK_TERM_RE.search(cleaned_tag)
        ):
            seen_subject_low.add(low_tag)
            weak_subject_tags.append(cleaned_tag)

    if strong_subject_tags:
        score += 25 if len(strong_subject_tags) == 1 else 35
        for tag in strong_subject_tags:
            _add_signal(f"Subject tag: {tag}")
    elif weak_subject_tags:
        score += 15
        for tag in weak_subject_tags[:2]:
            _add_signal(f"Subject tag (weak): {tag}")

    # 2. Title & object_name depiction scoring
    has_title_depict_worker = False
    if title_combined:
        depict_match = _TITLE_DEPICT_WORKER_RE.search(title_combined)
        worker_match = _WORKER_TERM_RE.search(title_combined)
        workplace_match = _WORKPLACE_TERM_RE.search(title_combined)
        weak_match = _WEAK_TERM_RE.search(title_combined)
        weak_depict_match = _TITLE_DEPICT_WEAK_RE.search(title_combined) if weak_match else None
        if depict_match and worker_match:
            has_title_depict_worker = True
            score += 30
            _add_signal(f"Title depicts worker: {worker_match.group(0).lower()}")
        elif worker_match:
            score += 22
            _add_signal(f"Title mentions worker: {worker_match.group(0).lower()}")
        elif depict_match and workplace_match:
            has_title_depict_worker = True
            score += 25
            _add_signal(f"Title depicts workplace: {workplace_match.group(0).lower()}")
        elif workplace_match:
            score += 18
            _add_signal(f"Title mentions workplace: {workplace_match.group(0).lower()}")
        elif weak_depict_match and weak_match:
            score += 15
            _add_signal(f"Title depicts ambiguous role: {weak_match.group(0).lower()}")
        elif weak_match:
            score += 10
            _add_signal(f"Title mentions ambiguous role: {weak_match.group(0).lower()}")

    # 3. Visual alt-text & description scoring (no double-counting of the same matched term)
    has_desc_depict = False
    if clean_visual:
        phrase_match = _DESC_DEPICT_PHRASE_RE.search(clean_visual)
        if phrase_match:
            has_desc_depict = True
            matched_phrase_term = phrase_match.group("term").lower()
            other_strong: List[str] = []
            for m in _WORKER_TERM_RE.finditer(clean_visual):
                term = m.group(0).lower()
                if term != matched_phrase_term and term not in other_strong:
                    other_strong.append(term)
                    break
            if other_strong:
                score += 34
                _add_signal(f"Visual depiction: {matched_phrase_term} (+{other_strong[0]})")
            else:
                score += 28
                _add_signal(f"Visual depiction: {matched_phrase_term}")
        else:
            weak_phrase_match = _DESC_WEAK_DEPICT_PHRASE_RE.search(clean_visual)
            distinct_terms: List[str] = []
            for match in _WORKER_TERM_RE.finditer(clean_visual):
                term = match.group(0).lower()
                if term not in distinct_terms:
                    distinct_terms.append(term)
                if len(distinct_terms) >= 2:
                    break

            if weak_phrase_match and not distinct_terms:
                score += 15
                _add_signal(f"Visual depiction (weak): {weak_phrase_match.group('term').lower()}")
            elif distinct_terms:
                score += 15 if len(distinct_terms) == 1 else 22
                _add_signal(f"Catalog text: {distinct_terms[0]}")
            else:
                wp_match = _WORKPLACE_TERM_RE.search(clean_visual)
                if wp_match:
                    score += 10
                    _add_signal(f"Workplace reference: {wp_match.group(0).lower()}")
                else:
                    weak_text_match = _WEAK_TERM_RE.search(clean_visual)
                    if weak_text_match:
                        score += 6
                        _add_signal(f"Ambiguous role text: {weak_text_match.group(0).lower()}")

    # Determine plain-tool signature before figurative medium bonus so tools/molds do not get boosted
    raw_title_plus_obj = " ".join(p for p in (raw_title, raw_object_name) if p).strip()
    is_single_tool_name = (
        raw_title.lower() in _GENERIC_SINGLE_TOOL_WORDS
        or raw_object_name.lower() in _GENERIC_SINGLE_TOOL_WORDS
    )
    looks_like_tool = bool(_PLAIN_TOOL_RE.search(raw_title_plus_obj) or is_single_tool_name)

    # 4. Figurative / narrative medium bonus (only boosts non-tool items that already show worker relevance)
    if score > 0 and not looks_like_tool:
        medium_context = " ".join(p for p in (title_combined, raw_alt, raw_description) if p)
        if _FIGURATIVE_MEDIUM_RE.search(medium_context):
            score += 8
            _add_signal("Figurative medium")

    # 5. Explicit occupational inscription evidence (excludes simple "made by" stamps)
    if raw_inscr and _OCCUPATIONAL_INSCRIPTION_RE.search(raw_inscr):
        score += 12
        _add_signal("Occupational inscription")

    # 6. Plain physical tool / implement & modern reproduction suppression
    has_strong_depiction = bool(strong_subject_tags or has_title_depict_worker or has_desc_depict)
    is_plain_tool = False
    if looks_like_tool and not has_strong_depiction:
        is_plain_tool = True
        score = min(score, 20)
        signals = ["Plain tool/implement (no depicted worker)"] if score > 0 else []

    is_modern_repro = False
    repro_context = " ".join(p for p in (raw_title, raw_description) if p).strip()
    if repro_context and _MODERN_REPRO_RE.search(repro_context):
        is_modern_repro = True
        if score > 0:
            score = min(score, 15)
            _add_signal("Modern copy/reproduction")

    # 7. Image availability & metadata completeness modifier (only for genuine positive worker candidates)
    if score > 0 and not is_plain_tool and not is_modern_repro:
        if has_image is True:
            score += 5
            _add_signal("Has reference image")
        elif has_image is False:
            score -= 5
            _add_signal("No image available")

        if isinstance(filled_fields_count, int) and not isinstance(filled_fields_count, bool):
            safe_filled = max(0, filled_fields_count)
            if safe_filled >= 10:
                score += 5
                _add_signal("Rich catalog metadata")
            elif safe_filled >= 6:
                score += 2
            elif safe_filled < 4:
                score -= 3

        score = max(1, score)

    final_score = max(0, min(100, int(score)))
    if final_score >= 65:
        confidence: WorkerConfidence = "high"
    elif final_score >= 35:
        confidence = "medium"
    elif final_score > 0:
        confidence = "low"
    else:
        confidence = "none"

    return WorkerDepictionResult(
        score=final_score,
        confidence=confidence,
        signals=signals[:6],
        is_plain_tool=is_plain_tool,
    )
