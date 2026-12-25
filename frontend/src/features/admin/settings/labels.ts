import type { Settings } from "../api";

export const SETTING_LABEL: Record<keyof Settings, string> = {
  pending_booking_expiry_hours: "Hours a provider has to answer a request",
  max_open_requests_per_traveler: "Open requests per traveler",
  auto_complete_after_days: "Days after a trip before it completes by itself",
  payment_window_hours: "Hours a traveler has to pay online",
  commission_percent: "Commission on online payments, in percent",
  payout_wait_days: "Days before a provider can be paid out",
  max_images_per_tour: "Photos per tour",
  price_suggestions: "Suggest prices to providers",
  show_provider_contact_to_travelers: "Show travelers how to contact the provider",
};
