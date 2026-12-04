# Plan: Adding New Museums to Seeing Ancient Work

> **Target Area:** Admin Museum Discovery & Import (`code/backend/src/services/museum_discovery_service.py`, `code/frontend/src/pages/DiscoveryPage.jsx`)
> **Related Docs:** [DATABASE_DESIGN.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/resources/DATABASE_DESIGN.md), [MEMORY.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/MEMORY.md)

---

## 1. Goal & Current State

Expand **Seeing Ancient Work**'s open-access museum discovery pipeline beyond its current five predefined adapters so admins can discover, score, deduplicate, and stage ancient and early medieval (`0–899 CE` default, plus BCE presets) worker-depiction artifacts from additional major collections.

### Current Predefined Museums (5)
Defined in `PREDEFINED_MUSEUMS` and `ADAPTERS` in [museum_discovery_service.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/services/museum_discovery_service.py):

| Slug (`MuseumKey`) | Museum | Integration Type | SSRF Allowlisted Hosts |
| :--- | :--- | :--- | :--- |
| `met` | The Metropolitan Museum of Art | Met Open Access API `v1.1/search` + `v1/objects` | `collectionapi.metmuseum.org`, `images.metmuseum.org`, `www.metmuseum.org` |
| `cma` | Cleveland Museum of Art | CMA Open Access API | `openaccess-api.clevelandart.org`, `openaccess-cdn.clevelandart.org` |
| `aic` | Art Institute of Chicago | AIC Public API `v1` + IIIF Image Service | `api.artic.edu`, `www.artic.edu` |
| `vam` | Victoria and Albert Museum | V&A Collection API `v2` + Framemark IIIF | `api.vam.ac.uk`, `framemark.vam.ac.uk` |
| `bm` | The British Museum | Wikidata Action API (`P195=Q6373\|P276=Q6373`) + Wikimedia Commons | `www.wikidata.org`, `commons.wikimedia.org`, `upload.wikimedia.org` |

> **Maintainability Note:** `museum_discovery_service.py` is currently ~3,828 lines. Scaling cleanly beyond 5 museums should begin with a small modularization (Phase 0) so each new museum does not require editing giant `if/elif` chains across multiple files.

---

## 2. Prioritized Candidate Museums (Ancient & 0–899 CE Worker Depictions)

### Wave 1 — Zero-Key Wikidata + Wikimedia Commons Museums (Fastest ROI)
These reuse the existing `BritishMuseumAdapter` pattern (`www.wikidata.org` + `commons.wikimedia.org` + `upload.wikimedia.org`), requiring **no new API keys** and **no new SSRF allowlist domains** for API/image fetches:

| Slug | Museum | Wikidata QID | Why It Fits Ancient Worker Depictions |
| :--- | :--- | :--- | :--- |
| `mann` | Museo Archeologico Nazionale di Napoli | `Q637248` | Pompeii & Herculaneum frescoes, shop signs, and reliefs of bakers, fullers, weavers, carpenters, and merchants. |
| `vatican` | Vatican Museums | `Q182955` | Roman & Early Christian funerary reliefs and gold-glass craft scenes (complements existing catalog record `60788`). |
| `louvre` | Musée du Louvre *(Wave 1 via Wikidata; upgradeable in Wave 2)* | `Q19675` | Vast Egyptian, Mesopotamian, Greek, Roman, Coptic, and Byzantine holdings. |
| `ashmolean` | Ashmolean Museum, Oxford | `Q636400` | Roman Britain, Egypt, Greece, and Near East occupational artifacts. |
| `capitoline` | Capitoline Museums | `Q333906` | Ostia & Roman funerary occupational reliefs and marble inscriptions. |

### Wave 2 — Zero-Key Direct Museum / Archaeological Open-Access APIs
Direct collection APIs provide richer dimensions, weights, inscriptions, and accession metadata than Wikidata alone:

