import { useState, useEffect } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import FilterSidebar from '../components/FilterSidebar';
import ArtifactGrid from '../components/ArtifactGrid';
import useArtifacts from '../hooks/useArtifacts';

const hasValue = (val) => val !== null && val !== undefined && val !== '';

const SearchPage = () => {
    const location = useLocation();
    const [searchParams, setSearchParams] = useSearchParams();
    const [statusNotice, setStatusNotice] = useState(() =>
        location.state?.deletedArtifactTitle
            ? `Deleted artifact "${location.state.deletedArtifactTitle}".`
            : ''
    );

    // Initialize filters from URL parameters if present
    const [filters, setFilters] = useState(() => {
        const initialSearch = searchParams.get('search') || searchParams.get('q') || '';
        const rawTags = [
            ...searchParams.getAll('tag'),
            ...searchParams.getAll('tags'),
        ];
        const initialTags = [...new Set(
            rawTags
                .flatMap((t) => t.split(','))
                .map((t) => t.trim())
                .filter(Boolean)
        )];
        const rawIds = searchParams.getAll('ids');
        const initialIds = [...new Set(
            rawIds
                .flatMap((v) => v.split(','))
                .map((v) => parseInt(v.trim(), 10))
                .filter((n) => Number.isInteger(n) && n > 0)
        )];
        const initialMapLabel = searchParams.get('map_label') || '';
        const start = searchParams.get('date_start');
        const end = searchParams.get('date_end');
        const parsedStart = hasValue(start) ? parseInt(start, 10) : null;
        const parsedEnd = hasValue(end) ? parseInt(end, 10) : null;

        return {
            search: initialSearch,
            selectedTags: initialTags,
            selectedIds: initialIds,
            mapClusterLabel: initialMapLabel,
            startDate: Number.isNaN(parsedStart) ? null : parsedStart,
            endDate: Number.isNaN(parsedEnd) ? null : parsedEnd,
            sortBy: searchParams.get('sort_by') || 'title',
            sortOrder: searchParams.get('sort_order') || 'asc',
        };
    });

    const { artifacts, loading, error } = useArtifacts(filters);

    // Sync URL when filters or sort change
    useEffect(() => {
        const params = new URLSearchParams();
        if (filters.search) params.set('search', filters.search);
        if (filters.selectedTags && filters.selectedTags.length > 0) {
            filters.selectedTags.forEach((t) => params.append('tag', t));
        }
        if (filters.selectedIds && filters.selectedIds.length > 0) {
            params.set('ids', filters.selectedIds.join(','));
            if (filters.mapClusterLabel) {
                params.set('map_label', filters.mapClusterLabel);
            }
        }
        if (hasValue(filters.startDate)) params.set('date_start', filters.startDate.toString());
        if (hasValue(filters.endDate)) params.set('date_end', filters.endDate.toString());
        if (filters.sortBy && filters.sortBy !== 'title') params.set('sort_by', filters.sortBy);
        if (filters.sortOrder && filters.sortOrder !== 'asc') params.set('sort_order', filters.sortOrder);

        setSearchParams(params, { replace: true });
    }, [filters, setSearchParams]);

    const handleRemoveTag = (tagToRemove) => {
        setFilters((prev) => ({
            ...prev,
            selectedTags: prev.selectedTags.filter((t) => t !== tagToRemove),
        }));
    };

    const handleClearMapSelection = () => {
        setFilters((prev) => ({
            ...prev,
            selectedIds: [],
            mapClusterLabel: '',
        }));
    };

    const handleClearAll = () => {
        setFilters((prev) => ({
            ...prev,
            search: '',
            selectedTags: [],
            selectedIds: [],
            mapClusterLabel: '',
            startDate: null,
            endDate: null,
        }));
    };

    const handleSortChange = (e) => {
        const [sortBy, sortOrder] = e.target.value.split(':');
        setFilters((prev) => ({
            ...prev,
            sortBy: sortBy || 'title',
            sortOrder: sortOrder || 'asc',
        }));
    };

    const hasStartDate = hasValue(filters.startDate);
    const hasEndDate = hasValue(filters.endDate);
    const hasMapCluster = Boolean(filters.selectedIds && filters.selectedIds.length > 0);
    const hasActiveFilters = Boolean(
        filters.search ||
        (filters.selectedTags && filters.selectedTags.length > 0) ||
        hasMapCluster ||
        hasStartDate ||
        hasEndDate
    );

    return (
        <div className="flex flex-1 min-h-0 overflow-hidden h-full">
            <FilterSidebar filters={filters} onFilterChange={setFilters} />

            <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">
                <div className="max-w-7xl mx-auto space-y-6">
                    {statusNotice && (
                        <div
                            role="status"
                            aria-live="polite"
                            className="p-4 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-900 flex items-center justify-between gap-4"
                        >
                            <span>{statusNotice}</span>
                            <button
                                type="button"
                                onClick={() => setStatusNotice('')}
                                aria-label="Dismiss notification"
                                className="px-2.5 py-1 rounded-lg text-xs font-semibold text-emerald-800 hover:text-emerald-950 hover:bg-emerald-100 underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700"
                            >
                                Dismiss
                            </button>
                        </div>
                    )}

                    {/* Search Input Bar */}
                    <search>
                        <div className="flex flex-col md:flex-row gap-4 items-start md:items-center justify-between">
                            <div className="w-full md:w-2/3 relative">
                                <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                                    <svg aria-hidden="true" className="h-5 w-5 text-gray-400" viewBox="0 0 20 20" fill="currentColor">
                                        <path fillRule="evenodd" d="M8 4a4 4 0 100 8 4 4 0 000-8zM2 8a6 6 0 1110.89 3.476l4.817 4.817a1 1 0 01-1.414 1.414l-4.816-4.816A6 6 0 012 8z" clipRule="evenodd" />
                                    </svg>
                                </div>
                                <input
                                    type="text"
                                    aria-label="Search artifacts"
                                    placeholder="Search by name, description, collection, material, findspot, or tag..."
                                    className="w-full pl-10 pr-10 py-2.5 border border-gray-300 rounded-lg shadow-2xs bg-white text-gray-900 text-sm placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                    onChange={(e) => setFilters((prev) => ({ ...prev, search: e.target.value }))}
                                    value={filters.search}
                                />
                                {filters.search && (
                                    <button
                                        type="button"
                                        onClick={() => setFilters((prev) => ({ ...prev, search: '' }))}
                                        aria-label="Clear search text"
                                        className="absolute inset-y-0 right-1.5 my-auto inline-flex items-center justify-center min-w-6 min-h-6 rounded-full text-gray-400 hover:text-gray-700 hover:bg-gray-100 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-blue-600"
                                        title="Clear search"
                                    >
                                        <svg aria-hidden="true" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                                        </svg>
                                    </button>
                                )}
                            </div>
                        </div>
                    </search>

                    {/* Active Filter Pills Bar */}
                    {hasActiveFilters && (
                        <div className="flex flex-wrap items-center gap-2 pt-1 pb-2">
                            <span className="text-xs font-semibold text-gray-500 uppercase tracking-wider">Active:</span>

                            {filters.search && (
                                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-blue-100 text-blue-800 border border-blue-200">
                                    Search: "{filters.search}"
                                    <button
                                        type="button"
                                        aria-label="Remove search filter"
                                        onClick={() => setFilters((prev) => ({ ...prev, search: '' }))}
                                        className="inline-flex items-center justify-center min-w-6 min-h-6 -mr-1 rounded-full hover:bg-black/5 hover:text-blue-900 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-current"
                                    >
                                        &times;
                                    </button>
                                </span>
                            )}

                            {hasMapCluster && (
                                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-emerald-100 text-emerald-900 border border-emerald-200">
                                    Map Cluster: {filters.mapClusterLabel || 'Selected Area'} ({filters.selectedIds.length}{' '}
                                    {filters.selectedIds.length === 1 ? 'artifact' : 'artifacts'})
                                    <button
                                        type="button"
                                        aria-label="Remove map cluster filter"
                                        onClick={handleClearMapSelection}
                                        className="inline-flex items-center justify-center min-w-6 min-h-6 -mr-1 rounded-full hover:bg-black/5 hover:text-emerald-950 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-current"
                                    >
                                        &times;
                                    </button>
                                </span>
                            )}

                            {filters.selectedTags.map((tag) => (
                                <span
                                    key={tag}
                                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-indigo-100 text-indigo-800 border border-indigo-200"
                                >
                                    Tag: {tag}
                                    <button
                                        type="button"
                                        aria-label={`Remove tag ${tag} filter`}
                                        onClick={() => handleRemoveTag(tag)}
                                        className="inline-flex items-center justify-center min-w-6 min-h-6 -mr-1 rounded-full hover:bg-black/5 hover:text-indigo-900 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-current"
                                    >
                                        &times;
                                    </button>
                                </span>
                            ))}

                            {(hasStartDate || hasEndDate) && (
                                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-amber-100 text-amber-800 border border-amber-200">
                                    Years: {hasStartDate ? filters.startDate : 'Any'} – {hasEndDate ? filters.endDate : 'Any'}
                                    <button
                                        type="button"
                                        aria-label="Remove year range filter"
                                        onClick={() => setFilters((prev) => ({ ...prev, startDate: null, endDate: null }))}
                                        className="inline-flex items-center justify-center min-w-6 min-h-6 -mr-1 rounded-full hover:bg-black/5 hover:text-amber-900 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-current"
                                    >
                                        &times;
                                    </button>
                                </span>
                            )}

                            <button
                                type="button"
                                onClick={handleClearAll}
                                className="px-2 py-1 rounded-lg text-xs text-red-700 hover:text-red-900 hover:bg-red-50 font-medium ml-1 underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600"
                            >
                                Reset all
                            </button>
                        </div>
                    )}

                    {/* Results Section */}
                    <section>
                        <div className="flex flex-wrap justify-between items-center gap-3 mb-4">
                            <div className="flex items-center gap-3">
                                <h2 className="text-lg font-semibold text-gray-800 tabular-nums">
                                    Search Results ({artifacts ? artifacts.length : 0})
                                </h2>
                                {loading && (
                                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-700 bg-blue-50 px-2.5 py-1 rounded-full border border-blue-100">
                                        <progress aria-label="Searching catalog" className="loading-spinner loading-spinner--xs" />
                                        Searching...
                                    </span>
                                )}
                            </div>

                            <div className="flex items-center gap-2">
                                <label htmlFor="artifact-sort" className="text-sm font-medium text-gray-600">
                                    Sort by
                                </label>
                                <select
                                    id="artifact-sort"
                                    aria-label="Sort by"
                                    value={`${filters.sortBy || 'title'}:${filters.sortOrder || 'asc'}`}
                                    onChange={handleSortChange}
                                    className="px-3 py-1.5 text-sm bg-white border border-gray-300 rounded-lg text-gray-900 shadow-2xs focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                >
                                    <option value="title:asc">Title (A–Z)</option>
                                    <option value="title:desc">Title (Z–A)</option>
                                    <option value="date:asc">Date (Earliest First)</option>
                                    <option value="date:desc">Date (Latest First)</option>
                                    <option value="location:asc">Geographic Location (A–Z)</option>
                                    <option value="material:asc">Medium / Material (A–Z)</option>
                                </select>
                            </div>
                        </div>

                        {!loading && !error && (!artifacts || artifacts.length === 0) ? (
                            <div className="bg-white rounded-lg border border-gray-200 shadow-sm p-12 text-center space-y-4">
                                <svg aria-hidden="true" className="mx-auto h-12 w-12 text-gray-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M9.172 16.172a4 4 0 015.656 0M9 10h.01M15 10h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                                </svg>
                                <h3 className="text-lg font-medium text-gray-900">No artifacts found</h3>
                                <p className="text-sm text-gray-500 max-w-sm mx-auto">
                                    We couldn't find any artifacts matching your current search terms and filters.
                                </p>
                                {hasActiveFilters && (
                                    <button
                                        type="button"
                                        onClick={handleClearAll}
                                        className="inline-flex items-center px-4 py-2 text-sm font-semibold text-white bg-blue-600 rounded-lg hover:bg-blue-700 shadow-sm transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    >
                                        Clear all filters
                                    </button>
                                )}
                            </div>
                        ) : (
                            <ArtifactGrid artifacts={artifacts} loading={loading} error={error} />
                        )}
                    </section>
                </div>
            </main>
        </div>
    );
};

export default SearchPage;
