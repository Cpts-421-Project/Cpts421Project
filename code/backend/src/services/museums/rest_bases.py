"""
Reusable REST discovery templates and shared run-state helpers for museum &
digital library adapters.

Eliminates duplicated pagination, lag-deferral, deduplication, location
filtering, worker-depiction pooling, and progress-event boilerplate across
single-pass and two-phase REST API adapters.
"""
from __future__ import annotations

import threading
from abc import abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from ..worker_depiction_scorer import interleave_keyword_buckets, prepare_worker_keywords
from .base import (
    MAX_PAGES_PER_KEYWORD,
    BaseMuseumAdapter,
    ExistingArtifactIndex,
    ProgressCallback,
    TransientApiLagError,
    _dates_overlap,
    _emit_progress,
    _finalize_ranked_pool,
    _matches_location,
    _parse_location_terms,
    iterate_with_lag_deferral,
)


@dataclass(frozen=True)
class RecordStub:
    """Lightweight pre-parse metadata used for date-range & duplicate checks."""

    source_record_id: str
    item_start: Optional[int]
    item_end: Optional[int]
    inventory_number: Optional[str]
    external_url: Optional[str]
    title: str
    date_display: str
    present_location: Optional[str] = None


@dataclass(frozen=True)
class SearchPass:
    """A Phase 1 search pass for `TwoPhaseDetailLibraryAdapter`."""

    terms: List[str]
    pass_config: Any = None
    interleave: bool = False


