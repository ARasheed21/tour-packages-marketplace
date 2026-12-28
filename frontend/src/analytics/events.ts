import type { TourSort } from "@/features/tours/search";

/**
 * What this website counts. The API drops an event it doesn't know, so names and properties must
 * be those of backend/app/analytics_config.py; events.test.ts compares them. Nothing a person
 * typed belongs in here.
 */
export type WebEvent =
  | { name: "page_opened"; props: { page: PageName } }
  | {
      name: "tours_searched";
      props: {
        destination?: string;
        category?: string;
        /** None when the best match comes first. */
        sort?: TourSort;
        /** Whether words were typed, never which. */
        has_words: boolean;
        by_sentence?: true;
        min_price?: string;
        max_price?: string;
        results: "0" | "1-5" | "6+";
      };
    }
  | { name: "tour_viewed"; subjectId: string; props: { price: string } }
  | { name: "sign_in_asked"; subjectId: string }
  | { name: "booking_form_opened"; subjectId: string; props: { price: string } }
  | { name: "quote_seen" | "booking_sent"; subjectId: string; props: Choice & { price: string } }
  | { name: "booking_refused"; subjectId: string; props: Choice & { reason: RefusalReason } };

interface Choice {
  /** The tour date. */
  item_id: string;
  group: number;
}

export type RefusalReason =
  "sold_out" | "group_too_large" | "date_closed" | "too_many_requests" | "other";

export type PageName =
  | "home"
  | "tours"
  | "tour"
  | "book"
  | "login"
  | "register"
  | "forgot_password"
  | "reset_password"
  | "account"
  | "bookings"
  | "notifications"
  | "privacy"
  | "other";
