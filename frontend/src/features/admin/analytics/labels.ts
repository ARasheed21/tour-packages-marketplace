/** The events of backend/app/analytics_config.py in words, in the order of a visit. */
export const EVENT_LABEL: Record<string, string> = {
  page_opened: "Pages opened",
  tours_searched: "Tour lists and searches shown",
  tour_viewed: "Tours looked at",
  sign_in_asked: "Asked to log in before booking",
  booking_form_opened: "Booking forms opened",
  quote_seen: "Date and group chosen",
  booking_sent: "Requests sent",
  booking_refused: "Requests refused",
  booking_requested: "Requests received",
  booking_awaiting_payment: "Accepted, to be paid online",
  booking_accepted: "Accepted",
  booking_rejected: "Declined",
  booking_expired: "Expired without an answer or a payment",
  booking_cancelled: "Cancelled",
  booking_completed: "Completed",
  booking_no_show: "No-shows",
};

/** Why an event was not stored. */
export const DROP_LABEL: Record<string, string> = {
  bot: "Robots, such as search engines",
  subject: "About a tour that isn't public (any more)",
  late: "Arrived too late",
  unknown: "Unknown event, such as from an old page",
  invalid: "Didn't fit the rules",
  failed: "An error while storing it",
};