class DiscoveryRunState:
    """Tracks counters, deduplication, location/worker filtering, and SSE progress for a run."""

    def __init__(
        self,
        *,
        adapter: BaseMuseumAdapter,
        limit: int,
        index: ExistingArtifactIndex,
        progress_callback: Optional[ProgressCallback] = None,
        search_mode: str = "broad",
        min_worker_score: int = 35,
        location: Optional[str] = None,
        pool_cap: Optional[int] = None,
    ) -> None:
        self.adapter = adapter
        self.limit = limit
        self.index = index
        self.progress_callback = progress_callback
        self.search_mode = search_mode
        self.min_worker_score = min_worker_score
        self.location = location
        self.location_terms = _parse_location_terms(location)
        self.worker_focused = search_mode == "worker_depictions"
        self.pool_cap = (
            pool_cap
            if pool_cap is not None
            else (min(limit * 4, 60) if self.worker_focused else limit)
        )
        self.candidates: List[Dict[str, Any]] = []
        self.pool: List[Dict[str, Any]] = []
        self.fetched_count = 0
        self.duplicates_skipped = 0
        self.rejected_skipped = 0
        self.filtered_non_worker = 0

    def current_new_count(self) -> int:
        return len(self.pool) if self.worker_focused else len(self.candidates)

    def reached_cap(self, cap: Optional[int] = None) -> bool:
        target = cap if cap is not None else self.pool_cap
        return self.current_new_count() >= target

    def emit_keyword_searching(self, keyword: str, keyword_index: int, total_keywords: int) -> None:
        _emit_progress(self.progress_callback, {
            "type": "keyword_searching",
            "museum_id": self.adapter.museum_id,
            "museum_name": self.adapter.museum_name,
            "keyword": keyword,
            "keyword_index": keyword_index,
            "total_keywords": total_keywords,
            "fetched_count": self.fetched_count,
            "new_count": self.current_new_count(),
            "duplicates_skipped": self.duplicates_skipped,
            "rejected_skipped": self.rejected_skipped,
            "filtered_non_worker": self.filtered_non_worker,
            "message": f'{self.adapter.museum_name}: searching "{keyword}" ({keyword_index}/{total_keywords})',
        })

    def emit_keyword_deferred(
        self,
        keyword: str,
        keyword_index: int,
        total_keywords: int,
        exc: TransientApiLagError,
        attempt: int,
    ) -> None:
        _emit_progress(self.progress_callback, {
            "type": "keyword_deferred",
            "museum_id": self.adapter.museum_id,
            "museum_name": self.adapter.museum_name,
            "keyword": keyword,
            "keyword_index": keyword_index,
            "total_keywords": total_keywords,
            "retry_after": exc.retry_after,
            "attempt": attempt,
            "fetched_count": self.fetched_count,
            "new_count": self.current_new_count(),
            "duplicates_skipped": self.duplicates_skipped,
            "rejected_skipped": self.rejected_skipped,
            "filtered_non_worker": self.filtered_non_worker,
            "message": (
                f'{self.adapter.museum_name}: "{keyword}" lagging/rate-limited ({exc}) '
                "— moving on and retrying later"
            ),
        })

    def emit_detail_fetching(self, detail_index: int, detail_total: int) -> None:
        _emit_progress(self.progress_callback, {
            "type": "detail_fetching",
            "museum_id": self.adapter.museum_id,
            "museum_name": self.adapter.museum_name,
            "detail_index": detail_index,
            "detail_total": detail_total,
            "fetched_count": self.fetched_count,
            "new_count": self.current_new_count(),
            "duplicates_skipped": self.duplicates_skipped,
            "rejected_skipped": self.rejected_skipped,
            "filtered_non_worker": self.filtered_non_worker,
            "message": f"{self.adapter.museum_name}: inspecting record {detail_index} of {detail_total}...",
        })

    def is_duplicate_or_rejected(self, stub: RecordStub) -> bool:
        """Check full stub identifiers against ExistingArtifactIndex."""
        reason = self.index.match_reason(
            museum_id=self.adapter.museum_id,
            inventory_number=stub.inventory_number,
            source_record_id=stub.source_record_id,
            external_url=stub.external_url,
            object_type=stub.title,
            present_location=stub.present_location or self.adapter.present_location,
            date_display=stub.date_display,
        )
        if reason is not None:
            self.duplicates_skipped += 1
            if reason == "rejected":
                self.rejected_skipped += 1
            return True
        return False

    def is_id_duplicate_or_rejected(
        self,
        source_record_id: str,
        inventory_number: Optional[str] = None,
    ) -> bool:
        """Phase 1 pre-detail duplicate/rejection check (increments fetched_count on skip)."""
        reason = self.index.match_reason(
            museum_id=self.adapter.museum_id,
            inventory_number=inventory_number,
            source_record_id=source_record_id,
        )
        if reason is not None:
            self.fetched_count += 1
            self.duplicates_skipped += 1
            if reason == "rejected":
                self.rejected_skipped += 1
            return True
        return False

    def accept_candidate(
        self,
        parsed: Optional[Dict[str, Any]],
        *,
        source_record_id: str,
        matched_kw: str,
    ) -> bool:
        """Validate image/location/worker gates and enqueue or register `parsed`."""
        if not parsed or not parsed.get("images"):
            return False
        if self.location_terms and not _matches_location(parsed, self.location):
            return False

        if self.worker_focused:
            if parsed.get("worker_relevance_score", 0) < self.min_worker_score:
                self.filtered_non_worker += 1
                return False
            self.pool.append(parsed)
            return True

        self.index.register(
            museum_id=self.adapter.museum_id,
            inventory_number=parsed.get("inventory_number"),
            source_record_id=source_record_id,
            external_url=parsed.get("external_url"),
            object_type=parsed.get("object_type"),
            present_location=parsed.get("present_location"),
            date_display=parsed.get("date_display"),
        )
        self.candidates.append(parsed)
        _emit_progress(self.progress_callback, {
            "type": "candidate_found",
            "museum_id": self.adapter.museum_id,
            "museum_name": self.adapter.museum_name,
            "object_type": parsed["object_type"],
            "matched_keyword": matched_kw,
            "fetched_count": self.fetched_count,
            "new_count": len(self.candidates),
            "duplicates_skipped": self.duplicates_skipped,
            "rejected_skipped": self.rejected_skipped,
            "filtered_non_worker": self.filtered_non_worker,
            "message": f'Found "{parsed["object_type"]}" at {self.adapter.museum_name}',
        })
        return True

    def finalize(self) -> Tuple[List[Dict[str, Any]], int, int, int, int]:
        """Finalize ranked worker pool if active and return the adapter result tuple."""
        if self.worker_focused:
            self.candidates = _finalize_ranked_pool(
                self.pool,
                limit=self.limit,
                index=self.index,
                progress_callback=self.progress_callback,
                museum_id=self.adapter.museum_id,
                museum_name=self.adapter.museum_name,
                fetched_count=self.fetched_count,
                duplicates_skipped=self.duplicates_skipped,
                rejected_skipped=self.rejected_skipped,
                filtered_non_worker=self.filtered_non_worker,
            )
        return (
            self.candidates,
            self.fetched_count,
            self.duplicates_skipped,
            self.rejected_skipped,
            self.filtered_non_worker,
        )


