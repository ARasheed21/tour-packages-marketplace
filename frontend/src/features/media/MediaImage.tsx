import type { ComponentProps } from "react";

import { biggest, srcSet } from "./sizes";

/**
 * A processed image in the size that fits: the browser picks from `srcset` with `sizes`, so a
 * card on a phone loads the 320 px version and a full-screen photo the 2048 px one.
 */
export function MediaImage({
  urls,
  sizes,
  eager = false,
  ...props
}: {
  urls: Readonly<Record<string, string>>;
  /** How wide the image is shown, such as "(min-width: 768px) 33vw, 100vw". */
  sizes: string;
  /** For the image people see first. Others load when they come near the screen. */
  eager?: boolean;
} & Omit<ComponentProps<"img">, "src" | "srcSet" | "sizes" | "loading">) {
  const set = srcSet(urls);
  return (
    <img
      src={biggest(urls)}
      srcSet={set}
      sizes={set ? sizes : undefined}
      loading={eager ? "eager" : "lazy"}
      fetchPriority={eager ? "high" : "auto"}
      decoding="async"
      {...props}
    />
  );
}
