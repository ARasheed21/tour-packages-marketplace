/** How wide each stored size is at most (backend/app/media_config.py). */
const WIDTHS: Record<string, number> = { thumb: 320, medium: 960, large: 2048 };

/**
 * The `srcset` of a photo, smallest first, such as "…/thumb.webp 320w, …/medium.webp 960w".
 * Photos from before the media service may only have `large` until the backfill job has run.
 */
export function srcSet(urls: Readonly<Record<string, string>>): string | undefined {
  const known = Object.entries(urls)
    .filter(([name]) => name in WIDTHS)
    .sort(([a], [b]) => (WIDTHS[a] ?? 0) - (WIDTHS[b] ?? 0));
  if (known.length < 2) return undefined;
  return known.map(([name, url]) => `${url} ${WIDTHS[name]}w`).join(", ");
}

/** The biggest size there is, for browsers without `srcset` and for full screen. */
export function biggest(urls: Readonly<Record<string, string>>): string | undefined {
  return urls.large ?? urls.medium ?? urls.thumb ?? Object.values(urls)[0];
}
