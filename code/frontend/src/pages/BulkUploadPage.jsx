import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import api from '../services/api';
import { useAuth } from '../contexts/AuthContext';
import templateUrl from '../assets/bulk_upload_template.xlsx?url';

const extractErrorMessage = (err) => {
    const status = err?.response?.status;
    if (status === 401) {
        return 'Your admin session has expired. Please sign in again.';
    }
    if (status === 403) {
        return 'Admin access is required to bulk upload artifacts.';
    }
    const detail = err?.response?.data?.detail;
    if (typeof detail === 'string' && detail.trim()) {
        return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
        const joined = detail
            .map((item) => (typeof item === 'string' ? item : item?.msg || JSON.stringify(item)))
            .filter(Boolean)
            .join('; ');
        if (joined) {
            return joined;
        }
    }
    return 'Upload failed. Please try again.';
};

const BulkUploadPage = () => {
    const navigate = useNavigate();
    const { isAdmin } = useAuth();

    const [file, setFile] = useState(null);
    const [loading, setLoading] = useState(false);
    const [report, setReport] = useState(null);
    const [error, setError] = useState('');

    useEffect(() => {
        if (!isAdmin) navigate('/login');
    }, [isAdmin, navigate]);

    const handleFileChange = (e) => {
        setFile(e.target.files?.[0] || null);
        setReport(null);
        setError('');
    };

    const send = async (dryRun) => {
        if (!file) return;
        setLoading(true);
        setError('');
        try {
            const body = new FormData();
            body.append('file', file);
            body.append('dry_run', dryRun ? 'true' : 'false');
            const res = await api.post('/objects/bulk-import', body, {
                headers: { 'Content-Type': undefined },
            });
            setReport(res.data);
        } catch (err) {
            setError(extractErrorMessage(err));
        } finally {
            setLoading(false);
        }
    };

    const hasErrors = Boolean(report && report.errors?.length > 0);
    const imported = Boolean(report && !report.dry_run && !hasErrors);
    const failed = report?.failed || [];
    const warnings = report?.warnings || [];
    const preview = report?.preview || [];
    const canConfirm = Boolean(report && report.dry_run && !hasErrors && report.objects_count > 0);

    return (
        <main className="flex-1 min-h-0 overflow-y-auto bg-gray-50">
            <div className="max-w-4xl mx-auto p-6 space-y-6">
                <div>
                    <h1 className="text-3xl font-bold text-gray-900 mb-2">Bulk Upload Artifacts</h1>
                    <p className="text-gray-600">
                        Upload an Excel (.xlsx) file based on the template: one row per object. Columns marked * are required;
                        put dates as whole years (negative for BC). Image URL may hold several links separated by semicolons.{' '}
                        <a
                            href={templateUrl}
                            download="bulk_upload_template.xlsx"
                            className="text-blue-700 font-medium underline hover:text-blue-800 rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                        >
                            Download the template
                        </a>.
                    </p>
                </div>

                {error && (
                    <div
                        role="alert"
                        className="p-4 bg-red-50 border border-red-200 text-red-800 rounded-lg text-sm font-medium"
                    >
                        {error}
                    </div>
                )}

                <div className="bg-white p-6 rounded-lg shadow-sm border border-gray-200 space-y-4">
                    <div className="space-y-2">
                        <label htmlFor="bulk-upload-file" className="block text-sm font-medium text-gray-700">
                            Excel Workbook (.xlsx)
                        </label>
                        <input
                            id="bulk-upload-file"
                            type="file"
                            accept=".xlsx"
                            onChange={handleFileChange}
                            className="block w-full text-sm text-gray-600
                                file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border file:border-blue-200
                                file:text-sm file:font-semibold file:bg-blue-50 file:text-blue-700
                                hover:file:bg-blue-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 rounded-lg"
                        />
                    </div>
                    <div className="flex flex-wrap gap-3">
                        <button
                            type="button"
                            onClick={() => send(true)}
                            disabled={!file || loading}
                            className="px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm disabled:bg-blue-300 disabled:cursor-not-allowed transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                        >
                            {loading ? 'Working...' : 'Validate & Preview'}
                        </button>
                        {canConfirm && (
                            <button
                                type="button"
                                onClick={() => send(false)}
                                disabled={loading}
                                className="px-4 py-2 text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 rounded-lg shadow-sm disabled:bg-emerald-300 disabled:cursor-not-allowed transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600"
                            >
                                Import {report.objects_count} objects
                            </button>
                        )}
                    </div>
                </div>

                {report && (
                    <div className="space-y-6">
                        <div
                            role={hasErrors ? 'alert' : 'status'}
                            className={`p-4 rounded-lg border text-sm font-medium ${
                                imported
                                    ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                                    : hasErrors
                                        ? 'bg-red-50 border-red-200 text-red-800'
                                        : 'bg-blue-50 border-blue-200 text-blue-900'
                            }`}
                        >
                            {imported
                                ? `Created ${report.created_count} of ${report.objects_count} objects.`
                                : hasErrors
                                    ? `${report.errors.length} error(s) found. Fix the spreadsheet and re-upload; nothing has been saved.`
                                    : `Ready to import: ${report.objects_count} objects, ${report.images_count} images, ${report.new_sources_count} new sources.`}
                        </div>

                        {failed.length > 0 && (
                            <div className="bg-white border border-red-200 rounded-lg shadow-sm p-4">
                                <h2 className="text-lg font-semibold text-gray-900 mb-2">Failed to create</h2>
                                <ul className="border border-gray-200 rounded-lg divide-y divide-gray-200 text-sm">
                                    {failed.map((f, idx) => (
                                        <li key={`failed-${f.row}-${f.message}-${idx}`} className="p-2.5 text-gray-800">
                                            <span className="font-mono font-semibold text-red-700">Row {f.row}</span>: {f.message}
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}

                        {hasErrors && (
                            <div className="bg-white border border-red-200 rounded-lg shadow-sm p-4">
                                <h2 className="text-lg font-semibold text-gray-900 mb-2">Errors</h2>
                                <ul className="border border-gray-200 rounded-lg divide-y divide-gray-200 text-sm">
                                    {report.errors.map((e, idx) => (
                                        <li key={`err-${e.sheet}-${e.row}-${e.message}-${idx}`} className="p-2.5 text-gray-800">
                                            <span className="font-mono font-semibold text-red-700">{e.sheet} row {e.row}</span>: {e.message}
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}

                        {warnings.length > 0 && (
                            <div className="bg-white border border-amber-200 rounded-lg shadow-sm p-4">
                                <h2 className="text-lg font-semibold text-gray-900 mb-2">Warnings</h2>
                                <ul className="border border-gray-200 rounded-lg divide-y divide-gray-200 text-sm">
                                    {warnings.map((w, idx) => (
                                        <li key={`warn-${w.sheet}-${w.row}-${w.message}-${idx}`} className="p-2.5 text-gray-800">
                                            <span className="font-mono font-semibold text-amber-800">{w.sheet} row {w.row}</span>: {w.message}
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}

                        {!imported && preview.length > 0 && (
                            <div className="bg-white border border-gray-200 rounded-lg shadow-sm p-4">
                                <h2 className="text-lg font-semibold text-gray-900 mb-3">
                                    Preview{report.objects_count > preview.length ? ` (first ${preview.length})` : ''}
                                </h2>
                                <div className="overflow-x-auto border border-gray-200 rounded-lg">
                                    <table className="min-w-full bg-white text-sm">
                                        <thead className="bg-gray-50 text-left text-gray-700">
                                            <tr>
                                                {['Row', 'Type', 'Material', 'Date', 'Years', 'Inv. #', 'Images'].map((h) => (
                                                    <th key={h} className="p-2.5 border-b border-gray-200 font-semibold">{h}</th>
                                                ))}
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-gray-200">
                                            {preview.map((o) => (
                                                <tr key={o.key}>
                                                    <td className="p-2.5">{o.key}</td>
                                                    <td className="p-2.5">{o.object_type}</td>
                                                    <td className="p-2.5">{o.material || '—'}</td>
                                                    <td className="p-2.5">{o.date_display}</td>
                                                    <td className="p-2.5">{o.date_start} to {o.date_end}</td>
                                                    <td className="p-2.5">{o.inventory_number || '—'}</td>
                                                    <td className="p-2.5">{o.image_count}</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            </div>
                        )}

                        {imported && (
                            <button
                                type="button"
                                onClick={() => navigate('/')}
                                className="px-4 py-2 text-sm font-medium text-gray-700 bg-white hover:bg-gray-100 border border-gray-300 rounded-lg shadow-2xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
                            >
                                Done
                            </button>
                        )}
                    </div>
                )}
            </div>
        </main>
    );
};

export default BulkUploadPage;
