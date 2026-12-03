import { useCallback, useEffect, useId, useState } from 'react';
import { Link } from 'react-router-dom';
import ConfirmDialog from '../components/ConfirmDialog';
import { useAuth } from '../contexts/AuthContext';
import api from '../services/api';
import { evaluatePasswordPolicy, generateSecurePassword } from '../utils/passwordGenerator';

function extractErrorMessage(err, fallback) {
    const detail = err?.response?.data?.detail;
    if (Array.isArray(detail) && detail.length > 0) {
        return detail.map((item) => item?.msg || String(item)).join(' ');
    }
    if (typeof detail === 'string' && detail.trim()) {
        return detail;
    }
    return fallback;
}

const AdminUsersPage = () => {
    const { user, isSuperAdmin } = useAuth();
    const [staffUsers, setStaffUsers] = useState([]);
    const [loadingList, setLoadingList] = useState(true);

    const [username, setUsername] = useState('');
    const [email, setEmail] = useState('');
    const [role, setRole] = useState('admin');
    const [password, setPassword] = useState('');
    const [showPassword, setShowPassword] = useState(false);
    const [copied, setCopied] = useState(false);

    const [isCreating, setIsCreating] = useState(false);
    const [error, setError] = useState('');
    const [statusMessage, setStatusMessage] = useState('');

    const [userToDelete, setUserToDelete] = useState(null);
    const [isDeleting, setIsDeleting] = useState(false);

    const createHeadingId = useId();
    const directoryHeadingId = useId();
    const policyHelpId = useId();

    const loadUsers = useCallback(async () => {
        if (!isSuperAdmin) {
            setLoadingList(false);
            return;
        }
        setLoadingList(true);
        try {
            const response = await api.get('/admin/users');
            setStaffUsers(Array.isArray(response.data) ? response.data : []);
        } catch (err) {
            setError(extractErrorMessage(err, 'Failed to load administrator accounts.'));
        } finally {
            setLoadingList(false);
        }
    }, [isSuperAdmin]);

    useEffect(() => {
        loadUsers();
    }, [loadUsers]);

    const policy = evaluatePasswordPolicy(password);
    const superAdminCount = staffUsers.filter((item) => item.role === 'super_admin' || item.is_super_admin).length;

    const handleGeneratePassword = () => {
        const generated = generateSecurePassword(16);
        setPassword(generated);
        setShowPassword(true);
        setCopied(false);
        setError('');
    };

    const handleCopyPassword = async () => {
        if (!password) return;
        try {
            await navigator.clipboard?.writeText(password);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
        } catch {
            setError('Could not copy to clipboard automatically. Reveal and copy the password manually.');
        }
    };

    const handleCreateUser = async (e) => {
        e.preventDefault();
        setError('');
        setStatusMessage('');
        if (!policy.isValid) {
            setError('Password must satisfy all complexity requirements.');
            return;
        }
        setIsCreating(true);
        try {
            const response = await api.post('/admin/users', {
                username: username.trim(),
                email: email.trim(),
                password,
                role,
            });
            const created = response.data;
            await loadUsers();
            setUsername('');
            setEmail('');
            setPassword('');
            setRole('admin');
            setShowPassword(false);
            setCopied(false);
            setStatusMessage(
                `Created ${created.role === 'super_admin' ? 'Super Admin' : 'Admin'} account "${created.username}".`
            );
        } catch (err) {
            setError(extractErrorMessage(err, 'Failed to create administrator account.'));
        } finally {
            setIsCreating(false);
        }
    };

    const handleConfirmDelete = async () => {
        if (!userToDelete) return;
        setError('');
        setStatusMessage('');
        setIsDeleting(true);
        try {
            const response = await api.delete(`/admin/users/${userToDelete.id}`);
            if (response.status !== 204) {
                throw new Error('Unexpected response status when removing administrator.');
            }
            const removedUsername = userToDelete.username;
            setUserToDelete(null);
            await loadUsers();
            setStatusMessage(`Removed administrator account "${removedUsername}".`);
        } catch (err) {
            setError(extractErrorMessage(err, 'Failed to remove administrator account.'));
            setUserToDelete(null);
        } finally {
            setIsDeleting(false);
        }
    };

    if (!isSuperAdmin) {
        return (
            <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">
                <div className="max-w-2xl mx-auto">
                    <div
                        role="alert"
                        className="p-6 rounded-lg bg-red-50 border border-red-200 text-red-900 space-y-3"
                    >
                        <h1 className="text-xl font-bold">Super Admin Access Required</h1>
                        <p className="text-sm">
                            Only Super Admins can create or remove administrator accounts.
                        </p>
                        <div className="flex gap-3 pt-1">
                            <Link
                                to="/"
                                className="px-4 py-2 text-sm font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg shadow-2xs"
                            >
                                Return Home
                            </Link>
                            <Link
                                to="/login"
                                className="px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm"
                            >
                                Sign In
                            </Link>
                        </div>
                    </div>
                </div>
            </main>
        );
    }

    return (
        <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">
            <div className="max-w-4xl mx-auto space-y-6 pb-8">
                <header className="flex flex-wrap items-center justify-between gap-4">
                    <div>
                        <h1 className="text-2xl font-bold text-gray-900">Manage Administrators</h1>
                        <p className="text-sm text-gray-600">
                            Create new Admin or Super Admin accounts with strong credentials and review existing staff access.
                        </p>
                    </div>
                </header>

                {error && (
                    <div
                        role="alert"
                        className="p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-800"
                    >
                        {error}
                    </div>
                )}

                {statusMessage && (
                    <div
                        role="status"
                        aria-live="polite"
                        className="p-4 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-900"
                    >
                        {statusMessage}
                    </div>
                )}

                <section className="bg-white border border-gray-200 rounded-lg shadow-sm p-6 space-y-5">
                    <div>
                        <h2 id={createHeadingId} className="text-lg font-semibold text-gray-900">
                            Create Administrator Account
                        </h2>
                        <p className="text-sm text-gray-600">
                            Every account requires a unique username, a verified email for password recovery, and a strong password.
                        </p>
                    </div>

                    <form
                        aria-labelledby={createHeadingId}
                        className="space-y-5"
                        onSubmit={handleCreateUser}
                    >
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                            <div className="space-y-1.5">
                                <label htmlFor="new-admin-username" className="block text-sm font-medium text-gray-700">
                                    Username
                                </label>
                                <input
                                    id="new-admin-username"
                                    name="username"
                                    type="text"
                                    value={username}
                                    onChange={(e) => setUsername(e.target.value)}
                                    autoComplete="off"
                                    autoCorrect="off"
                                    autoCapitalize="none"
                                    spellCheck={false}
                                    minLength={3}
                                    maxLength={50}
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                            </div>

                            <div className="space-y-1.5">
                                <label htmlFor="new-admin-email" className="block text-sm font-medium text-gray-700">
                                    Email Address
                                </label>
                                <input
                                    id="new-admin-email"
                                    name="email"
                                    type="email"
                                    value={email}
                                    onChange={(e) => setEmail(e.target.value)}
                                    autoComplete="off"
                                    spellCheck={false}
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                            </div>
                        </div>

                        <fieldset className="space-y-2">
                            <legend className="text-sm font-medium text-gray-700">Account Role</legend>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                <label
                                    htmlFor="role-admin"
                                    className="flex items-start gap-3 p-3.5 rounded-lg border border-gray-200 bg-white hover:border-gray-300 cursor-pointer transition-colors has-[:checked]:border-blue-500 has-[:checked]:bg-blue-50/70 has-[:checked]:ring-1 has-[:checked]:ring-blue-200"
                                >
                                    <input
                                        id="role-admin"
                                        type="radio"
                                        name="role"
                                        value="admin"
                                        checked={role === 'admin'}
                                        onChange={() => setRole('admin')}
                                        className="mt-0.5 h-4 w-4 text-blue-600 accent-blue-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    />
                                    <div>
                                        <div className="text-sm font-semibold text-gray-900">Admin</div>
                                        <div className="text-xs text-gray-600">
                                            Can add, edit, delete, discover, and review catalog artifacts.
                                        </div>
                                    </div>
                                </label>

                                <label
                                    htmlFor="role-super-admin"
                                    className="flex items-start gap-3 p-3.5 rounded-lg border border-gray-200 bg-white hover:border-gray-300 cursor-pointer transition-colors has-[:checked]:border-blue-500 has-[:checked]:bg-blue-50/70 has-[:checked]:ring-1 has-[:checked]:ring-blue-200"
                                >
                                    <input
                                        id="role-super-admin"
                                        type="radio"
                                        name="role"
                                        value="super_admin"
                                        checked={role === 'super_admin'}
                                        onChange={() => setRole('super_admin')}
                                        className="mt-0.5 h-4 w-4 text-blue-600 accent-blue-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    />
                                    <div>
                                        <div className="text-sm font-semibold text-gray-900">Super Admin</div>
                                        <div className="text-xs text-gray-600">
                                            Full catalog privileges plus creating and removing admin accounts.
                                        </div>
                                    </div>
                                </label>
                            </div>
                        </fieldset>

                        <div className="space-y-2">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <label htmlFor="new-admin-password" className="block text-sm font-medium text-gray-700">
                                    Initial Password
                                </label>
                                <div className="flex flex-wrap items-center gap-2">
                                    <button
                                        type="button"
                                        onClick={handleGeneratePassword}
                                        className="px-3 py-1.5 text-xs font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    >
                                        Generate Random Password
                                    </button>
                                    <button
                                        type="button"
                                        aria-pressed={showPassword}
                                        onClick={() => setShowPassword((prev) => !prev)}
                                        className="px-3 py-1.5 text-xs font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg shadow-2xs transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    >
                                        {showPassword ? 'Hide' : 'Show'}
                                    </button>
                                    <button
                                        type="button"
                                        disabled={!password}
                                        onClick={handleCopyPassword}
                                        className="px-3 py-1.5 text-xs font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg shadow-2xs transition disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    >
                                        {copied ? 'Copied!' : 'Copy Password'}
                                    </button>
                                </div>
                            </div>

                            <input
                                id="new-admin-password"
                                name="password"
                                type={showPassword ? 'text' : 'password'}
                                value={password}
                                onChange={(e) => {
                                    setPassword(e.target.value);
                                    setCopied(false);
                                }}
                                autoComplete="new-password"
                                minLength={12}
                                maxLength={72}
                                aria-describedby={policyHelpId}
                                required
                                className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm font-mono text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                            />

                            <ul id={policyHelpId} className="grid grid-cols-2 sm:grid-cols-3 gap-1.5 pt-1 text-xs text-gray-600">
                                <li className={policy.minLength ? 'text-emerald-700 font-medium' : ''}>
                                    <span aria-hidden="true">{policy.minLength ? '✓ ' : '○ '}</span>12+ characters
                                </li>
                                <li className={policy.hasUpper ? 'text-emerald-700 font-medium' : ''}>
                                    <span aria-hidden="true">{policy.hasUpper ? '✓ ' : '○ '}</span>Uppercase letter
                                </li>
                                <li className={policy.hasLower ? 'text-emerald-700 font-medium' : ''}>
                                    <span aria-hidden="true">{policy.hasLower ? '✓ ' : '○ '}</span>Lowercase letter
                                </li>
                                <li className={policy.hasDigit ? 'text-emerald-700 font-medium' : ''}>
                                    <span aria-hidden="true">{policy.hasDigit ? '✓ ' : '○ '}</span>Number (0–9)
                                </li>
                                <li className={policy.hasSymbol ? 'text-emerald-700 font-medium' : ''}>
                                    <span aria-hidden="true">{policy.hasSymbol ? '✓ ' : '○ '}</span>Special character
                                </li>
                                <li className={policy.maxBytes ? 'text-emerald-700 font-medium' : 'text-red-700 font-medium'}>
                                    <span aria-hidden="true">{policy.maxBytes ? '✓ ' : '○ '}</span>Max 72 UTF-8 bytes
                                </li>
                            </ul>
                        </div>

                        <div className="flex justify-end pt-2 border-t border-gray-100">
                            <button
                                type="submit"
                                disabled={isCreating}
                                className="px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition active:scale-[0.98] motion-reduce:transform-none disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                            >
                                {isCreating ? 'Creating Admin...' : 'Create Admin Account'}
                            </button>
                        </div>
                    </form>
                </section>

                <section
                    aria-labelledby={directoryHeadingId}
                    className="bg-white border border-gray-200 rounded-lg shadow-sm overflow-hidden"
                >
                    <div className="px-6 py-4 border-b border-gray-200 flex items-center justify-between gap-4">
                        <h2 id={directoryHeadingId} className="text-lg font-semibold text-gray-900">
                            Staff Accounts ({staffUsers.length})
                        </h2>
                        {loadingList && (
                            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-700 bg-blue-50 px-2.5 py-1 rounded-full border border-blue-100">
                                <progress className="loading-spinner loading-spinner--xs" aria-label="Loading administrators" />
                                Loading...
                            </span>
                        )}
                    </div>

                    {!loadingList && staffUsers.length === 0 ? (
                        <div className="p-8 text-center text-sm text-gray-600">
                            No administrator accounts found.
                        </div>
                    ) : (
                        <ul className="divide-y divide-gray-200">
                            {staffUsers.map((staff) => {
                                const isSelf =
                                    (user?.id != null && staff.id === user.id) ||
                                    (user?.username && staff.username === user.username);
                                const isStaffSuperAdmin = staff.role === 'super_admin' || staff.is_super_admin;
                                const isLastSuperAdmin = isStaffSuperAdmin && superAdminCount <= 1;
                                const disableRemove = isSelf || isLastSuperAdmin;

                                return (
                                    <li
                                        key={staff.id}
                                        className="px-6 py-4 flex flex-wrap items-center justify-between gap-4"
                                    >
                                        <div className="space-y-1">
                                            <div className="flex flex-wrap items-center gap-2">
                                                <span className="text-sm font-semibold text-gray-900">
                                                    {staff.username}
                                                </span>
                                                <span
                                                    className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                                                        isStaffSuperAdmin
                                                            ? 'bg-blue-100 text-blue-800 border-blue-200'
                                                            : 'bg-slate-100 text-slate-800 border-slate-200'
                                                    }`}
                                                >
                                                    {isStaffSuperAdmin ? 'Super Admin' : 'Admin'}
                                                </span>
                                                {isSelf && (
                                                    <span className="text-xs font-medium text-gray-500">(You)</span>
                                                )}
                                            </div>
                                            <p className="text-sm text-gray-600">{staff.email}</p>
                                        </div>

                                        <button
                                            type="button"
                                            disabled={disableRemove}
                                            onClick={() => setUserToDelete(staff)}
                                            aria-label={`Remove ${staff.username}`}
                                            title={
                                                isSelf
                                                    ? 'You cannot delete your own account'
                                                    : isLastSuperAdmin
                                                      ? 'Cannot remove the last Super Admin'
                                                      : `Remove ${staff.username}`
                                            }
                                            className="px-3 py-1.5 text-xs font-medium text-red-700 bg-red-50 hover:bg-red-100 border border-red-200 rounded-lg transition active:scale-[0.98] motion-reduce:transform-none disabled:opacity-40 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600"
                                        >
                                            Remove
                                        </button>
                                    </li>
                                );
                            })}
                        </ul>
                    )}
                </section>
            </div>

            <ConfirmDialog
                isOpen={Boolean(userToDelete)}
                title="Remove Administrator Account"
                message={
                    userToDelete
                        ? `Are you sure you want to permanently remove "${userToDelete.username}" (${userToDelete.email})? They will immediately lose access to the system.`
                        : ''
                }
                confirmLabel="Remove Account"
                cancelLabel="Cancel"
                submittingLabel="Removing..."
                isSubmitting={isDeleting}
                onConfirm={handleConfirmDelete}
                onCancel={() => {
                    if (!isDeleting) setUserToDelete(null);
                }}
            />
        </main>
    );
};

export default AdminUsersPage;