class PaginatedSearchLibraryAdapter(BaseMuseumAdapter):
    """
    Reusable template for single-pass paginated REST APIs where search responses
    already include record metadata and image URLs/IDs.
    """

    start_page: int = 0
    page_limit_multiplier: int = 2
    page_limit_max: int = 25
    worker_pool_multiplier: int = 4
    worker_pool_max: int = 60

    @abstractmethod
    def _fetch_search_page(
        self,
        keyword: str,
        page: int,
        *,
        page_limit: int,
        date_start: int,
        date_end: int,
        location_terms: List[str],
        worker_focused: bool,
    ) -> Tuple[Sequence[Any], Any]:
        """Execute a search page request and return `(items, page_ctx)`."""

    @abstractmethod
    def _extract_page_identity(
        self,
        item: Any,
        page_ctx: Any,
    ) -> Optional[Tuple[str, str]]:
        """Return `(source_record_id, dedup_page_key)` or `None` to skip invalid rows."""

    @abstractmethod
    def _extract_item_stub(
        self,
        item: Any,
        rec_id: str,
        page_ctx: Any,
    ) -> RecordStub:
        """Extract lightweight dates, identifiers, and title for pre-parse filtering."""

    @abstractmethod
    def _build_candidate(
        self,
        item: Any,
        stub: RecordStub,
        *,
        matched_kw: str,
        page_ctx: Any,
    ) -> Optional[Dict[str, Any]]:
        """Parse an upstream item into a finalized, worker-scored candidate dict."""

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
        worker_focused = search_mode == "worker_depictions"
        pool_cap = (
            min(limit * self.worker_pool_multiplier, self.worker_pool_max)
            if worker_focused
            else limit
        )
        state = DiscoveryRunState(
            adapter=self,
            limit=limit,
            index=index,
            progress_callback=progress_callback,
            search_mode=search_mode,
            min_worker_score=min_worker_score,
            location=location,
            pool_cap=pool_cap,
        )
        search_keywords = (
            prepare_worker_keywords(keywords, worker_focused=True)
            if state.worker_focused
            else list(keywords)
        )
        page_limit = min(limit * self.page_limit_multiplier, self.page_limit_max)
        evaluated_keys: Set[str] = set()
        seen_ids_by_kw: Dict[str, Set[str]] = {}

        def _on_keyword_defer(
            kw: str,
            kw_idx: int,
            total_q: int,
            exc: TransientApiLagError,
            attempt: int,
        ) -> None:
            state.emit_keyword_deferred(kw, kw_idx, total_q, exc, attempt)

        def _search_keyword(kw: str, kw_idx: int, total_q: int) -> bool:
            if state.reached_cap():
                return True
            state.emit_keyword_searching(kw, kw_idx, total_q)
            seen_page_ids = seen_ids_by_kw.setdefault(kw, set())
            for page in range(self.start_page, self.start_page + MAX_PAGES_PER_KEYWORD):
                if cancel_event and cancel_event.is_set():
                    break
                if state.reached_cap():
                    break
                items, page_ctx = self._fetch_search_page(
                    kw,
                    page,
                    page_limit=page_limit,
                    date_start=date_start,
                    date_end=date_end,
                    location_terms=state.location_terms,
                    worker_focused=state.worker_focused,
                )
                unseen_on_page = 0
                for item in items:
                    if cancel_event and cancel_event.is_set():
                        break
                    if state.reached_cap():
                        break
                    identity = self._extract_page_identity(item, page_ctx)
                    if identity is None:
                        continue
                    rec_id, page_key = identity
                    if page_key:
                        if page_key in seen_page_ids or (
                            state.worker_focused and page_key in evaluated_keys
                        ):
                            continue
                        seen_page_ids.add(page_key)
                        if state.worker_focused:
                            evaluated_keys.add(page_key)
                    unseen_on_page += 1
                    state.fetched_count += 1

                    stub = self._extract_item_stub(item, rec_id, page_ctx)
                    if not _dates_overlap(stub.item_start, stub.item_end, date_start, date_end):
                        continue
                    if state.is_duplicate_or_rejected(stub):
                        continue

                    parsed = self._build_candidate(
                        item,
                        stub,
                        matched_kw=kw,
                        page_ctx=page_ctx,
                    )
                    state.accept_candidate(
                        parsed,
                        source_record_id=stub.source_record_id,
                        matched_kw=kw,
                    )
                if len(items) < page_limit or unseen_on_page == 0:
                    break
            return state.reached_cap()

        iterate_with_lag_deferral(
            search_keywords,
            _search_keyword,
            cancel_event=cancel_event,
            on_defer=_on_keyword_defer,
        )
        return state.finalize()


