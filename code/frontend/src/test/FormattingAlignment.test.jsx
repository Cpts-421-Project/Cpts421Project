/**
 * Frontend unit & integration tests verifying Formatting Bible alignment:
 * active NavLink 3-cue marking, Discovery 3-cue candidate selection without opacity dimming,
 * ObjectPage thumbnail aria-pressed, FilterSidebar toggle aria-pressed, and programmatic labels.
 * Covers Normal, Edge, and Extraordinary cases following AAA pattern.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import Layout from '../components/Layout';
import LandingPage from '../pages/LandingPage';
import FilterSidebar from '../components/FilterSidebar';
import DiscoveryPage from '../pages/DiscoveryPage';
import ObjectPage from '../pages/ObjectPage';
import EditObjectPage from '../pages/EditObjectPage';
import LoginPage from '../pages/LoginPage';
import api from '../services/api';

const authState = {
  user: { username: 'curator' },
  isAdmin: true,
  isSuperAdmin: false,
  login: vi.fn(),
  logout: vi.fn(),
};

vi.mock('../services/api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => authState,
}));

const originalFetch = globalThis.fetch;

beforeEach(() => {
  vi.clearAllMocks();
  api.get.mockResolvedValue({
    status: 200,
    data: { artifacts: 61, museums: 3, locations: 18, materials: 12 },
  });
  globalThis.fetch = vi.fn().mockResolvedValue(new Response('', { status: 404 }));
  authState.user = { username: 'curator' };
  authState.isAdmin = true;
  authState.isSuperAdmin = false;
  authState.login = vi.fn();
  authState.logout = vi.fn();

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

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe('Layout Navigation & Active Route Marking', () => {
  it('normal_marksActivePublicAndAdminRoutesWithAriaCurrentAndThreeCueClasses', () => {
    // Arrange & Act: Render super admin on /admin/discover
    authState.isSuperAdmin = true;
    render(
      <MemoryRouter initialEntries={['/admin/discover']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<div>Home View</div>} />
            <Route path="/search" element={<div>Gallery View</div>} />
            <Route path="/map" element={<div>Map View</div>} />
            <Route path="/objects/new" element={<div>New Object</div>} />
            <Route path="/objects/bulk-upload" element={<div>Bulk Upload</div>} />
            <Route path="/admin/discover" element={<div>Discovery View</div>} />
            <Route path="/admin/review" element={<div>Review View</div>} />
            <Route path="/admin/users" element={<div>Users View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    // Assert: Two distinct navigation landmarks (Primary + Admin sub-bar)
    const primaryNav = screen.getByRole('navigation', { name: 'Primary' });
    const adminNav = screen.getByRole('navigation', { name: 'Admin' });
    expect(within(primaryNav).getByRole('link', { name: 'Home' })).toBeInTheDocument();
    expect(within(primaryNav).getByRole('link', { name: 'Data Gallery' })).toBeInTheDocument();
    expect(within(primaryNav).getByRole('link', { name: 'Map View' })).toBeInTheDocument();
    expect(within(primaryNav).queryByRole('link', { name: 'Discover Artifacts' })).not.toBeInTheDocument();

    expect(within(adminNav).getByRole('link', { name: '+ Add Artifact' })).toBeInTheDocument();
    expect(within(adminNav).getByRole('link', { name: '+ Bulk Add Artifacts' })).toBeInTheDocument();
    expect(within(adminNav).getByRole('link', { name: 'Discover Artifacts' })).toBeInTheDocument();
    expect(within(adminNav).getByRole('link', { name: 'Review Queue' })).toBeInTheDocument();
    expect(within(adminNav).getByRole('link', { name: 'Manage Admins' })).toBeInTheDocument();

    const discoverLink = screen.getByRole('link', { name: 'Discover Artifacts' });
    const galleryLink = screen.getByRole('link', { name: 'Data Gallery' });
    const homeLink = screen.getByRole('link', { name: 'Home' });

    expect(discoverLink).toHaveAttribute('aria-current', 'page');
    expect(discoverLink).toHaveClass('bg-blue-50', 'text-blue-700', 'font-semibold', 'whitespace-nowrap');
    expect(galleryLink).not.toHaveAttribute('aria-current');
    expect(homeLink).not.toHaveAttribute('aria-current');
  });

  it('edge_objectDetailRouteDoesNotFalseMatchAddArtifactAndRoleScopesAdminSubBar', () => {
    // Arrange 1: Standard admin (isSuperAdmin=false) on /objects/61 sees Admin bar without Manage Admins
    const { unmount } = render(
      <MemoryRouter initialEntries={['/objects/61']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/objects/new" element={<div>New Object</div>} />
            <Route path="/objects/:id" element={<div>Object Detail</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    const adminNav = screen.getByRole('navigation', { name: 'Admin' });
    expect(within(adminNav).getByRole('link', { name: '+ Add Artifact' })).not.toHaveAttribute('aria-current');
    expect(within(adminNav).queryByRole('link', { name: 'Manage Admins' })).not.toBeInTheDocument();
    unmount();

    // Arrange 2: Guest on /login omits Admin sub-bar completely and marks Admin Login active
    authState.user = null;
    authState.isAdmin = false;

    render(
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/login" element={<div>Login View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    expect(screen.queryByRole('navigation', { name: 'Admin' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Review Queue' })).not.toBeInTheDocument();
    const loginLink = screen.getByRole('link', { name: 'Admin Login' });
    expect(loginLink).toHaveAttribute('aria-current', 'page');
    expect(loginLink).toHaveClass('bg-blue-50', 'text-blue-700', 'whitespace-nowrap');
  });

  it('extraordinary_navLinksStaySingleLineLogoutWorksAndHoneypotRemainsIsolated', () => {
    // Arrange
    authState.isSuperAdmin = true;
    render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<div>Home</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    // Assert: All nav links prevent mid-label wrapping
    for (const nav of screen.getAllByRole('navigation')) {
      for (const link of within(nav).getAllByRole('link')) {
        expect(link).toHaveClass('whitespace-nowrap');
      }
    }

    // Act
    fireEvent.click(screen.getByRole('button', { name: 'Logout' }));

    // Assert
    expect(authState.logout).toHaveBeenCalledTimes(1);
    const trap = document.querySelector('a[href="/api/bot-trap"]');
    expect(trap).not.toBeNull();
    expect(trap).toHaveAttribute('aria-hidden', 'true');
    expect(trap).toHaveAttribute('tabindex', '-1');
  });
});

describe('DiscoveryPage 3-Cue Selection & Segmented Filter', () => {
  it('normal_rendersSelectedBadgeWithoutDimmingUnselectedCardsAndGroupsConfidenceFilter', async () => {
    // Arrange
    api.get.mockImplementation((url) => {
      if (url === '/admin/discovery/museums') {
        return Promise.resolve({
          data: [
            {
              id: 'met',
              name: 'The Metropolitan Museum of Art',
              description: 'Met Open Access API',
              default_keywords: ['potter'],
              default_date_start: 0,
              default_date_end: 899,
              default_limit: 10,
            },
          ],
        });
      }
      return Promise.resolve({ data: [] });
    });

    api.post.mockResolvedValueOnce({
      data: {
        candidates: [
          {
            museum_id: 'met',
            museum_name: 'The Metropolitan Museum of Art',
            source_record_id: '1001',
            object_type: 'Attic Potter Cup',
            present_location: 'The Met, New York',
            date_display: '500 BCE',
            worker_relevance_score: 90,
            worker_confidence: 'high',
            images: [],
            filled_fields_count: 8,
          },
          {
            museum_id: 'met',
            museum_name: 'The Metropolitan Museum of Art',
            source_record_id: '1002',
            object_type: 'Roman Glass Jar',
            present_location: 'The Met, New York',
            date_display: '200 CE',
            worker_relevance_score: 40,
            worker_confidence: 'medium',
            images: [],
            filled_fields_count: 6,
          },
        ],
        total_new: 2,
        total_duplicates_skipped: 0,
        museum_reports: [],
      },
    });

    render(
      <MemoryRouter>
        <DiscoveryPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('The Metropolitan Museum of Art')).toBeInTheDocument();
    });

    // Act: Run search
    fireEvent.click(screen.getByRole('button', { name: /Discover New Artifacts/i }));
    await waitFor(() => {
      expect(screen.getByText('Attic Potter Cup')).toBeInTheDocument();
    });

    // Assert: Confidence switcher is a semantic role="group"
    const group = screen.getByRole('group', { name: 'Filter candidates by worker confidence' });
    expect(group).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /All Results \(2\)/i })).toHaveAttribute('aria-pressed', 'true');

    // Both selected cards initially show the Selected pill and border-blue-500
    expect(screen.getAllByText('Selected')).toHaveLength(2);
    const secondCheckbox = screen.getByLabelText('Select Roman Glass Jar');
    const secondArticle = secondCheckbox.closest('article');
    expect(secondArticle).toHaveClass('border-blue-500');

    // Act 2: Deselect second candidate -> Selected badge drops to 1 and card does NOT use opacity-85
    fireEvent.click(secondCheckbox);
    expect(screen.getAllByText('Selected')).toHaveLength(1);
    expect(secondArticle).not.toHaveClass('opacity-85');
    expect(secondArticle).toHaveClass('bg-white', 'border-gray-200');
  });
});

describe('ObjectPage Thumbnail & FilterSidebar Toggle States', () => {
  it('normal_switchesThumbnailAriaPressedOnObjectPageAndUpdatesFocusToggleInSidebar', async () => {
    // Arrange 1: ObjectPage with 2 images
    api.get.mockResolvedValueOnce({
      data: {
        id: 12,
        object_type: 'Gold-glass Medallion',
        present_location: 'Vatican Museums',
        date_display: '4th century CE',
        images: [
          { id: 1, db_identifier: '12.1', image_type: 'Photo', view_type: 'Front', file_url: '/api/images/12_1.jpg' },
          { id: 2, db_identifier: '12.2', image_type: 'Drawing', view_type: 'Detail', file_url: '/api/images/12_2.jpg' },
        ],
        tags: [],
        bibliography: [],
      },
    });

    render(
      <MemoryRouter initialEntries={['/objects/12']}>
        <Routes>
          <Route path="/objects/:id" element={<ObjectPage />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Gold-glass Medallion', level: 1 })).toBeInTheDocument();
    });

    const thumb1 = screen.getByRole('button', { name: /12\.1/i });
    const thumb2 = screen.getByRole('button', { name: /12\.2/i });
    expect(thumb1).toHaveAttribute('aria-pressed', 'true');
    expect(thumb2).toHaveAttribute('aria-pressed', 'false');

    // Act 1: Switch active thumbnail
    fireEvent.click(thumb2);
    expect(thumb1).toHaveAttribute('aria-pressed', 'false');
    expect(thumb2).toHaveAttribute('aria-pressed', 'true');

    // Arrange 2: FilterSidebar 0-899 CE toggle
    api.get.mockResolvedValueOnce({ data: ['Glass'] });
    const onFilterChange = vi.fn();
    render(
      <MemoryRouter>
        <FilterSidebar
          filters={{ search: '', selectedTags: [], startDate: 0, endDate: 899 }}
          onFilterChange={onFilterChange}
        />
      </MemoryRouter>
    );

    const activePresetBtn = screen.getByRole('button', { name: /0–899 CE Focus Active/i });
    expect(activePresetBtn).toHaveAttribute('aria-pressed', 'true');
    expect(activePresetBtn).toHaveClass('bg-blue-50', 'border-blue-500', 'text-blue-800');
    expect(await screen.findByText('Glass')).toBeInTheDocument();
  });
});

describe('EditObjectPage & LoginPage Labels, 0 CE & Alerts', () => {
  it('normal_bindsAllEditObjectFormFieldsByLabelPreservesZeroYearAndSubmitsUpdate', async () => {
    // Arrange
    api.get.mockResolvedValueOnce({
      data: {
        id: 7,
        object_type: 'Roman Lamp',
        inventory_number: 'RL-7',
        present_location: 'British Museum',
        material: 'Terracotta',
        findspot: 'Rome',
        date_display: '1st century CE',
        date_start: 0,
        date_end: 99,
        description: 'Molded clay lamp',
        unit: 'cm',
        inscription_present: true,
        images: [],
      },
    });
    api.put.mockResolvedValueOnce({ data: { id: 7 } });

    render(
      <MemoryRouter initialEntries={['/objects/7/edit']}>
        <Routes>
          <Route path="/objects/:id/edit" element={<EditObjectPage />} />
          <Route path="/objects/:id" element={<div>Saved Object View</div>} />
        </Routes>
      </MemoryRouter>
    );

    // Assert programmatic label binding & 0 CE preservation
    const typeInput = await screen.findByLabelText('Object Type *');
    expect(typeInput).toHaveValue('Roman Lamp');
    expect(screen.getByLabelText('Material')).toHaveValue('Terracotta');
    expect(screen.getByLabelText('Start Year *')).toHaveValue(0);
    expect(screen.getByLabelText('End Year *')).toHaveValue(99);
    expect(screen.getByLabelText('Inscription Present?')).toHaveValue('true');

    // Act: Edit and submit
    fireEvent.change(typeInput, { target: { value: 'Roman Terracotta Lamp' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save Artifact' }));

    await waitFor(() => {
      expect(api.put).toHaveBeenCalledWith(
        '/objects/7',
        expect.objectContaining({
          object_type: 'Roman Terracotta Lamp',
          date_start: 0,
          date_end: 99,
          inscription_present: true,
        })
      );
    });
    expect(await screen.findByText('Saved Object View')).toBeInTheDocument();
  });

  it('extraordinary_surfacesApiErrorsInRoleAlertOnEditObjectAndLoginPages', async () => {
    // Arrange 1: EditObjectPage fetch error
    api.get.mockRejectedValueOnce(new Error('Network error'));
    const { unmount } = render(
      <MemoryRouter initialEntries={['/objects/999/edit']}>
        <Routes>
          <Route path="/objects/:id/edit" element={<EditObjectPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to fetch object details');
    unmount();

    // Arrange 2: LoginPage failed login
    authState.login.mockRejectedValueOnce({
      response: { data: { detail: 'Invalid credentials' } },
    });

    render(
      <MemoryRouter initialEntries={['/login']}>
        <LoginPage />
      </MemoryRouter>
    );

    fireEvent.change(screen.getByLabelText('Username or Email'), { target: { value: 'admin' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'wrong' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid credentials');
  });
});

describe('Contact Email Button (Layout & LandingPage)', () => {
  it('LayoutAndLandingPage_onHomeRoute_renderMailtoContactButtonsWithMatchingAccessibleNames', async () => {
    // Arrange & Act
    render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<LandingPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    // Assert
    const contactLinks = screen.getAllByRole('link', { name: 'Contact hallie.meredith@wsu.edu' });
    expect(contactLinks).toHaveLength(2);
    for (const link of contactLinks) {
      expect(link).toHaveAttribute('href', 'mailto:hallie.meredith@wsu.edu');
      expect(link).toHaveClass('rounded-lg', 'bg-blue-50', 'text-blue-700');
      const icon = link.querySelector('svg');
      expect(icon).not.toBeNull();
      expect(icon).toHaveAttribute('aria-hidden', 'true');
    }
    expect(screen.getByText('hallie.meredith@wsu.edu')).toBeInTheDocument();
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));
  });

  it('Layout_acrossGuestLoginAndAdminRoutes_preservesNativeLinkSemanticsWithoutAriaCurrentOrRoleButton', () => {
    // Arrange 1: Guest at /login
    authState.user = null;
    authState.isAdmin = false;

    const { unmount } = render(
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/login" element={<div>Login View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    const guestContactLink = screen.getByRole('link', { name: 'Contact hallie.meredith@wsu.edu' });
    expect(guestContactLink).toHaveAttribute('href', 'mailto:hallie.meredith@wsu.edu');
    expect(guestContactLink).not.toHaveAttribute('aria-current');
    expect(guestContactLink).not.toHaveAttribute('role', 'button');
    expect(guestContactLink.getAttribute('aria-label').startsWith(guestContactLink.textContent.trim())).toBe(true);
    unmount();

    // Arrange 2: Admin at /admin/discover
    authState.user = { username: 'curator' };
    authState.isAdmin = true;

    render(
      <MemoryRouter initialEntries={['/admin/discover']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/admin/discover" element={<div>Discovery View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    const adminContactLink = screen.getByRole('link', { name: 'Contact hallie.meredith@wsu.edu' });
    expect(adminContactLink).toHaveAttribute('href', 'mailto:hallie.meredith@wsu.edu');
    expect(adminContactLink).not.toHaveAttribute('aria-current');
    expect(adminContactLink).not.toHaveAttribute('role', 'button');
  });

  it('Layout_withEmptyUsernameOnZeroIdRoute_keepsContactLinkFocusableWithoutTargetBlankAndIsolatesHoneypot', () => {
    // Arrange
    authState.user = { username: '' };
    authState.isAdmin = false;

    // Act
    render(
      <MemoryRouter initialEntries={['/objects/0']}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/objects/:id" element={<div>Object Zero</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    // Assert
    const contactLink = screen.getByRole('link', { name: 'Contact hallie.meredith@wsu.edu' });
    expect(contactLink).not.toHaveAttribute('target');
    expect(contactLink).not.toHaveAttribute('tabindex', '-1');
    expect(contactLink).not.toHaveAttribute('aria-hidden');

    const trap = document.querySelector('a[href="/api/bot-trap"]');
    expect(trap).not.toBeNull();
    expect(trap).toHaveAttribute('aria-hidden', 'true');
    expect(trap).toHaveAttribute('tabindex', '-1');
  });
});

describe('LandingPage Seeing Ancient Work & Running Totals', () => {
  it('LandingPage_onRender_displaysSeeingAncientWorkTitleAndRunningTotals', async () => {
    // Arrange
    api.get.mockResolvedValueOnce({
      status: 200,
      data: { artifacts: 1240, museums: 5, locations: 42, materials: 14 },
    });

    // Act
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );

    // Assert
    expect(screen.getByRole('heading', { name: 'Seeing Ancient Work', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Explore Collection' })).toHaveAttribute('href', '/search');
    expect(screen.getByRole('link', { name: 'View Map' })).toHaveAttribute('href', '/map');

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/objects/summary');
      expect(screen.getByText('1,240')).toBeInTheDocument();
    });
    expect(screen.getByText('5')).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.getByText('14')).toBeInTheDocument();
    expect(screen.getByText('Artifacts')).toBeInTheDocument();
    expect(screen.getByText('Museums')).toBeInTheDocument();
    expect(screen.getByText('Locations')).toBeInTheDocument();
    expect(screen.getByText('Materials')).toBeInTheDocument();
  });

  it('LandingPage_on204Response_rendersPlaceholderDashesWithoutError', async () => {
    // Arrange
    api.get.mockResolvedValueOnce({ status: 204, data: null });

    // Act
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );

    // Assert
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/objects/summary');
    });
    expect(screen.getAllByText('—')).toHaveLength(4);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('LandingPage_onSummaryFetchError_surfacesRoleAlertWithoutCrashing', async () => {
    // Arrange
    api.get.mockRejectedValueOnce(new Error('Network error'));

    // Act
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );

    // Assert
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Live collection totals are temporarily unavailable.');
  });
});

describe('LandingPage Creators Section', () => {
  it('LandingPage_onRender_displaysCreatorsAndProjectSponsorInSemanticList', async () => {
    // Arrange & Act
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );

    // Assert
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));
    expect(screen.getByRole('heading', { name: 'Creators', level: 2 })).toBeInTheDocument();
    const creatorsList = screen.getByRole('list', { name: 'Creators' });
    expect(creatorsList).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Asaf Kedar', level: 3 })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Keagen Chapman', level: 3 })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Dr. Hallie Meredith', level: 3 })).toBeInTheDocument();
    expect(screen.getAllByText('Creator')).toHaveLength(2);
    expect(screen.getByText('Project Sponsor')).toBeInTheDocument();
  });

  it('LandingPage_headingHierarchy_preservesSingleH1AndSequentialH2H3Levels', async () => {
    // Arrange & Act
    const { container } = render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );

    // Assert: Single <h1> and no skipped heading levels (no <h4>/<h5>/<h6> without <h3>)
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));
    const headings = Array.from(container.querySelectorAll('h1, h2, h3, h4, h5, h6'));
    const levels = headings.map((h) => Number(h.tagName.slice(1)));
    expect(levels.filter((lvl) => lvl === 1)).toHaveLength(1);
    for (let i = 1; i < levels.length; i += 1) {
      expect(levels[i] - levels[i - 1]).toBeLessThanOrEqual(1);
    }
  });

  it('LandingPage_scrollContainer_remainsBlockMainWithoutFlexColClipping', async () => {
    // Arrange & Act
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );

    // Assert: INV-UI-03 block scroll container check
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));
    const main = screen.getByRole('main');
    expect(main).toHaveClass('flex-1', 'min-h-0', 'overflow-y-auto');
    expect(main).not.toHaveClass('flex-col');
  });

  it('LandingPage_contributorDisclosures_normal_startClosedAndRevealHighLevelContributionsOnClick', async () => {
    // Arrange
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));

    const asafSummary = screen.getByText((_, el) => el?.tagName === 'SUMMARY' && el.textContent === 'Contributions for Asaf Kedar');
    const keagenSummary = screen.getByText((_, el) => el?.tagName === 'SUMMARY' && el.textContent === 'Contributions for Keagen Chapman');
    const hallieSummary = screen.getByText((_, el) => el?.tagName === 'SUMMARY' && el.textContent === 'Contributions for Dr. Hallie Meredith');

    const asafDetails = asafSummary.closest('details');
    const keagenDetails = keagenSummary.closest('details');
    const hallieDetails = hallieSummary.closest('details');

    expect(asafDetails).not.toHaveAttribute('open');
    expect(keagenDetails).not.toHaveAttribute('open');
    expect(hallieDetails).not.toHaveAttribute('open');

    for (const summary of [asafSummary, keagenSummary, hallieSummary]) {
      const arrow = summary.querySelector('svg');
      expect(arrow).not.toBeNull();
      expect(arrow).toHaveAttribute('aria-hidden', 'true');
    }

    // Act
    fireEvent.click(asafSummary);
    fireEvent.click(keagenSummary);

    // Assert
    expect(asafDetails).toHaveAttribute('open');
    expect(keagenDetails).toHaveAttribute('open');
    expect(hallieDetails).not.toHaveAttribute('open');

    const asafItems = within(within(asafDetails).getByRole('list')).getAllByRole('listitem');
    expect(asafItems).toHaveLength(4);
    expect(within(asafDetails).getByText(/Full-stack architecture/i)).toBeVisible();
    expect(within(asafDetails).getByText(/Public gallery, search/i)).toBeVisible();
    expect(within(asafDetails).getByText(/Museum discovery, artifact review/i)).toBeVisible();
    expect(within(asafDetails).getByText(/Security hardening/i)).toBeVisible();
    expect(within(asafDetails).queryByText(/bulk/i)).not.toBeInTheDocument();

    const keagenItems = within(within(keagenDetails).getByRole('list')).getAllByRole('listitem');
    expect(keagenItems).toHaveLength(2);
    expect(within(keagenDetails).getByText(/Bulk artifact upload workflow/i)).toBeVisible();
    expect(within(keagenDetails).getByText(/Excel spreadsheet import/i)).toBeVisible();
  });

  it('LandingPage_contributorDisclosures_edge_toggleIndependentlyWithoutHeadingsInSummary', async () => {
    // Arrange
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));

    const summaries = document.querySelectorAll('.contributor-details > summary');
    expect(summaries).toHaveLength(3);
    for (const summary of summaries) {
      expect(summary.querySelector('h1, h2, h3, h4, h5, h6')).toBeNull();
      expect(summary.closest('details')).not.toHaveAttribute('name');
    }

    const keagenSummary = screen.getByText((_, el) => el?.tagName === 'SUMMARY' && el.textContent === 'Contributions for Keagen Chapman');
    const asafSummary = screen.getByText((_, el) => el?.tagName === 'SUMMARY' && el.textContent === 'Contributions for Asaf Kedar');
    const keagenDetails = keagenSummary.closest('details');
    const asafDetails = asafSummary.closest('details');

    // Act: Open and close Keagen without affecting Asaf
    fireEvent.click(keagenSummary);
    expect(keagenDetails).toHaveAttribute('open');
    expect(asafDetails).not.toHaveAttribute('open');

    fireEvent.click(keagenSummary);

    // Assert
    expect(keagenDetails).not.toHaveAttribute('open');
    expect(asafDetails).not.toHaveAttribute('open');
  });

  it('LandingPage_contributorDisclosures_extraordinary_openingAllThreePreservesCreatorsListAndShowsAllItems', async () => {
    // Arrange
    render(
      <MemoryRouter>
        <LandingPage />
      </MemoryRouter>
    );
    await waitFor(() => expect(api.get).toHaveBeenCalledWith('/objects/summary'));

    const summaries = Array.from(document.querySelectorAll('.contributor-details > summary'));

    // Act: Open all three disclosures simultaneously
    for (const summary of summaries) {
      fireEvent.click(summary);
    }

    // Assert: Outer Creators list keeps unique accessible name and all 3 contribution lists render visibly (4 + 2 + 2)
    expect(screen.getByRole('list', { name: 'Creators' })).toBeInTheDocument();
    for (const summary of summaries) {
      const details = summary.closest('details');
      expect(details).toHaveAttribute('open');
      expect(within(details).getByRole('list')).toBeVisible();
    }
    const asafDetails = summaries[0].closest('details');
    const keagenDetails = summaries[1].closest('details');
    const hallieDetails = summaries[2].closest('details');
    expect(within(within(asafDetails).getByRole('list')).getAllByRole('listitem')).toHaveLength(4);
    expect(within(within(keagenDetails).getByRole('list')).getAllByRole('listitem')).toHaveLength(2);
    expect(within(within(hallieDetails).getByRole('list')).getAllByRole('listitem')).toHaveLength(2);
    expect(within(asafDetails).getByText(/Full-stack architecture/i)).toBeVisible();
    expect(within(keagenDetails).getByText(/Bulk artifact upload workflow/i)).toBeVisible();
    expect(within(hallieDetails).getByText(/Project sponsorship & research vision/i)).toBeVisible();
  });
});