| Slug | Source | API & Image Endpoints | Notes |
| :--- | :--- | :--- | :--- |
| `edh` | Epigraphic Database Heidelberg (EDH) | `https://edh.ub.uni-heidelberg.de/data/api` (`/inschrift/suche` + `/foto/suche`, DTS) | CC BY-SA 4.0 JSON REST API with `dat_jahr_a`/`dat_jahr_e` BCE/CE year bounds, findspots, transcriptions, and photos. |
| `arachne` | iDAI.objects Arachne (DAI) | `https://arachne.dainst.org/data` (`/search`, `/entity/{id}`, image endpoints) | German Archaeological Institute JSON REST API for ancient Mediterranean sculptures, reliefs, and archaeological objects. |
| `louvre` | Musée du Louvre (Direct API upgrade) | `collections.louvre.fr` JSON API | Higher recall and richer French/English metadata than Wikidata `Q19675` if Wave 1 coverage is sparse. |
| `getty` | J. Paul Getty Museum | `data.getty.edu` (Linked Art JSON-LD) + `media.getty.edu` (IIIF) | Strong Greek, Roman, Etruscan, and Byzantine antiquities with Open Content IIIF images. |

### Wave 3 — Free-API-Key Museums (Optional Env Vars in `config.py`)
Require free registration keys. Must remain **optional** at runtime:

| Slug | Museum | Env Var (`config.py`) | Endpoints | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `harvard` | Harvard Art Museums | `HARVARD_ART_API_KEY` | `api.harvardartmuseums.org` + `ids.lib.harvard.edu` | Mediterranean, Byzantine, Egyptian, and Near Eastern holdings. |
| `europeana` | Europeana | `EUROPEANA_API_KEY` | `api.europeana.eu` | Pan-European archaeological aggregator (Italy, Greece, France, Germany, Spain) — also aggregates EAGLE partner records (EDR, EDB, HEpOl). |
| `smithsonian` | Smithsonian Open Access | `SMITHSONIAN_API_KEY` | `api.si.edu` | CC0 archaeology and Freer/Sackler collections. |
| `rijks` | Rijksmuseum | `RIJKSMUSEUM_API_KEY` | `data.rijksmuseum.nl` / `www.rijksmuseum.nl` | Classical & Near Eastern holdings (best checked for `0–899 CE` coverage before prioritizing). |

> **Security Rule (`security-rules.md §8`):** Never hardcode API keys in source, tests, or seed files. Read keys exclusively from `Config` environment variables, and omit or mark unconfigured API-key museums as unavailable in `GET /admin/discovery/museums` when their env var is unset.

### Wave 4 — Open EpiDoc TEI-XML & Offline/Bulk-Import Epigraphic Corpora
These projects publish authoritative open **EpiDoc TEI-XML** datasets rather than a live paginated JSON search API. Rather than adding fragile live XML/HTML scraping inside request handlers, ingest them via an offline EpiDoc-to-`.xlsx`/SQL script feeding the existing bulk upload pipeline (`POST /objects/bulk-import`):

