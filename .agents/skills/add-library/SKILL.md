---
name: add-library
description: >-
  Add, scaffold, and verify a new museum, digital library, epigraphic database,
  or archaeological collection adapter in Seeing Ancient Work. Use when the user
  asks to add or integrate a new museum, archive, library, or collection API.
---

# Add a Library / Museum Source

Integrate new open-access museum, archaeological, or epigraphic libraries on top of the modular adapter bases in `code/backend/src/services/museums/`.

## 1. Classify the Source & Check Security Gates

Check [ADD_MUSEUMS_PLAN.md](../../../resources/ADD_MUSEUMS_PLAN.md) and choose the integration pattern:

1. **Wikidata + Wikimedia Commons (`WikidataCollectionAdapter`)** — Zero-key collections indexed in Wikidata via `P195` (collection) or `P276` (location) and Wikimedia Commons `P18`. (~15 lines of config.)
2. **Single-Pass Paginated REST API (`PaginatedSearchLibraryAdapter`)** — Search responses already include record metadata and image URLs/IDs (e.g., CMA, AIC, EDH).
3. **Two-Phase Search + Detail REST API (`TwoPhaseDetailLibraryAdapter`)** — Search returns IDs/stubs requiring per-record detail calls (e.g., Met, V&A, Arachne).
4. **Offline TEI-XML / Corpus** — No live paginated JSON search API; convert offline to `.xlsx` for `POST /objects/bulk-import`.

**Mandatory Security Checks (`.agents/rules/security-rules.md` §3 & §8):**
- All API and image endpoints MUST use strictly `https://` and public DNS hostnames (no `http://` and no raw IPv4/IPv6 addresses).
- If the library requires an API key, NEVER hardcode it. Add an optional attribute to `Config` in `code/backend/src/config.py` and set `api_key_env_var = "<VAR_NAME>"` on the adapter so unconfigured instances are automatically hidden from `GET /admin/discovery/museums`.

## 2. Allowlist Domains & Register Schema Slug

1. **`code/backend/src/url_validator.py`**:
   - Add API hostnames to `ALLOWED_API_DOMAINS` and image/IIIF hostnames to `ALLOWED_IMAGE_DOMAINS` (skip for Wikidata/Commons-only libraries, already allowlisted).
2. **`code/backend/src/schemas.py`**:
   - Add the new lowercase slug (e.g., `"getty"`) to `MuseumKey = Literal[...]`.
   - Ensure `DiscoverySearchRequest.museums` `max_length` is `>= len(ADAPTERS)`.
   - Confirm `ImageResponse.normalize_file_url` and `object_service._normalize_image_url` preserve the new library's HTTPS image URLs (`INV-STORAGE-01` / `INV-STORAGE-02`).

## 3. Implement the Adapter Using Base Builders

Consult [adapter_templates.md](./references/adapter_templates.md) for copy-ready subclasses. Every adapter MUST:
- Declare `museum_id`, `museum_name`, `present_location`, `description`, `source_prefix`, `api_domains`, `image_domains`, `recovery_priority`, and `provenance_rule` (or `provenance_url_patterns` + `location_substrings` on `WikidataCollectionAdapter`).
- Handle negative BCE years and `0 CE` without falsy-zero bugs (`INV-UI-01`), using `format_year_span(...)` when building fallback display strings.
- Leave unverified optional `2_excel` fields as `None` (never `"Unknown"`).
- Build images with `build_candidate_images(...)` and finalize records with `build_scored_candidate(...)` (uses `_finalize_candidate`, `infer_coordinates`, `build_assembled_caption`, and `_apply_worker_score`).
- Pass `defer_on_lag=True` to `_request_json(...)` during `discover()` so `429`/`5xx`/timeouts defer cleanly.
- Implement `recover_images(self, obj, source_ids)` for Review Queue image recovery.

## 4. Register in `code/backend/src/services/museums/__init__.py`

1. Import the new adapter class and pass an instance to `register_adapter(...)` in `code/backend/src/services/museums/__init__.py` (keep `BritishMuseumAdapter` last in recovery priority `900`).
2. `register_adapter(...)` automatically updates `ADAPTERS`, `PREDEFINED_MUSEUMS`, `RECOVERY_ADAPTER_ORDER`, and `provenance.py`.
3. `DiscoveryPage.jsx` loads museums dynamically from `GET /admin/discovery/museums`, and `ReviewPage.jsx` reads backend-enriched `obj.museum_id` — **no frontend edits are needed**.

## 5. Verify Registry, Three-Pillar Tests & Memory Gate

1. Run the registry contract validator (`code/backend/venv/bin/python` locally, or `python3` in CI):
   ```bash
   code/backend/venv/bin/python .agents/skills/add-library/scripts/verify_library_registry.py
   ```
2. Add **Normal**, **Edge** (empty results, `0 CE`/BCE dates, missing optional metadata, unset API key), and **Extraordinary** (SSRF host rejection, lag/429 deferral, timeout, rejected tombstone skip) tests in `code/backend/tests/test_museum_discovery.py` (with `reset_bot_defense_state()` + `_rate_limit_store.clear()` per `INV-SEC-03` and mocked HTTP).
3. Update `MEMORY.md` (`[PRODUCTION STRUCTURE]` + `[RECENT CHANGES]`) and `.agents/memory/data_and_catalog.md` §5, then run:
   ```bash
   python3 code/backend/scripts/select_changed_tests.py --relative-to-backend
   cd code/backend && venv/bin/python -m pytest tests/test_museum_discovery.py tests/test_memory_integrity.py
   python3 .agents/scripts/memory_manager.py --fix
   ```
