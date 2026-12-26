/**
 * The `sizes` of the places photos are shown. A phone's screen is three times as sharp as its width
 * in pixels says, so with the true width it would fetch the 2048 px file of every photo. With this
 * width it takes the 960 px one, which looks the same there and is a quarter of the size.
 */
const PHONE = "(min-resolution: 2dppx) 20rem, 100vw";

export const PHOTO_SIZES = {
  /** In the summary of a booking. */
  row: "8rem",
  /** In a row of a list. */
  line: "4rem",
  /** A tour card in the grid: one, two or three in a row. */
  card: `(min-width: 1024px) 33vw, (min-width: 640px) 50vw, ${PHONE}`,
  /** The large featured card. */
  featured: `(min-width: 1024px) 50vw, (min-width: 640px) 100vw, ${PHONE}`,
  /** A place on the home page. The first one is twice as wide as the others. */
  destination: `(min-width: 1024px) 40vw, (min-width: 640px) 100vw, ${PHONE}`,
  /** The first photo of a tour page. */
  cover: `(min-width: 768px) 66vw, (min-width: 640px) 100vw, ${PHONE}`,
  /** One of the smaller photos beside it. */
  side: "(min-width: 768px) 25vw, 1px",
  /** The editor's grid of photos. */
  editor: "(min-width: 640px) 33vw, 50vw",
  /** Full screen. */
  full: "100vw",
} as const;
