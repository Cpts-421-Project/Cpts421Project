export const PLACEHOLDER_ARTIFACT_URL = '/placeholder-artifact.svg';

/**
 * Swaps a broken artifact <img> src to the local placeholder SVG once.
 * Uses a data attribute guard because clearing DOM `img.onerror = null`
 * does not detach React's synthetic `onError` handler if the fallback fails.
 */
export function handleArtifactImageError(event) {
    const img = event?.currentTarget || event?.target;
    if (!img) return;

    if (
        img.dataset?.fallbackApplied === 'true' ||
        img.getAttribute?.('src') === PLACEHOLDER_ARTIFACT_URL
    ) {
        return;
    }

    if (img.dataset) {
        img.dataset.fallbackApplied = 'true';
    }
    img.onerror = null;
    img.src = PLACEHOLDER_ARTIFACT_URL;
}
