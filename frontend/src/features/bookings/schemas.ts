import { z } from "zod";

import { email, name, optionalText, phone } from "@/features/auth/schemas";
import type { TourDate } from "@/features/tours/api";

const NOTE_MAX = 2000;

/** A whole number from 1 up, as typed. */
export const TRAVELER_COUNT = /^0*[1-9]\d{0,5}$/;

export function placesMessage(places: number): string {
  if (places <= 0) return "This date is sold out now. Choose another one.";
  return places === 1
    ? "Only 1 place is left on this date."
    : `Only ${places} places are left on this date.`;
}

export function groupMessage(max: number): string {
  return max === 1
    ? "This tour takes one person at a time."
    : `This tour takes groups of up to ${max}.`;
}

/** The rules of the booking form, for this tour and the places left right now. */
export function bookingSchema(maxGroup: number, dates: readonly TourDate[]) {
  return z
    .object({
      tour_date_id: z
        .string()
        .refine((id) => dates.some((date) => date.id === id), "Choose a date."),
      number_of_travelers: z
        .string()
        .trim()
        .regex(TRAVELER_COUNT, "Enter how many people are coming.")
        .transform(Number)
        .refine((count) => count <= maxGroup, groupMessage(maxGroup)),
      contact_name: name,
      contact_email: email,
      contact_phone: phone,
      traveler_note: optionalText(NOTE_MAX),
    })
    .superRefine((values, context) => {
      const date = dates.find(({ id }) => id === values.tour_date_id);
      if (!date || values.number_of_travelers <= date.available_capacity) return;
      context.addIssue({
        code: "custom",
        path: [date.available_capacity > 0 ? "number_of_travelers" : "tour_date_id"],
        message: placesMessage(date.available_capacity),
      });
    });
}

export const cancelSchema = z.object({ reason: optionalText(NOTE_MAX) });

export const reviewSchema = z.object({
  rating: z
    .string({ error: "Choose 1 to 5 stars." })
    .regex(/^[1-5]$/, "Choose 1 to 5 stars.")
    .transform(Number),
  comment: optionalText(NOTE_MAX),
});
