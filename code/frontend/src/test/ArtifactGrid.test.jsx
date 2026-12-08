/**
 * Frontend tests for ArtifactGrid component.
 * Covers Normal, Edge, and Extraordinary cases per testing rules.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ArtifactGrid from '../components/ArtifactGrid';
import { handleArtifactImageError, PLACEHOLDER_ARTIFACT_URL } from '../utils/imageFallback';

// Helper to render within a Router context (required for Link components)
const renderWithRouter = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);

// ---------------------------------------------------------------------------
// Normal Cases (Happy Path)
// ---------------------------------------------------------------------------

describe('ArtifactGrid', () => {
  describe('Normal Cases', () => {
    it('rendersArtifactCards_whenGivenValidData', () => {
      const artifacts = [
        {
          id: 1,
          object_type: 'Mosaic',
          date_display: 'c. 300 AD',
          images: [{ file_url: 'http://localhost:9000/uploads/test.jpg' }],
        },
        {
          id: 2,
          object_type: 'Coin',
          date_display: 'c. 500 AD',
          images: [{ file_url: 'http://localhost:9000/uploads/coin.jpg' }],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      expect(screen.getByText('Mosaic')).toBeInTheDocument();
      expect(screen.getByText('Coin')).toBeInTheDocument();
      expect(screen.getByText('c. 300 AD')).toBeInTheDocument();
      expect(screen.getByText('c. 500 AD')).toBeInTheDocument();
    });

    it('rendersCorrectLinks_forEachArtifact', () => {
      const artifacts = [
        { id: 42, object_type: 'Bowl', date_display: 'c. 700 AD', images: [] },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      const link = screen.getByRole('link');
      expect(link).toHaveAttribute('href', '/objects/42');
    });

    it('rendersLoadingState_whenLoading', () => {
      renderWithRouter(
        <ArtifactGrid artifacts={[]} loading={true} error={null} />
      );

      expect(screen.getByRole('progressbar', { name: 'Loading artifacts' })).toBeInTheDocument();
      expect(screen.getByText('Loading artifacts...')).toBeInTheDocument();
    });

    it('rendersTagBadges_whenArtifactHasTags', () => {
      const artifacts = [
        {
          id: 1,
          object_type: 'Vase',
          date_display: 'c. 300 AD',
          images: [],
          tags: ['Roman', 'Pottery'],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      expect(screen.getByText('Roman')).toBeInTheDocument();
      expect(screen.getByText('Pottery')).toBeInTheDocument();
    });

    it('rendersGeographicLocationAndCollection_whenProvided', () => {
      const artifacts = [
        {
          id: 5,
          object_type: 'Roundel with gold-glass',
          date_display: 'c. 4th century CE',
          findspot: 'Rome',
          present_location: 'Museo Biblioteca Apostolica Vaticana, Vatican City',
          material: 'Gold-glass',
          images: [],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      expect(screen.getByText('Rome')).toBeInTheDocument();
      expect(screen.getByText('Museo Biblioteca Apostolica Vaticana, Vatican City')).toBeInTheDocument();
      expect(screen.getByText('Material:')).toBeInTheDocument();
      expect(screen.queryByText('Medium:')).not.toBeInTheDocument();
      expect(screen.getByText('Gold-glass')).toBeInTheDocument();
    });
  });

  // ---------------------------------------------------------------------------
  // Edge Cases (Boundary Conditions)
  // ---------------------------------------------------------------------------

  describe('Edge Cases', () => {
    it('rendersNoArtifactsMessage_whenEmptyArray', () => {
      renderWithRouter(
        <ArtifactGrid artifacts={[]} loading={false} error={null} />
      );

      expect(screen.getByText('No artifacts found.')).toBeInTheDocument();
    });

    it('rendersFallbackImage_whenNoImagesArray', () => {
      const artifacts = [
        { id: 1, object_type: 'Tile', date_display: 'c. 400 AD', images: [] },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      const img = screen.getByAltText('Tile');
      expect(img.src).toContain('placeholder');
    });

    it('rendersFallbackImage_whenImageUrlIsEmptyString', () => {
      const artifacts = [
        {
          id: 61,
          object_type: 'Gold-glass Fragment',
          date_display: 'c. 4th century CE',
          images: [{ file_url: '' }],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      const img = screen.getByAltText('Gold-glass Fragment');
      expect(img.src).toContain('placeholder-artifact.svg');
    });

    it('rendersSingleArtifact_whenOnlyOneItem', () => {
      const artifacts = [
        {
          id: 99,
          object_type: 'Amulet',
          date_display: 'c. 250 AD',
          images: [{ file_url: 'http://localhost:9000/img.jpg' }],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      expect(screen.getByText('Amulet')).toBeInTheDocument();
      expect(screen.getAllByRole('link')).toHaveLength(1);
    });
  });

  // ---------------------------------------------------------------------------
  // Extraordinary Cases (Sad Path)
  // ---------------------------------------------------------------------------

  describe('Extraordinary Cases', () => {
    it('rendersErrorMessage_whenErrorProvided', () => {
      renderWithRouter(
        <ArtifactGrid artifacts={[]} loading={false} error={new Error('Network fail')} />
      );

      expect(screen.getByText('Error loading artifacts.')).toBeInTheDocument();
    });

    it('rendersNoArtifactsMessage_whenNull', () => {
      renderWithRouter(
        <ArtifactGrid artifacts={null} loading={false} error={null} />
      );

      expect(screen.getByText('No artifacts found.')).toBeInTheDocument();
    });

    it('rendersNoArtifactsMessage_whenUndefined', () => {
      renderWithRouter(
        <ArtifactGrid artifacts={undefined} loading={false} error={null} />
      );

      expect(screen.getByText('No artifacts found.')).toBeInTheDocument();
    });
  });

  describe('Image Fallback & Flicker Guard', () => {
    it('swapsBrokenImageToPlaceholderOnce_onNormalError', () => {
      const artifacts = [
        {
          id: 77,
          object_type: 'Roman Lamp',
          date_display: 'c. 200 CE',
          images: [{ file_url: '/api/images/missing_lamp.jpg' }],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      const img = screen.getByAltText('Roman Lamp');
      fireEvent.error(img);

      expect(img.getAttribute('src')).toBe(PLACEHOLDER_ARTIFACT_URL);
      expect(img.dataset.fallbackApplied).toBe('true');
    });

    it('doesNotReassignSrcOnRepeatedError_edgeNoFlickerLoop', () => {
      const artifacts = [
        {
          id: 78,
          object_type: 'Glass Flask',
          date_display: 'c. 300 CE',
          images: [{ file_url: '/api/images/broken_flask.jpg' }],
        },
      ];

      renderWithRouter(
        <ArtifactGrid artifacts={artifacts} loading={false} error={null} />
      );

      const img = screen.getByAltText('Glass Flask');
      const protoDescriptor = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
      const srcAssignments = [];
      Object.defineProperty(img, 'src', {
        configurable: true,
        get() {
          return protoDescriptor.get.call(this);
        },
        set(val) {
          srcAssignments.push(val);
          return protoDescriptor.set.call(this, val);
        },
      });

      fireEvent.error(img);
      fireEvent.error(img);
      fireEvent.error(img);

      expect(srcAssignments).toEqual([PLACEHOLDER_ARTIFACT_URL]);
    });

    it('ignoresInvalidEvents_extraordinaryNullOrEmpty', () => {
      expect(() => handleArtifactImageError(null)).not.toThrow();
      expect(() => handleArtifactImageError(undefined)).not.toThrow();
      expect(() => handleArtifactImageError({})).not.toThrow();
    });
  });
});
