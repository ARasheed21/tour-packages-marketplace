/** The `sizes` of the places photos are shown. */
export const PHOTO_SIZES = {
  /** A small square in a row of a list. */
  row: "8rem",
  /** A tour card in the grid: one, two, three or four in a row. */
  card: "(min-width: 1280px) 25vw, (min-width: 1024px) 33vw, (min-width: 640px) 50vw, 100vw",
  /** The large featured card. */
  featured: "(min-width: 1024px) 50vw, 100vw",
  /** The first photo of a tour page. */
  cover: "(min-width: 768px) 66vw, 100vw",
  /** One of the smaller photos beside it. */
  side: "(min-width: 768px) 25vw, 1px",
  /** The editor's grid of photos. */
  editor: "(min-width: 640px) 33vw, 50vw",
  /** Full screen. */
  full: "100vw",
} as const;
