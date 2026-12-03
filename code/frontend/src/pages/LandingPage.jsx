import { Link } from 'react-router-dom';

const CONTACT_EMAIL = 'hallie.meredith@wsu.edu';

const CREATORS = [
    {
        name: 'Asaf Kedar',
        badge: 'Creator',
        role: 'Software Engineering & Full-Stack Architecture',
        affiliation: 'Washington State University',
    },
    {
        name: 'Keagen Chapman',
        badge: 'Creator',
        role: 'Software Engineering & Data Pipeline',
        affiliation: 'Washington State University',
    },
    {
        name: 'Dr. Hallie Meredith',
        badge: 'Project Sponsor',
        role: 'Principal Investigator — Seeing Ancient Work',
        affiliation: 'Washington State University',
    },
];

const LandingPage = () => {
    return (
        <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50">
            {/* Hero Section */}
            <div className="bg-white border-b border-gray-200">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-24 text-center">
                    <h1 className="text-4xl font-extrabold text-gray-900 tracking-tight sm:text-5xl md:text-6xl">
                        <span className="block">Explore the Past</span>
                        <span className="block text-blue-600">Academic Artifact Database</span>
                    </h1>
                    <p className="mt-3 max-w-md mx-auto text-base text-gray-500 sm:text-lg md:mt-5 md:text-xl md:max-w-3xl">
                        Discover and analyze historical artifacts with our comprehensive database.
                        Visualize distributions on maps, filter by timelines, and explore detailed records.
                    </p>
                    <div className="mt-6 max-w-md mx-auto flex flex-col sm:flex-row sm:justify-center gap-3 md:mt-8">
                        <Link
                            to="/search"
                            className="w-full sm:w-auto flex items-center justify-center px-8 py-3 text-base font-semibold rounded-lg text-white bg-blue-600 hover:bg-blue-700 shadow-sm transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 md:py-4 md:text-lg md:px-10"
                        >
                            Get Started
                        </Link>
                        <Link
                            to="/map"
                            className="w-full sm:w-auto flex items-center justify-center px-8 py-3 border border-gray-300 text-base font-medium rounded-lg text-gray-800 bg-white hover:bg-gray-50 shadow-2xs transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 md:py-4 md:text-lg md:px-10"
                        >
                            View Map
                        </Link>
                    </div>
                    <p className="mt-6 text-xs sm:text-sm text-gray-500">
                        Created by <span className="font-medium text-gray-800">Asaf Kedar</span> &amp;{' '}
                        <span className="font-medium text-gray-800">Keagen Chapman</span>
                        <span aria-hidden="true" className="mx-2 text-gray-300">·</span>
                        Sponsored by <span className="font-medium text-gray-800">Dr. Hallie Meredith</span> (WSU)
                    </p>
                </div>
            </div>

            {/* Features Section */}
            <div className="py-12 bg-gray-50">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
                    <div className="lg:text-center">
                        <h2 className="text-xs text-blue-600 font-semibold tracking-wider uppercase">Features</h2>
                        <p className="mt-2 text-2xl leading-8 font-bold tracking-tight text-gray-900 sm:text-3xl">
                            A better way to research
                        </p>
                        <p className="mt-3 max-w-2xl text-base sm:text-lg text-gray-600 lg:mx-auto">
                            Powerful tools for exploring, analyzing, and citing historical artifacts from major world museums.
                        </p>
                    </div>

                    <dl className="mt-10 grid grid-cols-1 md:grid-cols-2 gap-6">
                        {[
                            {
                                name: 'Advanced Search',
                                description: 'Filter artifacts by material, date range, and tags. Our fuzzy date system handles imprecise historical dating like "c. 350–400 AD" with precision.',
                            },
                            {
                                name: 'Interactive Maps',
                                description: 'Visualize artifact findspots on a global interactive map. Click any marker to explore the full record of discoveries from that region.',
                            },
                            {
                                name: 'Detailed Records',
                                description: 'Each artifact includes high-resolution imagery, dimensions, provenance data, and full Chicago-style bibliographic citations.',
                            },
                            {
                                name: 'Multi-Source Database',
                                description: 'Aggregates artifacts from the Metropolitan Museum of Art and the British Museum, with images permanently cached for reliable access.',
                            },
                        ].map((feature) => (
                            <div key={feature.name} className="bg-white rounded-lg border border-gray-200 p-6 shadow-sm">
                                <dt className="text-base font-semibold text-gray-900">{feature.name}</dt>
                                <dd className="mt-2 text-sm text-gray-600 leading-relaxed">{feature.description}</dd>
                            </div>
                        ))}
                    </dl>
                </div>
            </div>

            {/* Creators Section */}
            <div className="py-12 bg-gray-50 border-t border-gray-200">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
                    <div className="lg:text-center">
                        <h2 className="text-xs text-blue-600 font-semibold tracking-wider uppercase">Creators</h2>
                        <p className="mt-2 text-2xl leading-8 font-bold tracking-tight text-gray-900 sm:text-3xl">
                            Project Team &amp; Sponsorship
                        </p>
                        <p className="mt-3 max-w-2xl text-base sm:text-lg text-gray-600 lg:mx-auto">
                            Built at Washington State University for the Seeing Ancient Work digital research initiative.
                        </p>
                    </div>

                    <ul role="list" className="mt-10 grid grid-cols-1 sm:grid-cols-3 gap-6">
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
                            </li>
                        ))}
                    </ul>
                </div>
            </div>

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