| Slug | Source | Data Access | Scope |
| :--- | :--- | :--- | :--- |
| `isicily` | [I.Sicily Project](https://isicily.org/) | Open EpiDoc TEI-XML (`github.com/ISicily/ISicily` + Zenodo + DTS/IIIF) | Ancient & Late Antique inscriptions from Sicily. |
| `rib` | [Roman Inscriptions of Britain (RIB)](https://romaninscriptionsofbritain.org/) via [LatinNow](https://latinnow.eu/online-resources-2/) | EFES / EpiDoc TEI-XML | RIB I–III, Vindolanda, Bloomberg, and Bath tablets (also complements existing Vindolanda catalog records). |
| `irt` | [Inscriptions of Roman Tripolitania (IRT)](https://libyanepigraphy.org/2024/04/11/introducing-inscriptions-of-roman-tripolitania/) | Open EpiDoc TEI-XML corpus | Roman & Late Antique North African epigraphy (Tripolitania). |

### Web-Only, Subscription, Aggregator-Backed & SSRF-Restricted Research Portals
The remaining requested databases lack a public HTTPS JSON API or violate strict SSRF policies (`security-rules.md §3`: `https://` only + explicit hostname allowlist, no raw IPv4 or `http://`). Track them as curated **External Research Portals** links (e.g., an optional reference drawer on `DiscoveryPage.jsx`) or ingest selected pieces via **Europeana** (Wave 3) and **Bulk Excel Upload**:

| Source | URL | Access / Security Constraint | Recommended Handling |
| :--- | :--- | :--- | :--- |
| **EAGLE / Epigraphic Database Roma (EDR)** | `http://www.edr-edr.it/en/present_en.php` | Web portal & `http://` only (disallowed by `security-rules.md §3` strict HTTPS). | External portal link + partial discovery via **Europeana** (Wave 3). |
| **Epigraphic Database Bari (EDB)** | `https://www.edb.uniba.it/` | Christian inscriptions (Rome, 3rd–8th c. CE); web search portal only, no public JSON search API. | External portal link + EAGLE/Europeana aggregation + Bulk Excel Upload. |
| **Hispania Epigraphica Online (HEpOl)** | `https://hepol.uah.es/` | Iberian/Visigothic stone inscriptions; web search portal only, no public JSON search API. | External portal link + EAGLE/Europeana aggregation + Bulk Excel Upload. |
| **Index of Medieval Art (Princeton)** | `https://theindex.princeton.edu/s/Browse.action` | Institutional subscription required for full records/images; no public open-access API. | External portal link for manual curation + Bulk Excel Upload. |
| **Dumbarton Oaks MMDB** | `https://www.doaks.org/resources/mmdb/how-to-search-the-database` | Byzantine & medieval search portal; no public REST JSON search API. | External portal link for manual curation + Bulk Excel Upload. |
| **Heilbrunn Timeline of Art History** | `https://www.metmuseum.org/toah/about` | Curated scholarly essays rather than an artifact search API. | External reference link; underlying Met Museum objects are already covered by the live `met` adapter. |
| **Demotic Palaeographical Database Project (DPDP)** | `http://129.206.5.162/beta/palaeography/palaeography.html` | Raw IPv4 address + `http://` only — strictly disallowed for backend requests by `security-rules.md §3` (SSRF policy). | External reference link only (no backend proxy or fetcher). |

---

## 3. Phase 0: Architectural Prep (Before Adding >2 New Museums)

1. **Split `museum_discovery_service.py` into `code/backend/src/services/museums/`:**
   - `base.py`: `BaseMuseumAdapter` interface (`museum_id`, `search(...)`, `recover_images(obj, source_ids)`, `extract_provenance(...)`) plus shared HTTP, dimension/weight parsing, date normalization, and `2_excel` field mapping helpers.
   - `wikidata_base.py`: Generalize `BritishMuseumAdapter` into a parameterized `WikidataCollectionAdapter(museum_id, collection_qids, name, present_location, external_url_pattern)` so each Wave 1 museum is ~20–40 lines of configuration.
   - Individual modules (`met.py`, `cma.py`, `aic.py`, `vam.py`, `bm.py`, plus new museums) registered in a single `ADAPTERS` registry.
2. **Registry-Driven Provenance & Image Recovery (Open/Closed Principle):**
   - Replace the hardcoded `if/elif` chains in `_infer_recovery_urls()` ([museum_discovery_service.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/services/museum_discovery_service.py#L3620-L3759)) and `extract_museum_provenance()` ([rejection_service.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/services/rejection_service.py#L46-L120)) with adapter/registry dispatch so adding a museum requires touching one place for provenance and recovery.
3. **Remove Hardcoded Frontend Museum Lists:**
   - In [DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx), remove the two hardcoded fallback arrays `['met', 'cma', 'aic', 'vam', 'bm']` (lines 306 and 526) so `selectedMuseums` is populated dynamically from `GET /admin/discovery/museums`.
   - Ensure the museum checkbox grid scales cleanly to 8–12+ museums with responsive columns and clear "Select All / Clear" controls.

---

## 4. Per-Museum Integration Checklist

For **every** new museum added, verify all of the following touchpoints:

### Backend
- [ ] **SSRF Allowlist ([url_validator.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/url_validator.py)):**
  - Add strict `https://` API hostnames to `ALLOWED_API_DOMAINS` and image/IIIF hostnames to `ALLOWED_IMAGE_DOMAINS`.
  - *(Skip for Wave 1 Wikidata/Commons-only museums, as `www.wikidata.org`, `commons.wikimedia.org`, and `upload.wikimedia.org` are already allowlisted.)*
- [ ] **Optional Env Config ([config.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/config.py)):**
  - For Wave 3 API-key museums only: add an optional `Config.<MUSEUM>_API_KEY` attribute; document in Railway service env vars.
- [ ] **Request/Response Schemas ([schemas.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/schemas.py)):**
  - Add the new slug to `MuseumKey = Literal[...]` (line 230).
  - Increase `DiscoverySearchRequest.museums` `max_length` (currently `5` on line 283) to `>= len(PREDEFINED_MUSEUMS)`.
  - Verify `ImageResponse.normalize_file_url` does **not** mangle the new museum's fallback HTTPS image URLs (`INV-STORAGE-01`).
- [ ] **Discovery Catalog & Adapter ([museum_discovery_service.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/services/museum_discovery_service.py) / `museums/`):**
  - Add metadata entry to `PREDEFINED_MUSEUMS` (`id`, `name`, `present_location`, `description`, `default_keywords`, `default_date_start=0`, `default_date_end=899`, `default_limit=10`).
  - Support both `search_mode="broad"` and `search_mode="worker_depictions"`.
  - Advance up to `MAX_PAGES_PER_KEYWORD = 3` pages past deduplicated/rejected records (`ExistingArtifactIndex`).
  - Handle BCE negative dates and year `0 CE` without falsy-zero bugs (`INV-UI-01`).
  - Map full `2_excel` fields (structured `cm` dimensions, `kg` weight, HTML-stripped description, inscriptions, publications, `COORDINATE_RULES` coordinate inference, multi-image `source_identifier`s, `assembled_caption`) — leave unverified fields `None`, never `'Unknown'`.
  - Score candidates via `_apply_worker_score(...)` and ensure filtered-out candidates are **not** registered in `ExistingArtifactIndex`.
  - Register adapter in `ADAPTERS`.
  - Add image recovery support in `_infer_recovery_urls()` (caches into S3 via `download_and_store_image`, preserving validated allowlisted HTTPS URLs if bucket caching fails per `INV-STORAGE-01` & `INV-SEC-01`).
- [ ] **Rejection & Provenance Suppression ([rejection_service.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/src/services/rejection_service.py)):**
  - Add URL regex, `source_identifier` regex, and `present_location` fallback in `extract_museum_provenance()` so rejected items stay permanently suppressed (`INV-DB-07`).

### Frontend & Edge
- [ ] **Discovery UI ([DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx) & [discoveryStream.js](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/utils/discoveryStream.js)):**
  - Confirm dynamic museum list rendering, progress bar streaming per museum, and selection state.
- [ ] **Nginx CSP ([nginx.conf.template](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/nginx.conf.template)):**
  - `img-src 'self' data: https: blob:` already permits HTTPS candidate preview thumbnails on `DiscoveryPage`; no change needed unless CSP is later tightened to explicit domains.

---

## 5. Testing & Verification Plan

Following [test-rule.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/rules/test-rule.md) and system invariants:

### Backend Tests ([test_museum_discovery.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/tests/test_museum_discovery.py), [test_s3_service.py](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/backend/tests/test_s3_service.py))
- **Normal cases:** Mocked valid API payload -> normalized `DiscoveryCandidate` with full `2_excel` fields, `worker_relevance_score`, and validated image URLs.
- **Edge cases:** Empty API results; BCE negative years & `0 CE` boundaries (`INV-UI-01`); pagination across `MAX_PAGES_PER_KEYWORD` past existing/rejected hits; missing optional metadata left as `None` (no `'Unknown'` placeholders); optional API key unset gracefully skips/hides museum.
- **Extraordinary cases:** HTTP `429`/`500`/timeout failures; malformed JSON; non-HTTPS or non-allowlisted SSRF URLs rejected by `url_validator`; duplicate & `rejected_artifacts` tombstones suppressed (`INV-DB-07`); image recovery S3 fallback (`INV-STORAGE-01`).
- **Isolation (`INV-SEC-03`):** Always call `reset_bot_defense_state()` and `_rate_limit_store.clear()` in test fixtures; mock all outbound HTTP calls.

### Frontend Tests ([DiscoveryPage.test.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/test/DiscoveryPage.test.jsx))
- Verify new museums returned by `GET /admin/discovery/museums` render dynamically, toggle cleanly, and stream per-museum progress updates.

### Memory & CI Gate
- Map any new files under `code/backend/src/` in [MEMORY.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/MEMORY.md).
- Update [data_and_catalog.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/memory/data_and_catalog.md) with the new adapters.
- Run `python3 .agents/scripts/memory_manager.py --fix`, backend `pytest`, and frontend `npm test`.

---

## 6. Suggested Rollout Sequence (`staging` → PR → `main`)

1. **PR 1 *(Completed)* — Modularization & Dynamic Registry (Phase 0):**
   - Extracted `code/backend/src/services/museums/` (`base.py`, `provenance.py`, `wikidata_base.py`, existing 5 adapters).
   - Switched `_infer_recovery_urls()` and `extract_museum_provenance()` to registry dispatch.
   - Bumped `DiscoverySearchRequest.museums` `max_length=25` in `schemas.py` and removed hardcoded `['met', 'cma', 'aic', 'vam', 'bm']` fallbacks in `DiscoveryPage.jsx`.
2. **PR 2 *(Completed)* — Wave 1 Wikidata Museums:**
   - Added `mann`, `vatican`, `louvre`, `ashmolean`, and `capitoline` via `WikidataCollectionAdapter` (`wikidata_museums.py`) with provenance disambiguation and unit tests.
3. **PR 3 *(Partially Completed: `edh` & `arachne` live)* — Wave 2 Direct Zero-Key HTTPS JSON APIs:**
   - Added `edh` (Epigraphic Database Heidelberg) and `arachne` (iDAI.objects Arachne) with `url_validator.py` allowlist updates and tests; `getty` (and optional direct `louvre` API upgrade) remain for follow-up.
4. **PR 4 — Wave 3 Optional API-Key APIs:**
   - Add `HARVARD_ART_API_KEY`, `EUROPEANA_API_KEY` (unlocking EAGLE/EDR/EDB/HEpOl aggregation), and `SMITHSONIAN_API_KEY` support in `config.py` plus adapters for `harvard`, `europeana`, and `smithsonian`.
5. **PR 5 — Wave 4 EpiDoc TEI-XML Offline Converter & External Research Portals Drawer:**
   - Add an offline EpiDoc TEI-XML-to-`.xlsx` converter for `isicily`, `rib`, and `irt` feeding `POST /objects/bulk-import`.
   - Optionally surface the web-only/subscription/SSRF-restricted sources (Index of Medieval Art, Dumbarton Oaks MMDB, Heilbrunn TOAH, EDB, HEpOl, EAGLE/EDR, DPDP) as an "External Research Portals" reference drawer on `DiscoveryPage.jsx`.
