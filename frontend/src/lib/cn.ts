import { type ClassValue, clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/** Our own size has to be named here, or it counts as a color and loses to the next one. */
const merge = extendTailwindMerge({
  extend: { classGroups: { "font-size": [{ text: ["caption"] }] } },
});

/** Joins class names, letting later Tailwind classes win over earlier ones. */
export function cn(...inputs: ClassValue[]): string {
  return merge(clsx(inputs));
}