class TwoPhaseDetailLibraryAdapter(BaseMuseumAdapter):
    """
    Reusable template for two-phase REST APIs that first collect candidate IDs
    across one or more keyword passes and then fetch per-record detail payloads.
    """

    start_page: int = 0
    page_limit_multiplier: int = 2
    page_limit_max: int = 25
    broad_detail_multiplier: int = 3
    broad_detail_max: int = 30
    worker_detail_multiplier: int = 5
    worker_detail_max: int = 60
    worker_pool_multiplier: int = 4

    @abstractmethod
    def _build_search_passes(
        self,
        keywords: List[str],
        *,
        worker_focused: bool,
    ) -> List[SearchPass]:
        """Return ordered Phase 1 `SearchPass` definitions."""

    @abstractmethod
    def _fetch_id_page(
        self,
        term: str,
        page: int,
        *,
        page_limit: int,
        date_start: int,
        date_end: int,
        location_terms: List[str],
        pass_config: Any,
    ) -> Sequence[Any]:
        """Fetch one search result page of record IDs or lightweight summaries."""

    @abstractmethod
    def _extract_search_hit(
        self,
        raw_hit: Any,
    ) -> Optional[Tuple[str, Any, Optional[str]]]:
        """
        Parse a Phase 1 search hit into `(source_record_id, search_item, optional_inventory)`
        or return `None` to ignore malformed hits.
        """

    @abstractmethod
    def _fetch_detail(
        self,
        rec_id: str,
        search_item: Any,
    ) -> Optional[Tuple[Any, Any]]:
        """Fetch detail payload for `rec_id` returning `(detail, detail_ctx)` or `None`."""

    def _should_include_detail(
        self,
        detail: Any,
        search_item: Any,
        detail_ctx: Any,
    ) -> bool:
        """Optional Phase 2 pre-parse filter (e.g., public domain verification)."""
        return True

    @abstractmethod
    def _extract_detail_stub(
        self,
        detail: Any,
        rec_id: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> RecordStub:
        """Extract lightweight dates, identifiers, and title from a detail payload."""

    @abstractmethod
    def _build_detail_candidate(
        self,
        detail: Any,
        stub: RecordStub,
        *,
        matched_kw: str,
        search_item: Any,
        detail_ctx: Any,
    ) -> Optional[Dict[str, Any]]:
        """Parse a detail record into a finalized, worker-scored candidate dict."""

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
        worker_focused = search_mode == "worker_depictions"
        detail_cap = (
            min(limit * self.worker_detail_multiplier, self.worker_detail_max)
            if worker_focused
            else min(limit * self.broad_detail_multiplier, self.broad_detail_max)
        )
        pool_cap = (
            min(limit * self.worker_pool_multiplier, detail_cap)
            if worker_focused
            else limit
        )
        state = DiscoveryRunState(
            adapter=self,
            limit=limit,
            index=index,
            progress_callback=progress_callback,
            search_mode=search_mode,
            min_worker_score=min_worker_score,
            location=location,
            pool_cap=pool_cap,
        )
        page_limit = min(limit * self.page_limit_multiplier, self.page_limit_max)

        passes = self._build_search_passes(keywords, worker_focused=worker_focused)
        total_q = max(1, sum(len(p.terms) for p in passes))
        queued: List[Tuple[str, Any, str]] = []
        seen_ids: Set[str] = set()

        def _collect_pass(
            search_pass: SearchPass,
            *,
            idx_offset: int,
            remaining_cap: int,
        ) -> List[Tuple[str, Any, str]]:
            if remaining_cap <= 0 or not search_pass.terms:
                return []
            buckets_by_term: Dict[str, List[Tuple[str, Any, str]]] = {}
            collected_count = 0

            def _on_term_defer(
                term: str,
                offset_idx: int,
                _total: int,
                exc: TransientApiLagError,
                attempt: int,
            ) -> None:
                state.emit_keyword_deferred(
                    term,
                    idx_offset + offset_idx,
                    total_q,
                    exc,
                    attempt,
                )

            def _collect_term(term: str, offset_idx: int, _total: int) -> bool:
                nonlocal collected_count
                if collected_count >= remaining_cap:
                    return True
                state.emit_keyword_searching(term, idx_offset + offset_idx, total_q)
                bucket = buckets_by_term.setdefault(term, [])
                for page in range(self.start_page, self.start_page + MAX_PAGES_PER_KEYWORD):
                    stop_term = False
                    if cancel_event and cancel_event.is_set():
                        break
                    if collected_count >= remaining_cap:
                        break
                    raw_hits = self._fetch_id_page(
                        term,
                        page,
                        page_limit=page_limit,
                        date_start=date_start,
                        date_end=date_end,
                        location_terms=state.location_terms,
                        pass_config=search_pass.pass_config,
                    )
                    unseen_on_page = 0
                    for raw_hit in raw_hits:
                        parsed_hit = self._extract_search_hit(raw_hit)
                        if parsed_hit is None:
                            continue
                        rec_id, search_item, opt_inv = parsed_hit
                        if rec_id in seen_ids:
                            continue
                        unseen_on_page += 1
                        seen_ids.add(rec_id)
                        if state.is_id_duplicate_or_rejected(rec_id, inventory_number=opt_inv):
                            continue
                        bucket.append((rec_id, search_item, term))
                        collected_count += 1
                        if collected_count >= remaining_cap:
                            stop_term = True
                            break
                    if stop_term or len(raw_hits) < page_limit or unseen_on_page == 0:
                        break
                return collected_count >= remaining_cap

            iterate_with_lag_deferral(
                search_pass.terms,
                _collect_term,
                cancel_event=cancel_event,
                on_defer=_on_term_defer,
            )
            buckets = [buckets_by_term[t] for t in search_pass.terms if buckets_by_term.get(t)]
            if search_pass.interleave:
                return interleave_keyword_buckets(buckets, remaining_cap)
            flat: List[Tuple[str, Any, str]] = []
            for b in buckets:
                flat.extend(b)
                if len(flat) >= remaining_cap:
                    return flat[:remaining_cap]
            return flat

        idx_offset = 0
        for search_pass in passes:
            if cancel_event and cancel_event.is_set():
                break
            remaining = detail_cap - len(queued)
            if remaining <= 0:
                break
            queued.extend(
                _collect_pass(
                    search_pass,
                    idx_offset=idx_offset,
                    remaining_cap=remaining,
                )
            )
            idx_offset += len(search_pass.terms)

        def _inspect_record(
            entry: Tuple[str, Any, str],
            detail_idx: int,
            detail_total: int,
        ) -> bool:
            if state.reached_cap():
                return True
            rec_id, search_item, matched_kw = entry
            state.emit_detail_fetching(detail_idx, detail_total)
            detail_result = self._fetch_detail(rec_id, search_item)
            if detail_result is None:
                return False
            detail, detail_ctx = detail_result
            state.fetched_count += 1

            if not self._should_include_detail(detail, search_item, detail_ctx):
                return False

            stub = self._extract_detail_stub(detail, rec_id, search_item, detail_ctx)
            if not _dates_overlap(stub.item_start, stub.item_end, date_start, date_end):
                return False
            if state.is_duplicate_or_rejected(stub):
                return False

            parsed = self._build_detail_candidate(
                detail,
                stub,
                matched_kw=matched_kw,
                search_item=search_item,
                detail_ctx=detail_ctx,
            )
            state.accept_candidate(
                parsed,
                source_record_id=stub.source_record_id,
                matched_kw=matched_kw,
            )
            return state.reached_cap()

        iterate_with_lag_deferral(
            queued,
            _inspect_record,
            cancel_event=cancel_event,
        )
        return state.finalize()
