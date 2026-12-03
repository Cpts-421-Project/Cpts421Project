import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import Layout from './components/Layout';
import SearchPage from './pages/SearchPage';
import MapPage from './pages/MapPage';
import ObjectPage from './pages/ObjectPage';
import LandingPage from './pages/LandingPage';
import LoginPage from './pages/LoginPage';
import EditObjectPage from './pages/EditObjectPage';
import ReviewPage from './pages/ReviewPage';
import DiscoveryPage from './pages/DiscoveryPage';
import AdminUsersPage from './pages/AdminUsersPage';
import { AuthProvider } from './contexts/AuthContext';
import BulkUploadPage from './pages/BulkUploadPage';

function App() {
  return (
    <Router>
      <AuthProvider>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<LandingPage />} />
            <Route path="/search" element={<SearchPage />} />
            <Route path="/map" element={<MapPage />} />
            <Route path="/objects/new" element={<EditObjectPage />} />
            <Route path="/objects/:id" element={<ObjectPage />} />
            <Route path="/objects/:id/edit" element={<EditObjectPage />} />
            <Route path="/admin/discover" element={<DiscoveryPage />} />
            <Route path="/admin/review" element={<ReviewPage />} />
            <Route path="/admin/users" element={<AdminUsersPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/objects/bulk-upload" element={<BulkUploadPage />} />
          </Route>
        </Routes>
      </AuthProvider>
    </Router>
  );
}

export default App;
