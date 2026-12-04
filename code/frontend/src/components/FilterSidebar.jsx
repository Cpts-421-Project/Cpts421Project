import { useState, useEffect } from 'react';
import { Link, useInRouterContext } from 'react-router-dom';
import useTags from '../hooks/useTags';

const hasNumericFilter = (val) => val !== null && val !== undefined && val !== '';

const FilterSidebar = ({ filters, onFilterChange }) => {
    const inRouter = useInRouterContext();
    const { tags, loading: tagsLoading, error: tagsError } = useTags();
    const [localStartDate, setLocalStartDate] = useState(filters.startDate ?? '');
    const [localEndDate, setLocalEndDate] = useState(filters.endDate ?? '');
    const [tagSearch, setTagSearch] = useState('');

    // Keep local inputs in sync when filters are reset or preset from parent (preserving 0 CE)
    useEffect(() => {
        setLocalStartDate(filters.startDate ?? '');
        setLocalEndDate(filters.endDate ?? '');
    }, [filters.startDate, filters.endDate]);

    // Handle tag selection
    const handleTagChange = (tag) => {
        const currentTags = filters.selectedTags || [];
        const newTags = currentTags.includes(tag)
            ? currentTags.filter((t) => t !== tag)
            : [...currentTags, tag];
        onFilterChange({ ...filters, selectedTags: newTags });
    };

    // Handle date changes without dropping 0 CE
    const handleDateChange = (type, value) => {
        if (type === 'startDate') setLocalStartDate(value);
        if (type === 'endDate') setLocalEndDate(value);

        const parsed = value !== '' ? parseInt(value, 10) : null;
        onFilterChange({
            ...filters,
            [type]: Number.isNaN(parsed) ? null : parsed,
        });
    };

    const isFocusPeriodActive = filters.startDate === 0 && filters.endDate === 899;

    const handleToggleFocusPeriod = () => {
        if (isFocusPeriodActive) {
            onFilterChange({ ...filters, startDate: null, endDate: null });
        } else {
            onFilterChange({ ...filters, startDate: 0, endDate: 899 });
        }
    };

    // Reset all sidebar filters
    const handleClearAll = () => {
        setLocalStartDate('');
        setLocalEndDate('');
        setTagSearch('');
        onFilterChange({
            ...filters,
            selectedTags: [],
            selectedIds: [],
            mapClusterLabel: '',
            startDate: null,
            endDate: null,
            search: '',
        });
    };

    const hasStart = hasNumericFilter(filters.startDate);
    const hasEnd = hasNumericFilter(filters.endDate);
    const hasMapSelection = Boolean(filters.selectedIds && filters.selectedIds.length > 0);
    const hasActiveFilters = Boolean(
        (filters.selectedTags && filters.selectedTags.length > 0) ||
        hasMapSelection ||
        hasStart ||
        hasEnd ||
        filters.search
    );

    const filteredTags = tags.filter((t) =>
        t.toLowerCase().includes(tagSearch.trim().toLowerCase())
    );

    return (
        <aside className="w-64 shrink-0 bg-gray-50 border-r border-gray-200 p-4 overflow-y-auto h-full hidden md:block">
            <div className="flex justify-between items-center mb-4">
                <h2 className="text-lg font-semibold text-gray-900">Filters</h2>
                {hasActiveFilters && (
                    <button
                        type="button"
                        onClick={handleClearAll}
                        className="px-2 py-1 rounded-md text-xs font-medium text-blue-700 hover:text-blue-900 hover:bg-blue-50 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                    >
                        Clear All
                    </button>
                )}
            </div>

            {hasMapSelection && (
                <div className="mb-5 p-3 rounded-lg bg-emerald-50 border border-emerald-200 space-y-2">
                    <div className="flex items-start justify-between gap-2">
                        <div>
                            <h3 className="text-xs font-semibold text-emerald-900 uppercase tracking-wide">
                                Map Selection
                            </h3>
                            <p className="text-sm font-medium text-emerald-950 mt-0.5">
                                {filters.mapClusterLabel || 'Selected Area'}
                            </p>
                            <p className="text-xs text-emerald-800">
                                {filters.selectedIds.length}{' '}
                                {filters.selectedIds.length === 1 ? 'artifact' : 'artifacts'}
                            </p>
                        </div>
                        <button
                            type="button"
                            aria-label="Clear map selection filter"
                            onClick={() =>
                                onFilterChange({
                                    ...filters,
                                    selectedIds: [],
                                    mapClusterLabel: '',
                                })
                            }
                            className="px-1.5 py-0.5 rounded text-xs font-medium text-emerald-800 hover:text-emerald-950 underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700"
                        >
                            Clear
                        </button>
                    </div>
                    {inRouter ? (
                        <Link
                            to="/map"
                            className="inline-block text-xs font-medium text-emerald-700 hover:text-emerald-900 underline rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700"
                        >
                            Back to Map
                        </Link>
                    ) : (
                        <a
                            href="/map"
                            className="inline-block text-xs font-medium text-emerald-700 hover:text-emerald-900 underline rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-700"
                        >
                            Back to Map
                        </a>
                    )}
                </div>
            )}

            {/* Date Range Section */}
            <div className="mb-6">
                <div className="flex justify-between items-center mb-2">
                    <h3 className="text-sm font-medium text-gray-700">Time Period (Year)</h3>
                    {(hasStart || hasEnd) && (
                        <button
                            type="button"
                            onClick={() => {
                                setLocalStartDate('');
                                setLocalEndDate('');
                                onFilterChange({ ...filters, startDate: null, endDate: null });
                            }}
                            className="px-1.5 py-0.5 rounded text-xs text-gray-600 hover:text-gray-900 hover:bg-gray-200/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                        >
                            Reset
                        </button>
                    )}
                </div>

                <button
                    type="button"
                    onClick={handleToggleFocusPeriod}
                    aria-pressed={isFocusPeriodActive}
                    className={`mb-2 w-full px-3 py-2 text-xs rounded-lg border transition-colors text-left inline-flex items-center gap-2 active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
                        isFocusPeriodActive
                            ? 'bg-blue-50 border-blue-500 text-blue-800 font-semibold shadow-2xs'
                            : 'bg-white border-gray-300 text-gray-700 font-medium hover:bg-gray-50 hover:border-gray-400'
                    }`}
                >
                    <span aria-hidden="true" className="w-3.5 text-center">
                        {isFocusPeriodActive ? '✓' : '○'}
                    </span>
                    <span>{isFocusPeriodActive ? '0–899 CE Focus Active' : 'Filter to 0–899 CE Focus'}</span>
                </button>

                <div className="flex flex-col gap-2">
                    <input
                        type="number"
                        aria-label="Start Year"
                        placeholder="Start Year (e.g. 0)"
                        value={localStartDate}
                        onChange={(e) => handleDateChange('startDate', e.target.value)}
                        className="px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 w-full shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                    />
                    <input
                        type="number"
                        aria-label="End Year"
                        placeholder="End Year (e.g. 899)"
                        value={localEndDate}
                        onChange={(e) => handleDateChange('endDate', e.target.value)}
                        className="px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 w-full shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                    />
                </div>
                <p className="text-[11px] text-gray-500 mt-1">
                    Primary focus: 0–899 CE (negative = BCE)
                </p>
            </div>

            {/* Tags Section */}
            <div>
                <div className="flex justify-between items-center mb-2">
                    <h3 className="text-sm font-medium text-gray-700 tabular-nums">
                        Tags {filters.selectedTags?.length > 0 && `(${filters.selectedTags.length})`}
                    </h3>
                    {filters.selectedTags?.length > 0 && (
                        <button
                            type="button"
                            onClick={() => onFilterChange({ ...filters, selectedTags: [] })}
                            className="px-1.5 py-0.5 rounded text-xs text-gray-600 hover:text-gray-900 hover:bg-gray-200/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                        >
                            Clear
                        </button>
                    )}
                </div>

                {tags.length > 6 && (
                    <input
                        type="text"
                        aria-label="Filter tags"
                        placeholder="Filter tags..."
                        value={tagSearch}
                        onChange={(e) => setTagSearch(e.target.value)}
                        className="mb-2 px-2.5 py-1.5 text-xs bg-white border border-gray-300 rounded-lg w-full text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                    />
                )}

                {tagsLoading ? (
                    <p className="text-sm text-gray-500">Loading tags...</p>
                ) : tagsError ? (
                    <p role="alert" className="text-sm text-red-600">Error loading tags.</p>
                ) : (
                    <div className="space-y-1 max-h-80 overflow-y-auto pr-0.5">
                        {filteredTags.map((tag) => (
                            <label
                                key={tag}
                                className="flex items-center gap-2.5 cursor-pointer px-2 py-1.5 rounded-md border border-transparent hover:bg-gray-100 has-[:checked]:bg-blue-50 has-[:checked]:border-blue-200 has-[:checked]:text-blue-900 has-[:checked]:font-medium transition-colors"
                            >
                                <input
                                    type="checkbox"
                                    checked={(filters.selectedTags || []).includes(tag)}
                                    onChange={() => handleTagChange(tag)}
                                    className="h-4 w-4 rounded border-gray-300 text-blue-600 accent-blue-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                />
                                <span className="text-sm truncate">{tag}</span>
                            </label>
                        ))}
                        {filteredTags.length === 0 && (
                            <p className="text-xs text-gray-400 italic">No matching tags</p>
                        )}
                    </div>
                )}
            </div>
        </aside>
    );
};

export default FilterSidebar;
