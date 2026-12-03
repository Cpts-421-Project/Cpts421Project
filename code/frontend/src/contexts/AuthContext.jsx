import { createContext, useContext, useState, useEffect } from 'react';
import api from '../services/api';

const AuthContext = createContext(null);

export const AuthProvider = ({ children }) => {
    const [user, setUser] = useState(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        const checkAuth = async () => {
            try {
                const response = await api.get('/auth/me');
                setUser(response.data);
            } catch (error) {
                setUser(null);
            } finally {
                setLoading(false);
            }
        };
        checkAuth();
    }, []);

    const login = async (username, password, honeypot = "") => {
        const response = await api.post('/auth/login', { username, password, honeypot });
        setUser({
            id: response.data.id ?? null,
            username: response.data.username || username,
            email: response.data.email || null,
            is_admin: response.data.is_admin,
            role: response.data.role || (response.data.is_admin ? 'admin' : 'viewer'),
            is_super_admin: Boolean(response.data.is_super_admin || response.data.role === 'super_admin'),
        });
        return response.data;
    };

    const logout = async () => {
        await api.post('/auth/logout');
        setUser(null);
    };

    if (loading) {
        return <div>Loading...</div>; // or a spinner
    }

    const isAdmin = Boolean(user?.is_admin || user?.role === 'admin' || user?.role === 'super_admin');
    const isSuperAdmin = Boolean(user?.role === 'super_admin' || user?.is_super_admin);

    return (
        <AuthContext.Provider value={{ user, login, logout, isAdmin, isSuperAdmin }}>
            {children}
        </AuthContext.Provider>
    );
};

export const useAuth = () => useContext(AuthContext);
