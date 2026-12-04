import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

const CONTACT_EMAIL = 'hallie.meredith@wsu.edu';

const navLinkClass = ({ isActive }) =>
    `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
        isActive
            ? 'bg-blue-50 text-blue-700 font-semibold ring-1 ring-inset ring-blue-200'
            : 'text-gray-600 font-medium hover:text-gray-900 hover:bg-gray-100'
    }`;

const Layout = () => {
    const { user, isAdmin, isSuperAdmin, logout } = useAuth();

    return (
        <div className="flex h-screen flex-col">
            <header className="shrink-0 bg-white border-b border-gray-200 z-10 shadow-sm">
                <div className="px-6 py-2.5 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
                    <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
                        <h1 className="text-xl font-bold text-gray-900 tracking-tight whitespace-nowrap shrink-0">
                            Academic Artifact Database
                        </h1>
                        <nav aria-label="Primary" className="flex flex-wrap items-center gap-1.5">
                            <NavLink to="/" end className={navLinkClass}>Home</NavLink>
                            <NavLink to="/search" className={navLinkClass}>Data Gallery</NavLink>
                            <NavLink to="/map" className={navLinkClass}>Map View</NavLink>
                        </nav>
                    </div>
                    <div className="flex flex-wrap items-center gap-3 ml-auto">
                        <a
                            href={`mailto:${CONTACT_EMAIL}`}
                            aria-label={`Contact ${CONTACT_EMAIL}`}
                            className="whitespace-nowrap inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 shadow-2xs transition-colors active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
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
                            <span>Contact</span>
                        </a>
                        {user ? (
                            <div className="flex items-center gap-3">
                                <span className="text-sm font-medium text-gray-700 whitespace-nowrap">
                                    Hi, {user.username}
                                </span>
                                {isAdmin && (
                                    <span
                                        className={`whitespace-nowrap inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                                            isSuperAdmin
                                                ? 'bg-blue-50 text-blue-700 border-blue-200'
                                                : 'bg-slate-100 text-slate-700 border-slate-200'
                                        }`}
                                    >
                                        {isSuperAdmin ? 'Super Admin' : 'Admin'}
                                    </span>
                                )}
                                <button
                                    type="button"
                                    onClick={logout}
                                    className="whitespace-nowrap px-3 py-1.5 rounded-lg text-sm font-medium text-red-700 bg-red-50 hover:bg-red-100 border border-red-200 transition-colors active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600"
                                >
                                    Logout
                                </button>
                            </div>
                        ) : (
                            <NavLink to="/login" className={navLinkClass}>Admin Login</NavLink>
                        )}
                    </div>
                </div>
                {isAdmin && (
                    <div className="bg-slate-50 border-t border-gray-200 px-6 py-1.5">
                        <nav aria-label="Admin" className="flex flex-wrap items-center gap-1.5">
                            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 pr-3 mr-1 border-r border-gray-200 select-none whitespace-nowrap">
                                Admin
                            </span>
                            <NavLink to="/objects/new" end className={navLinkClass}>+ Add Artifact</NavLink>
                            <NavLink to="/objects/bulk-upload" end className={navLinkClass}>+ Bulk Add Artifacts</NavLink>
                            <NavLink to="/admin/discover" className={navLinkClass}>Discover Artifacts</NavLink>
                            <NavLink to="/admin/review" className={navLinkClass}>Review Queue</NavLink>
                            {isSuperAdmin && (
                                <NavLink to="/admin/users" className={navLinkClass}>Manage Admins</NavLink>
                            )}
                        </nav>
                    </div>
                )}
            </header>

            <div className="flex flex-1 min-h-0 overflow-hidden">
                <Outlet />
            </div>

            {/* Invisible honeypot trap link to detect and ban aggressive scrapers/crawlers */}
            <a
                href="/api/bot-trap"
                rel="nofollow"
                style={{ position: 'absolute', left: '-9999px', top: '-9999px', width: '1px', height: '1px', overflow: 'hidden' }}
                aria-hidden="true"
                tabIndex={-1}
            >
                System Status Diagnostic
            </a>
        </div>
    );
};

export default Layout;
