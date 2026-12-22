import type { components } from "@/api/schema";

type Terms = components["schemas"]["CancellationTermsOut"];

export const FLEXIBLE: Terms = {
  policy_id: "01a26999-aaaa-7222-8333-444455556666",
  name: "Flexible",
  description: "Free cancellation until 24 hours before the start.",
  rules: [
    { min_hours_before: 24, penalty_percent: 0 },
    { min_hours_before: 0, penalty_percent: 100 },
  ],
};

export const MODERATE: Terms = {
  policy_id: "01a26999-bbbb-7222-8333-444455556666",
  name: "Moderate",
  description: "Free until a week before.",
  rules: [
    { min_hours_before: 168, penalty_percent: 0 },
    { min_hours_before: 24, penalty_percent: 50 },
    { min_hours_before: 0, penalty_percent: 100 },
  ],
};
