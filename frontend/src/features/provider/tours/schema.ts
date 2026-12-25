import { z } from "zod";

import { optionalText } from "@/features/auth/schemas";

import type { OwnTour } from "../api";

// The limits match the API contract (docs/openapi.json).
export const tourTitle = z
  .string()
  .trim()
  .min(1, "Give the tour a name.")
  .max(160, "Use at most 160 characters.");

/** A whole number as typed, or nothing while the draft has none. */
function optionalCount(max: number, message: string) {
  return z
    .string()
    .trim()
    .refine(
      (value) =>
        value === "" || (/^\d{1,6}$/.test(value) && Number(value) >= 1 && Number(value) <= max),
      message,
    )
    .transform((value) => (value ? Number(value) : null));
}

const PRICE_PROBLEM = "Enter a price above 0, such as 65 or 65.50.";
const isPrice = (value: string) => /^\d{1,8}(\.\d{1,2})?$/.test(value) && Number(value) > 0;

/** Whether what is typed is a price, and a lower one than now. */
export function isLowerPrice(typed: string, now: string | null): boolean {
  return now !== null && isPrice(typed.trim()) && Number(typed) < Number(now);
}

/** A price as typed. */
export const requiredPrice = z.string().trim().refine(isPrice, PRICE_PROBLEM);

export const optionalPrice = z
  .string()
  .trim()
  .refine((value) => value === "" || isPrice(value), PRICE_PROBLEM)
  .transform((value) => value || null);

const MOST_ITEMS = 50;
const ITEM_MAX = 200;

/** One thing per line. Empty lines don't count. */
const lines = z
  .string()
  .transform((text) =>
    text
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean),
  )
  .refine((items) => items.length <= MOST_ITEMS, `Use at most ${MOST_ITEMS} lines.`)
  .refine(
    (items) => items.every((item) => item.length <= ITEM_MAX),
    `Use at most ${ITEM_MAX} characters in each line.`,
  );

const choice = z.string().transform((value) => value || null);

/** Everything but the name can wait: a draft is saved as far as it is. */
export const tourSchema = z.object({
  title: tourTitle,
  short_description: optionalText(300),
  category_id: choice,
  destination_id: choice,
  description: optionalText(20_000),
  duration_days: optionalCount(365, "Enter a number of days from 1 to 365."),
  max_group_size: optionalCount(1000, "Enter a number of people from 1 to 1000."),
  meeting_point: optionalText(500),
  time_zone: choice,
  default_start_time: z
    .string()
    .trim()
    .refine(
      (value) => value === "" || /^([01]\d|2[0-3]):[0-5]\d$/.test(value),
      "Enter a time such as 09:00.",
    )
    .transform((value) => value || null),
  price_per_person: optionalPrice,
  included_items: lines,
  excluded_items: lines,
});

export type TourFormInput = z.input<typeof tourSchema>;
export type TourFormOutput = z.output<typeof tourSchema>;
export type TourField = keyof TourFormInput;

export const TOUR_FIELDS = Object.keys(tourSchema.shape) as TourField[];

export function toForm(tour: OwnTour): TourFormInput {
  return {
    title: tour.title,
    short_description: tour.short_description ?? "",
    category_id: tour.category?.id ?? "",
    destination_id: tour.destination?.id ?? "",
    description: tour.description ?? "",
    duration_days: tour.duration_days?.toString() ?? "",
    max_group_size: tour.max_group_size?.toString() ?? "",
    meeting_point: tour.meeting_point ?? "",
    time_zone: tour.time_zone ?? "",
    default_start_time: tour.default_start_time ?? "",
    price_per_person: tour.price_per_person ?? "",
    included_items: tour.included_items.join("\n"),
    excluded_items: tour.excluded_items.join("\n"),
  };
}

/** What our team needs before it can review a tour, in the order of the form. Plus one photo. */
export const NEEDED_FOR_REVIEW: readonly { field: TourField; label: string }[] = [
  { field: "short_description", label: "Short description" },
  { field: "category_id", label: "Type of tour" },
  { field: "destination_id", label: "Destination" },
  { field: "description", label: "Full description" },
  { field: "duration_days", label: "Length" },
  { field: "max_group_size", label: "Largest group" },
  { field: "meeting_point", label: "Meeting point" },
  { field: "time_zone", label: "Time zone" },
  { field: "price_per_person", label: "Price" },
];
