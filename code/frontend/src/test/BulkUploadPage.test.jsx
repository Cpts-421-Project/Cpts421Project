/**
 * Frontend unit & integration tests for BulkUploadPage.
 * Covers Normal, Edge, and Extraordinary cases following AAA pattern.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import BulkUploadPage from '../pages/BulkUploadPage';
import api from '../services/api';

const mockNavigate = vi.fn();
const authState = { isAdmin: true };

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('../services/api', () => ({
  default: {
    post: vi.fn(),
  },
}));

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => authState,
}));

function renderPage() {
  return render(
    <MemoryRouter>
      <BulkUploadPage />
    </MemoryRouter>,
  );
}

describe('BulkUploadPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authState.isAdmin = true;
  });

  // ── Normal Cases ──
  it('normal_rendersScrollableMainAccessibleLabelTemplateLinkAndCompletesDryRunAndImport', async () => {
    // Arrange
    api.post
      .mockResolvedValueOnce({
        status: 200,
        data: {
          dry_run: true,
          objects_count: 1,
          images_count: 2,
          new_sources_count: 1,
          errors: [],
          warnings: [],
          preview: [
            {
              key: 2,
              object_type: 'Glass Beaker',
              material: 'Glass',
              date_display: '1st century CE',
              date_start: 1,
              date_end: 100,
              inventory_number: 'MET-99',
              image_count: 2,
            },
          ],
          created_ids: [],
          failed: [],
          created_count: 0,
        },
      })
      .mockResolvedValueOnce({
        status: 200,
        data: {
          dry_run: false,
          objects_count: 1,
          images_count: 2,
          new_sources_count: 1,
          errors: [],
          warnings: [],
          preview: [],
          created_ids: [42],
          failed: [],
          created_count: 1,
        },
      });

    const { container } = renderPage();
    const main = container.querySelector('main');
    expect(main).not.toBeNull();
    expect(main.className).toContain('flex-1');
    expect(main.className).toContain('min-h-0');
    expect(main.className).toContain('overflow-y-auto');

    const templateLink = screen.getByRole('link', { name: /Download the template/i });
    expect(templateLink.getAttribute('download')).toBe('bulk_upload_template.xlsx');

    const fileInput = screen.getByLabelText(/Excel Workbook/i);
    const file = new File(['dummy'], 'catalog.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });

    // Act: select file & validate dry run
    fireEvent.change(fileInput, { target: { files: [file] } });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Preview/i }));

    // Assert dry-run preview & emerald confirm button
    const statusBanner = await screen.findByRole('status');
    expect(statusBanner.textContent).toContain('Ready to import: 1 objects, 2 images, 1 new sources.');
    expect(screen.getByText('Glass Beaker')).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: /Import 1 objects/i });
    expect(confirmBtn.className).toContain('bg-emerald-600');
    expect(api.post).toHaveBeenCalledWith(
      '/objects/bulk-import',
      expect.any(FormData),
      expect.objectContaining({ headers: { 'Content-Type': undefined } }),
    );

    // Act: confirm real import
    fireEvent.click(confirmBtn);

    // Assert post-import success banner and Done button
    await waitFor(() => {
      expect(screen.getByRole('status').textContent).toContain('Created 1 of 1 objects.');
    });
    expect(screen.getByRole('button', { name: /^Done$/i })).toBeInTheDocument();
  });

  // ── Edge Cases ──
  it('edge_rendersErrorsWarningsFailedRowsAndClearsStaleReportOnFileChange', async () => {
    // Arrange
    api.post.mockResolvedValueOnce({
      status: 200,
      data: {
        dry_run: true,
        objects_count: 1,
        images_count: 0,
        new_sources_count: 0,
        errors: [{ sheet: 'Artifacts', row: 2, message: 'Object Type is required.' }],
        warnings: [{ sheet: 'Artifacts', row: 2, message: 'No Image URL; object will have no images.' }],
        preview: [],
        created_ids: [],
        failed: [{ row: 3, message: 'Could not download image into storage' }],
        created_count: 0,
      },
    });
    renderPage();
    const fileInput = screen.getByLabelText(/Excel Workbook/i);
    const file1 = new File(['a'], 'first.xlsx');
    const file2 = new File(['b'], 'second.xlsx');

    // Act
    fireEvent.change(fileInput, { target: { files: [file1] } });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Preview/i }));

    // Assert errors, warnings, failed rows shown and confirm button hidden
    expect(await screen.findByRole('alert')).toHaveTextContent('1 error(s) found');
    expect(screen.getByText(/Object Type is required/i)).toBeInTheDocument();
    expect(screen.getByText(/No Image URL/i)).toBeInTheDocument();
    expect(screen.getByText(/Could not download image/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Import/i })).toBeNull();

    // Act: select new file -> clears stale report
    fireEvent.change(fileInput, { target: { files: [file2] } });

    // Assert
    expect(screen.queryByText(/Object Type is required/i)).toBeNull();
  });

  it('edge_nonAdminUser_redirectsToLogin', async () => {
    // Arrange
    authState.isAdmin = false;

    // Act
    renderPage();

    // Assert
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/login');
    });
  });

  // ── Extraordinary Cases ──
  it('extraordinary_handles422ArrayDetail401SessionExpiryAndNetworkErrorsSafely', async () => {
    // Arrange
    renderPage();
    const fileInput = screen.getByLabelText(/Excel Workbook/i);
    fireEvent.change(fileInput, { target: { files: [new File(['x'], 'bad.xlsx')] } });

    // Case 1: FastAPI 422 array detail (must not crash React)
    api.post.mockRejectedValueOnce({
      response: {
        status: 422,
        data: { detail: [{ msg: 'Field required' }, { msg: 'Invalid form value' }] },
      },
    });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Preview/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Field required; Invalid form value');

    // Case 2: 401 session expired
    api.post.mockRejectedValueOnce({ response: { status: 401, data: {} } });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Preview/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Your admin session has expired');

    // Case 3: Network error fallback
    api.post.mockRejectedValueOnce(new Error('Network Error'));
    fireEvent.click(screen.getByRole('button', { name: /Validate & Preview/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Upload failed. Please try again.');
  });
});
