import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import api from '../services/api';

const CONTACT_EMAIL = 'hallie.meredith@wsu.edu';

const CREATORS = [
    {
        name: 'Asaf Kedar',
        badge: 'Creator',
        role: 'Software Engineering & Full-Stack Architecture',
        affiliation: 'Washington State University',
        contributions: [
            'Full-stack architecture, database & cloud deployment',
            'Public gallery, search, filtering & interactive map',
            'Museum discovery, artifact review & admin management',
            'Security hardening, authentication & image storage',
        ],
    },
    {
        name: 'Keagen Chapman',
        badge: 'Creator',
        role: 'Software Engineering & Data Pipeline',
        affiliation: 'Washington State University',
        contributions: [
            'Bulk artifact upload workflow',
            'Excel spreadsheet import & upload template',
        ],
    },
    {
        name: 'Dr. Hallie Meredith',
        badge: 'Project Sponsor',
        role: 'Principal Investigator — Seeing Ancient Work',
        affiliation: 'Washington State University',
        contributions: [
            'Project sponsorship & research vision',
            'Artifact curation standards & metadata guidance',
        ],
    },
];

const SUMMARY_METRICS = [
    { key: 'artifacts', label: 'Artifacts', description: 'Cataloged & published works' },
    { key: 'museums', label: 'Museums', description: 'Contributing collections' },
    { key: 'locations', label: 'Locations', description: 'Recorded findspots' },
    { key: 'materials', label: 'Materials', description: 'Distinct media represented' },
];

const formatCount = (value) => {
    if (typeof value !== 'number' || Number.isNaN(value) || value < 0) {
        return '—';
    }
    return value.toLocaleString();
};

