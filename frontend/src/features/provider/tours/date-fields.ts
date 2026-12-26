import { z } from "zod";

const MOST_PLACES = 10_000;

/** Places on one date, as typed. Never fewer than are taken already. */
export function placesSchema(taken: number) {
  return z
    .string()
    .trim()
    .refine(
      (value) => /^\d{1,5}$/.test(value) && Number(value) >= 1 && Number(value) <= MOST_PLACES,
      "Enter a number of places from 1 to 10,000.",
    )
    .transform(Number)
    .refine(
      (count) => count >= taken,
      taken === 1 ? "1 place is already taken." : `${taken} places are already taken.`,
    );
}

/** A start time as the browser's time box gives it, "09:00". */
export const startTimeSchema = z
  .string()
  .trim()
  .refine((value) => /^([01]\d|2[0-3]):[0-5]\d$/.test(value), "Enter a time such as 09:00.");
