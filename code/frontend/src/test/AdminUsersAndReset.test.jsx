/**
 * Frontend unit & integration tests for passwordGenerator utility,
 * LoginPage email password reset flow, and AdminUsersPage Super Admin management.
 * Covers Normal, Edge, and Extraordinary cases following AAA pattern.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import LoginPage from '../pages/LoginPage';
import AdminUsersPage from '../pages/AdminUsersPage';
import api from '../services/api';
import { evaluatePasswordPolicy, generateSecurePassword } from '../utils/passwordGenerator';

const mockLogin = vi.fn();
const mockUseAuth = vi.fn();

vi.mock('../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
        delete: vi.fn(),
    },
}));

vi.mock('../contexts/AuthContext', () => ({
    useAuth: () => mockUseAuth(),
}));

beforeEach(() => {
    vi.clearAllMocks();
    mockUseAuth.mockReturnValue({
        user: { id: 1, username: 'superOwner', role: 'super_admin', is_admin: true, is_super_admin: true },
        login: mockLogin,
        isAdmin: true,
        isSuperAdmin: true,
    });

    if (typeof HTMLDialogElement !== 'undefined') {
        HTMLDialogElement.prototype.showModal = vi.fn(function showModalMock() {
            this.setAttribute('open', '');
        });
        HTMLDialogElement.prototype.close = vi.fn(function closeMock() {
            this.removeAttribute('open');
            this.dispatchEvent(new Event('close'));
        });
    }
});

describe('passwordGenerator & evaluatePasswordPolicy', () => {
    it('normal_generates16CharPasswordSatisfyingAllComplexityRules', () => {
        // Act
        const pw = generateSecurePassword();
        const policy = evaluatePasswordPolicy(pw);

        // Assert
        expect(pw).toHaveLength(16);
        expect(policy.isValid).toBe(true);
        expect(policy.hasUpper).toBe(true);
        expect(policy.hasLower).toBe(true);
        expect(policy.hasDigit).toBe(true);
        expect(policy.hasSymbol).toBe(true);
    });

    it('edge_supportsMin12AndMax64LengthBoundaries', () => {
        // Act & Assert
        expect(evaluatePasswordPolicy(generateSecurePassword(12)).isValid).toBe(true);
        expect(evaluatePasswordPolicy(generateSecurePassword(64)).isValid).toBe(true);
        expect(evaluatePasswordPolicy('A1!a'.repeat(19)).maxBytes).toBe(false);
    });

    it('extraordinary_invalidLengthsThrowRangeError', () => {
        // Act & Assert
        expect(() => generateSecurePassword(11)).toThrow(RangeError);
        expect(() => generateSecurePassword(65)).toThrow(RangeError);
        expect(() => generateSecurePassword(16.5)).toThrow(RangeError);
    });
});

describe('LoginPage password reset flow', () => {
    it('normal_switchesToResetRequestSubmitsAndConfirmsNewPassword', async () => {
        // Arrange
        api.post
            .mockResolvedValueOnce({
                data: { message: 'If an administrator account matches that identifier, password reset instructions have been sent.' },
            })
            .mockResolvedValueOnce({
                data: { message: 'Password has been reset successfully. Please sign in with your new password.' },
            });

        render(
            <MemoryRouter initialEntries={['/login']}>
                <Routes>
                    <Route path="/login" element={<LoginPage />} />
                </Routes>
            </MemoryRouter>
        );

        // Act: open Reset Password view
        fireEvent.click(screen.getByRole('button', { name: 'Reset Password' }));
        fireEvent.change(screen.getByLabelText('Username or Email'), { target: { value: 'editor@example.org' } });
        fireEvent.click(screen.getByRole('button', { name: 'Send Reset Email' }));

        // Assert: advances to confirm-reset view with status banner
        expect(await screen.findByRole('heading', { name: 'Set New Password' })).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent(/reset instructions have been sent/i);

        // Act: fill token & generate strong password then submit
        fireEvent.change(screen.getByLabelText('One-Time Reset Token'), {
            target: { value: 'valid-reset-token-123456' },
        });
        fireEvent.click(screen.getByRole('button', { name: 'Generate Random Password' }));
        fireEvent.click(screen.getByRole('button', { name: 'Update Password' }));

        // Assert: returns to sign-in view with confirmation
        expect(await screen.findByRole('heading', { name: 'Admin Sign In' })).toBeInTheDocument();
        expect(api.post).toHaveBeenNthCalledWith(1, '/auth/password-reset/request', {
            identifier: 'editor@example.org',
            honeypot: '',
        });
        expect(api.post).toHaveBeenNthCalledWith(
            2,
            '/auth/password-reset/confirm',
            expect.objectContaining({
                token: 'valid-reset-token-123456',
                honeypot: '',
            })
        );
    });

    it('edge_prefillsResetTokenFromQueryStringAndOpensConfirmView', async () => {
        // Arrange & Act
        render(
            <MemoryRouter initialEntries={['/login?reset_token=email_link_token_987654321']}>
                <Routes>
                    <Route path="/login" element={<LoginPage />} />
                </Routes>
            </MemoryRouter>
        );

        // Assert
        expect(await screen.findByRole('heading', { name: 'Set New Password' })).toBeInTheDocument();
        expect(screen.getByLabelText('One-Time Reset Token')).toHaveValue('email_link_token_987654321');
    });

    it('extraordinary_displaysRoleAlertOnRateLimitOrServiceError', async () => {
        // Arrange
        api.post.mockRejectedValueOnce({
            response: { status: 429, data: { detail: 'Too many password reset requests from this IP.' } },
        });

        render(
            <MemoryRouter initialEntries={['/login']}>
                <Routes>
                    <Route path="/login" element={<LoginPage />} />
                </Routes>
            </MemoryRouter>
        );

        // Act
        fireEvent.click(screen.getByRole('button', { name: 'Reset Password' }));
        fireEvent.change(screen.getByLabelText('Username or Email'), { target: { value: 'superOwner' } });
        fireEvent.click(screen.getByRole('button', { name: 'Send Reset Email' }));

        // Assert
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent(/too many password reset requests/i);
    });
});

describe('AdminUsersPage Super Admin management', () => {
    it('normal_loadsStaffGeneratesRandomPasswordCreatesAndDeletesAdminViaDialog', async () => {
        // Arrange
        api.get
            .mockResolvedValueOnce({
                data: [
                    { id: 1, username: 'superOwner', email: 'super@example.org', role: 'super_admin', is_admin: true, is_super_admin: true },
                ],
            })
            .mockResolvedValueOnce({
                data: [
                    { id: 1, username: 'superOwner', email: 'super@example.org', role: 'super_admin', is_admin: true, is_super_admin: true },
                    { id: 2, username: 'newAdmin', email: 'newadmin@example.org', role: 'admin', is_admin: true, is_super_admin: false },
                ],
            })
            .mockResolvedValueOnce({
                data: [
                    { id: 1, username: 'superOwner', email: 'super@example.org', role: 'super_admin', is_admin: true, is_super_admin: true },
                ],
            });

        api.post.mockResolvedValueOnce({
            status: 201,
            data: { id: 2, username: 'newAdmin', email: 'newadmin@example.org', role: 'admin', is_admin: true, is_super_admin: false },
        });
        api.delete.mockResolvedValueOnce({ status: 204 });

        render(
            <MemoryRouter>
                <AdminUsersPage />
            </MemoryRouter>
        );

        expect(await screen.findByText('superOwner')).toBeInTheDocument();

        // Act: fill username, email, and click Generate Random Password
        fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'newAdmin' } });
        fireEvent.change(screen.getByLabelText('Email Address'), { target: { value: 'newadmin@example.org' } });
        fireEvent.click(screen.getByRole('button', { name: 'Generate Random Password' }));

        const pwInput = screen.getByLabelText('Initial Password');
        expect(pwInput).toHaveAttribute('type', 'text');
        expect(evaluatePasswordPolicy(pwInput.value).isValid).toBe(true);

        fireEvent.click(screen.getByRole('button', { name: 'Create Admin Account' }));

        // Assert: POST + awaited refetch displays newAdmin
        expect(await screen.findByText('newAdmin')).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent(/created admin account "newadmin"/i);

        // Act: delete newAdmin through ConfirmDialog
        expect(screen.getByRole('button', { name: 'Remove superOwner' })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: 'Remove newAdmin' }));
        expect(screen.getByRole('heading', { name: 'Remove Administrator Account' })).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Remove Account' }));

        // Assert: HTTP 204 delete + awaited refetch removes newAdmin
        await waitFor(() => {
            expect(api.delete).toHaveBeenCalledWith('/admin/users/2');
        });
        await waitFor(() => {
            expect(screen.queryByText('newAdmin')).not.toBeInTheDocument();
        });
    });

    it('extraordinary_blocksNonSuperAdminWithAlert', () => {
        // Arrange
        mockUseAuth.mockReturnValue({
            user: { id: 2, username: 'catalogEditor', role: 'admin', is_admin: true, is_super_admin: false },
            login: mockLogin,
            isAdmin: true,
            isSuperAdmin: false,
        });

        // Act
        render(
            <MemoryRouter>
                <AdminUsersPage />
            </MemoryRouter>
        );

        // Assert
        expect(screen.getByRole('alert')).toHaveTextContent(/super admin access required/i);
        expect(api.get).not.toHaveBeenCalled();
    });
});