const LandingPage = () => {
    const [summary, setSummary] = useState(null);
    const [loadingSummary, setLoadingSummary] = useState(true);
    const [summaryError, setSummaryError] = useState(null);

    useEffect(() => {
        let cancelled = false;

        const fetchSummary = async () => {
            try {
                setLoadingSummary(true);
                setSummaryError(null);
                const response = await api.get('/objects/summary');
                if (cancelled) return;
                if (!response || response.status === 204 || !response.data) {
                    setSummary(null);
                    return;
                }
                setSummary(response.data);
            } catch {
                if (cancelled) return;
                setSummaryError('Live collection totals are temporarily unavailable.');
            } finally {
                if (!cancelled) {
                    setLoadingSummary(false);
                }
            }
        };

        fetchSummary();
        return () => {
            cancelled = true;
        };
    }, []);

    return (
        <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50">
            {/* Hero Section */}
            <section className="bg-white border-b border-gray-200">
                <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-16 sm:py-24 text-center">
                    <h1 className="text-4xl font-extrabold text-gray-900 tracking-tight sm:text-5xl md:text-6xl">
                        Seeing Ancient Work
                    </h1>
                    <p className="mt-5 max-w-2xl mx-auto text-base text-gray-600 sm:text-lg md:text-xl leading-relaxed">
                        A curated digital catalog of ancient artifacts depicting craft, trade, and everyday labor.
                        Browse surviving works by material, era, and findspot, or explore their geographic distribution on the map.
                    </p>
                    <div className="mt-8 max-w-md mx-auto flex flex-col sm:flex-row sm:justify-center gap-3">
                        <Link
                            to="/search"
                            className="w-full sm:w-auto flex items-center justify-center px-8 py-3 text-base font-semibold rounded-lg text-white bg-blue-600 hover:bg-blue-700 shadow-sm transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 md:py-3.5 md:px-9"
                        >
                            Explore Collection
                        </Link>
                        <Link
                            to="/map"
                            className="w-full sm:w-auto flex items-center justify-center px-8 py-3 border border-gray-300 text-base font-medium rounded-lg text-gray-800 bg-white hover:bg-gray-50 shadow-2xs transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 md:py-3.5 md:px-9"
                        >
                            View Map
                        </Link>
                    </div>
                </div>
            </section>

            {/* Running Totals / Collection Summary */}
            <section aria-labelledby="collection-summary-heading" className="py-12 bg-gray-50">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
                    <div className="text-center">
                        <h2
                            id="collection-summary-heading"
                            className="text-xs text-blue-600 font-semibold tracking-wider uppercase"
                        >
                            Collection at a Glance
                        </h2>
                        <p className="mt-2 text-2xl leading-8 font-bold tracking-tight text-gray-900 sm:text-3xl">
                            Running Totals
                        </p>
                    </div>

                    {summaryError && (
                        <div
                            role="alert"
                            className="mt-6 max-w-xl mx-auto rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 text-center"
                        >
                            {summaryError}
                        </div>
                    )}

                    <dl
                        aria-busy={loadingSummary}
                        className="mt-8 grid grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-6"
                    >
                        {SUMMARY_METRICS.map((metric) => {
                            const value = summary ? summary[metric.key] : null;
                            return (
                                <div
                                    key={metric.key}
                                    className="bg-white rounded-lg border border-gray-200 p-6 shadow-sm text-center"
                                >
                                    <dd className="text-3xl sm:text-4xl font-bold text-gray-900 tabular-nums">
                                        {loadingSummary ? '—' : formatCount(value)}
                                    </dd>
                                    <dt className="mt-2 text-sm font-semibold text-blue-700 uppercase tracking-wide">
                                        {metric.label}
                                    </dt>
                                    <dd className="mt-1 text-xs text-gray-500">{metric.description}</dd>
                                </div>
                            );
                        })}
                    </dl>
                </div>
            </section>

            {/* Creators Section */}
            <section className="py-12 bg-gray-50 border-t border-gray-200">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
                    <div className="lg:text-center">
                        <h2 id="creators-heading" className="text-xs text-blue-600 font-semibold tracking-wider uppercase">
                            Creators
                        </h2>
                        <p className="mt-2 text-2xl leading-8 font-bold tracking-tight text-gray-900 sm:text-3xl">
                            Project Team &amp; Sponsorship
                        </p>
                        <p className="mt-3 max-w-2xl text-base sm:text-lg text-gray-600 lg:mx-auto">
                            Built at Washington State University for the Seeing Ancient Work digital research initiative.
                        </p>
                    </div>

                    <ul
                        role="list"
                        aria-labelledby="creators-heading"
                        className="mt-10 grid grid-cols-1 sm:grid-cols-3 gap-6 items-start"
                    >
                        {CREATORS.map((member) => (
                            <li
                                key={member.name}
                                className="bg-white rounded-lg border border-gray-200 p-6 shadow-sm flex flex-col justify-between"
                            >
                                <div>
                                    <span className="inline-block px-2.5 py-0.5 text-xs font-medium bg-blue-50 text-blue-700 rounded-full border border-blue-100">
                                        {member.badge}
                                    </span>
                                    <h3 className="mt-3 text-base font-semibold text-gray-900">{member.name}</h3>
                                    <p className="mt-1 text-sm text-gray-600 leading-relaxed">{member.role}</p>
                                </div>
                                <p className="mt-4 text-xs font-medium text-gray-500">{member.affiliation}</p>
                                <details className="contributor-details mt-4 pt-3 border-t border-gray-100">
                                    <summary className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700 hover:text-blue-800 cursor-pointer select-none rounded-md py-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600">
                                        <svg
                                            aria-hidden="true"
                                            viewBox="0 0 20 20"
                                            fill="currentColor"
                                            className="contributor-chevron w-4 h-4 shrink-0"
                                        >
                                            <path
                                                fillRule="evenodd"
                                                d="M5.22 8.22a.75.75 0 0 1 1.06 0L10 11.94l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 9.28a.75.75 0 0 1 0-1.06Z"
                                                clipRule="evenodd"
                                            />
                                        </svg>
                                        <span>
                                            Contributions<span className="sr-only"> for {member.name}</span>
                                        </span>
                                    </summary>
                                    <div className="pt-2.5">
                                        <ul className="list-disc pl-4 space-y-1.5 text-sm text-gray-600 leading-relaxed">
                                            {member.contributions.map((item) => (
                                                <li key={item}>{item}</li>
                                            ))}
                                        </ul>
                                    </div>
                                </details>
                            </li>
                        ))}
                    </ul>
                </div>
            </section>

            {/* Contact Section */}
            <footer className="bg-white border-t border-gray-200">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 flex flex-col sm:flex-row items-center justify-between gap-4 text-center sm:text-left">
                    <div>
                        <h2 className="text-lg font-semibold text-gray-900">Questions or Research Inquiries?</h2>
                        <p className="mt-1 text-sm text-gray-600">
                            Reach out regarding artifact records, citations, or academic collaboration at{' '}
                            <span className="font-medium text-gray-900">{CONTACT_EMAIL}</span>.
                        </p>
                    </div>
                    <a
                        href={`mailto:${CONTACT_EMAIL}`}
                        className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg text-sm font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 shadow-2xs transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                    >
                        <svg
                            aria-hidden="true"
                            viewBox="0 0 20 20"
                            fill="currentColor"
                            className="w-4 h-4 shrink-0"
                        >
                            <path d="M3 4a2 2 0 0 0-2 2v1.161l8.441 4.221a1.25 1.25 0 0 0 1.118 0L19 7.162V6a2 2 0 0 0-2-2H3Z" />
                            <path d="m19 8.839-7.77 3.885a2.75 2.75 0 0 1-2.46 0L1 8.839V14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8.839Z" />
                        </svg>
                        <span>Contact {CONTACT_EMAIL}</span>
                    </a>
                </div>
            </footer>
        </main>
    );
};

export default LandingPage;
