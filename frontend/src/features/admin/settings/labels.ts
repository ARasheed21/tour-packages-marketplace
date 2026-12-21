import type { Settings } from "../api";

export const SETTING_LABEL: Record<keyof Settings, string> = {
  cancellation_cutoff_hours: "Hours before a trip when cancelling ends",
  pending_booking_expiry_hours: "Hours a provider has to answer a request",
  max_open_requests_per_traveler: "Open requests per traveler",
  auto_complete_after_days: "Days after a trip before it completes by itself",
  max_images_per_tour: "Photos per tour",
  show_provider_contact_to_travelers: "Show travelers how to contact the provider",
};
