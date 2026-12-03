import { useEffect, useId, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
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

const LoginPage = () => {
    const [searchParams, setSearchParams] = useSearchParams();
    const [mode, setMode] = useState('signin'); // 'signin' | 'request-reset' | 'confirm-reset'
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [showSignInPassword, setShowSignInPassword] = useState(false);

    const [resetIdentifier, setResetIdentifier] = useState('');
    const [resetToken, setResetToken] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [showNewPassword, setShowNewPassword] = useState(false);

    const [honeypot, setHoneypot] = useState('');
    const [error, setError] = useState('');
    const [statusMessage, setStatusMessage] = useState('');
    const [isSubmitting, setIsSubmitting] = useState(false);

    const { login } = useAuth();
    const navigate = useNavigate();

    const signInHeadingId = useId();
    const requestHeadingId = useId();
    const confirmHeadingId = useId();
    const policyHelpId = useId();

    // Capture ?reset_token=... from email link and strip it from browser URL immediately
    useEffect(() => {
        const tokenFromUrl = searchParams.get('reset_token');
        if (tokenFromUrl) {
            setResetToken(tokenFromUrl.trim());
            setMode('confirm-reset');
            setError('');
            setStatusMessage('Enter a strong new password to complete your reset.');
            const nextParams = new URLSearchParams(searchParams);
            nextParams.delete('reset_token');
            setSearchParams(nextParams, { replace: true });
        }
    }, [searchParams, setSearchParams]);

    const switchMode = (nextMode) => {
        setMode(nextMode);
        setError('');
        setStatusMessage('');
        if (nextMode === 'request-reset' && username.trim() && !resetIdentifier.trim()) {
            setResetIdentifier(username.trim());
        }
    };

    const handleSignIn = async (e) => {
        e.preventDefault();
        setError('');
        setStatusMessage('');
        setIsSubmitting(true);
        try {
            await login(username, password, honeypot);
            navigate('/');
        } catch (err) {
            setError(extractErrorMessage(err, 'Failed to sign in.'));
        } finally {
            setIsSubmitting(false);
        }
    };

    const handleRequestReset = async (e) => {
        e.preventDefault();
        setError('');
        setStatusMessage('');
        setIsSubmitting(true);
        try {
            const response = await api.post('/auth/password-reset/request', {
                identifier: resetIdentifier.trim(),
                honeypot,
            });
            setMode('confirm-reset');
            setStatusMessage(
                response.data?.message ||
                    'If an administrator account matches that identifier, password reset instructions have been sent.'
            );
        } catch (err) {
            setError(extractErrorMessage(err, 'Unable to request password reset.'));
        } finally {
            setIsSubmitting(false);
        }
    };

    const policy = evaluatePasswordPolicy(newPassword);

    const handleGenerateResetPassword = () => {
        const generated = generateSecurePassword(16);
        setNewPassword(generated);
        setShowNewPassword(true);
        setError('');
    };

    const handleConfirmReset = async (e) => {
        e.preventDefault();
        setError('');
        setStatusMessage('');
        if (!policy.isValid) {
            setError('New password must satisfy all complexity requirements.');
            return;
        }
        setIsSubmitting(true);
        try {
            const response = await api.post('/auth/password-reset/confirm', {
                token: resetToken.trim(),
                new_password: newPassword,
                honeypot,
            });
            setResetToken('');
            setNewPassword('');
            setShowNewPassword(false);
            setMode('signin');
            setStatusMessage(
                response.data?.message || 'Password has been reset successfully. Please sign in with your new password.'
            );
        } catch (err) {
            setError(extractErrorMessage(err, 'Failed to reset password.'));
        } finally {
            setIsSubmitting(false);
        }
    };

    return (
        <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6 flex items-center justify-center">
            <div className="w-full max-w-md bg-white rounded-lg shadow-sm border border-gray-200 p-8 space-y-6">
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

                {mode === 'signin' && (
                    <>
                        <div className="space-y-1 text-center">
                            <h1 id={signInHeadingId} className="text-2xl font-bold text-gray-900">
                                Admin Sign In
                            </h1>
                            <p className="text-sm text-gray-600">
                                Sign in with your administrator credentials.
                            </p>
                        </div>

                        <form
                            aria-labelledby={signInHeadingId}
                            className="space-y-4"
                            onSubmit={handleSignIn}
                        >
                            {/* Anti-bot honeypot field (hidden from legitimate users) */}
                            <div style={{ display: 'none' }} aria-hidden="true">
                                <label htmlFor="website">Website</label>
                                <input
                                    id="website"
                                    type="text"
                                    name="website"
                                    tabIndex={-1}
                                    autoComplete="off"
                                    value={honeypot}
                                    onChange={(e) => setHoneypot(e.target.value)}
                                />
                            </div>

                            <div className="space-y-1.5">
                                <label htmlFor="login-username" className="block text-sm font-medium text-gray-700">
                                    Username or Email
                                </label>
                                <input
                                    id="login-username"
                                    name="username"
                                    type="text"
                                    value={username}
                                    onChange={(e) => setUsername(e.target.value)}
                                    autoComplete="username"
                                    autoCorrect="off"
                                    autoCapitalize="none"
                                    spellCheck={false}
                                    enterKeyHint="next"
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                            </div>

                            <div className="space-y-1.5">
                                <div className="flex items-center justify-between">
                                    <label htmlFor="login-password" className="block text-sm font-medium text-gray-700">
                                        Password
                                    </label>
                                    <button
                                        type="button"
                                        aria-pressed={showSignInPassword}
                                        onClick={() => setShowSignInPassword((prev) => !prev)}
                                        className="text-xs font-medium text-blue-700 hover:text-blue-900 px-1.5 py-0.5 rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                    >
                                        {showSignInPassword ? 'Hide' : 'Show'} password
                                    </button>
                                </div>
                                <input
                                    id="login-password"
                                    name="password"
                                    type={showSignInPassword ? 'text' : 'password'}
                                    value={password}
                                    onChange={(e) => setPassword(e.target.value)}
                                    autoComplete="current-password"
                                    enterKeyHint="done"
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                            </div>

                            <button
                                type="submit"
                                disabled={isSubmitting}
                                className="w-full px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition active:scale-[0.98] motion-reduce:transform-none disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                            >
                                {isSubmitting ? 'Signing in...' : 'Sign In'}
                            </button>

                            <div className="pt-2 border-t border-gray-100 flex items-center justify-between gap-3">
                                <span className="text-xs text-gray-500">Forgot your credentials?</span>
                                <button
                                    type="button"
                                    onClick={() => switchMode('request-reset')}
                                    className="px-3 py-1.5 text-xs font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg transition active:scale-[0.98] motion-reduce:transform-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                >
                                    Reset Password
                                </button>
                            </div>
                        </form>
                    </>
                )}

                {mode === 'request-reset' && (
                    <>
                        <div className="space-y-1 text-center">
                            <h1 id={requestHeadingId} className="text-2xl font-bold text-gray-900">
                                Reset Password
                            </h1>
                            <p className="text-sm text-gray-600">
                                Enter your admin username or email. A single-use verification link (valid for 15 minutes) will be sent to your registered email address.
                            </p>
                        </div>

                        <form
                            aria-labelledby={requestHeadingId}
                            className="space-y-4"
                            onSubmit={handleRequestReset}
                        >
                            <div style={{ display: 'none' }} aria-hidden="true">
                                <label htmlFor="reset-website">Website</label>
                                <input
                                    id="reset-website"
                                    type="text"
                                    name="website"
                                    tabIndex={-1}
                                    autoComplete="off"
                                    value={honeypot}
                                    onChange={(e) => setHoneypot(e.target.value)}
                                />
                            </div>

                            <div className="space-y-1.5">
                                <label htmlFor="reset-identifier" className="block text-sm font-medium text-gray-700">
                                    Username or Email
                                </label>
                                <input
                                    id="reset-identifier"
                                    name="identifier"
                                    type="text"
                                    value={resetIdentifier}
                                    onChange={(e) => setResetIdentifier(e.target.value)}
                                    autoComplete="username"
                                    autoCorrect="off"
                                    autoCapitalize="none"
                                    spellCheck={false}
                                    enterKeyHint="done"
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                            </div>

                            <button
                                type="submit"
                                disabled={isSubmitting}
                                className="w-full px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition active:scale-[0.98] motion-reduce:transform-none disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                            >
                                {isSubmitting ? 'Sending Reset Email...' : 'Send Reset Email'}
                            </button>

                            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-gray-100">
                                <button
                                    type="button"
                                    onClick={() => switchMode('confirm-reset')}
                                    className="px-3 py-1.5 text-xs font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                >
                                    Enter a reset token
                                </button>
                                <button
                                    type="button"
                                    onClick={() => switchMode('signin')}
                                    className="px-3 py-1.5 text-xs font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg shadow-2xs transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                >
                                    Back to Sign In
                                </button>
                            </div>
                        </form>
                    </>
                )}

                {mode === 'confirm-reset' && (
                    <>
                        <div className="space-y-1 text-center">
                            <h1 id={confirmHeadingId} className="text-2xl font-bold text-gray-900">
                                Set New Password
                            </h1>
                            <p className="text-sm text-gray-600">
                                Paste the one-time token from your email and choose a strong new password.
                            </p>
                        </div>

                        <form
                            aria-labelledby={confirmHeadingId}
                            className="space-y-4"
                            onSubmit={handleConfirmReset}
                        >
                            <div style={{ display: 'none' }} aria-hidden="true">
                                <label htmlFor="confirm-website">Website</label>
                                <input
                                    id="confirm-website"
                                    type="text"
                                    name="website"
                                    tabIndex={-1}
                                    autoComplete="off"
                                    value={honeypot}
                                    onChange={(e) => setHoneypot(e.target.value)}
                                />
                            </div>

                            <div className="space-y-1.5">
                                <label htmlFor="reset-token" className="block text-sm font-medium text-gray-700">
                                    One-Time Reset Token
                                </label>
                                <input
                                    id="reset-token"
                                    name="token"
                                    type="text"
                                    value={resetToken}
                                    onChange={(e) => setResetToken(e.target.value)}
                                    autoComplete="one-time-code"
                                    autoCorrect="off"
                                    autoCapitalize="none"
                                    spellCheck={false}
                                    enterKeyHint="next"
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm font-mono text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                            </div>

                            <div className="space-y-1.5">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <label htmlFor="reset-new-password" className="block text-sm font-medium text-gray-700">
                                        New Password
                                    </label>
                                    <div className="flex items-center gap-2">
                                        <button
                                            type="button"
                                            onClick={handleGenerateResetPassword}
                                            className="px-2.5 py-1 text-xs font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                        >
                                            Generate Random Password
                                        </button>
                                        <button
                                            type="button"
                                            aria-pressed={showNewPassword}
                                            onClick={() => setShowNewPassword((prev) => !prev)}
                                            className="px-2 py-1 text-xs font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                        >
                                            {showNewPassword ? 'Hide' : 'Show'}
                                        </button>
                                    </div>
                                </div>
                                <input
                                    id="reset-new-password"
                                    name="new_password"
                                    type={showNewPassword ? 'text' : 'password'}
                                    value={newPassword}
                                    onChange={(e) => setNewPassword(e.target.value)}
                                    autoComplete="new-password"
                                    minLength={12}
                                    maxLength={72}
                                    enterKeyHint="done"
                                    aria-describedby={policyHelpId}
                                    required
                                    className="w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600"
                                />
                                <ul id={policyHelpId} className="grid grid-cols-2 gap-1 pt-1 text-xs text-gray-600">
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

                            <button
                                type="submit"
                                disabled={isSubmitting}
                                className="w-full px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm transition active:scale-[0.98] motion-reduce:transform-none disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                            >
                                {isSubmitting ? 'Updating Password...' : 'Update Password'}
                            </button>

                            <div className="flex justify-end pt-2 border-t border-gray-100">
                                <button
                                    type="button"
                                    onClick={() => switchMode('signin')}
                                    className="px-3 py-1.5 text-xs font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg shadow-2xs transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                                >
                                    Back to Sign In
                                </button>
                            </div>
                        </form>
                    </>
                )}
            </div>
        </main>
    );
};

export default LoginPage;
