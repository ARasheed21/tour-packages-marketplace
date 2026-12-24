import { ADMIN_STATUS_LABEL, adminBookingText } from "@/features/admin/bookings/status";
import { eventTitle } from "@/features/admin/audit/describe";
import { providerStatusLabel, providerStatusText } from "@/features/provider/bookings/status";
import { makeBooking } from "@/test/bookings";

import type { BookingStatus } from "./api";

import {
  canCancel,
  cancelRule,
  canReportProblem,
  readStatus,
  STATUS_LABEL,
  statusLabel,
  STATUSES,
  statusText,
} from "./status";

const before = new Date("2026-12-18T23:59:00Z");
const after = new Date("2026-12-19T00:01:00Z");
const at = (status: BookingStatus) => makeBooking({ status, date: "2026-12-20" });

const penalty = { penalty_percent: 50, penalty_amount: "65.00", applies_until: null };

describe("canCancel", () => {
  it("lets a waiting request be cancelled at any time", () => {
    expect(canCancel(at("pending"), after)).toBe(true);
  });

  it("lets an accepted booking be cancelled late, until the start", () => {
    const booking = {
      ...at("accepted"),
      starts_at: "2026-12-20T07:00:00Z",
      cancellation_now: penalty,
    };
    expect(canCancel(booking, after)).toBe(true);
    expect(canCancel(booking, new Date("2026-12-20T06:59:59Z"))).toBe(true);
    expect(canCancel(booking, new Date("2026-12-20T07:00:00Z"))).toBe(false);
    expect(canCancel({ ...booking, cancellation_now: null }, after)).toBe(false);
  });

  it.each(["rejected", "expired", "cancelled", "completed"] as const)(
    "is over for %s",
    (status) => {
      expect(canCancel(at(status), before)).toBe(false);
      expect(cancelRule(at(status), before)).toBeNull();
    },
  );
});

describe("texts", () => {
  it("say what cancelling costs now, and until when", () => {
    const rule = (now: object) =>
      cancelRule({ ...at("accepted"), cancellation_now: { ...penalty, ...now } }, before);
    const free = { penalty_percent: 0, penalty_amount: "0.00" };
    const until = { applies_until: "2099-12-19T07:00:00Z" };
    expect(rule({ ...free, ...until })).toBe(
      "You can cancel for free until Sat, Dec 19, 2099, 9:00 AM (Cairo time).",
    );
    expect(rule(free)).toBe("You can cancel for free until the tour starts.");
    const text =
      "You can cancel until the tour starts. Penalty under this policy: $65 (50%). Nothing is charged on this website.";
    expect(rule({})).toBe(text);
    expect(rule(until)).toBe(`${text} It goes up after Sat, Dec 19, 2099, 9:00 AM (Cairo time).`);
    expect(cancelRule(at("pending"), after)).toBe(
      "You can cancel for free while the request is waiting.",
    );
  });

  it("say who cancelled, and the penalty that was saved", () => {
    const cancelled = (fields: object) => statusText({ ...at("cancelled"), ...fields }, after);
    expect(cancelled({})).toBe("Your places were released.");
    expect(
      cancelled({ cancelled_by: "traveler", penalty_percent: 50, penalty_amount: "65.00" }),
    ).toBe(
      "You cancelled this booking. Your places were released. Penalty under this policy: $65 (50%). Nothing is charged on this website.",
    );
    const free = { penalty_percent: 0, penalty_amount: "0.00" };
    expect(cancelled({ cancelled_by: "admin", ...free })).toBe(
      "Our team cancelled this booking. Your places were released. There is no penalty.",
    );
    expect(cancelled({ cancelled_by: "system", ...free })).toMatch(/^This booking was cancelled/);
    expect(cancelled({ cancelled_by: "provider", ...free })).toMatch(
      /^Nile Adventures cancelled this booking\./,
    );
    const missed = { ...at("no_show"), penalty_percent: 100, penalty_amount: "130.00" };
    expect(statusText(missed, after)).toMatch(/Penalty under this policy: \$130 \(100%\)/);
  });

  it("explains an accepted trip that has started but isn't completed yet", () => {
    const trip = { ...at("accepted"), starts_at: "2026-12-20T07:00:00Z" };
    const late = new Date("2026-12-21T10:00:00Z");
    expect(statusText(trip, late)).toMatch(/Nile Adventures marks it, or it completes by itself/);
    expect(statusText({ ...trip, auto_complete_at: null }, late)).toMatch(
      /once Nile Adventures marks it as completed/,
    );
    expect(statusText(trip, before)).toMatch(/expecting you/);
    expect(statusText({ ...trip, completion_held: true }, late)).toMatch(/reported a problem/);
  });

  it("explains a no-show and how to object", () => {
    expect(statusText(at("no_show"), before)).toMatch(/report a problem within 14 days/);
  });
});

describe("canReportProblem", () => {
  const started = {
    ...makeBooking(),
    status: "accepted" as const,
    starts_at: "2026-12-20T07:00:00Z",
  };
  const due = "2026-12-24T22:00:00Z";

  it("is open from the start until the booking would complete by itself", () => {
    const trip = { ...started, auto_complete_at: due };
    expect(canReportProblem(trip, new Date("2026-12-20T06:59:00Z"))).toBe(false);
    expect(canReportProblem(trip, new Date("2026-12-20T07:00:00Z"))).toBe(true);
    expect(canReportProblem(trip, new Date(due))).toBe(false);
    expect(canReportProblem({ ...trip, completion_held: true }, new Date("2026-12-21"))).toBe(
      false,
    );
  });

  it("stays open for 14 days after a no-show", () => {
    const missed = { ...started, status: "no_show" as const, completed_at: "2026-12-20T12:00:00Z" };
    expect(canReportProblem(missed, new Date("2027-01-03T11:59:00Z"))).toBe(true);
    expect(canReportProblem(missed, new Date("2027-01-03T12:00:00Z"))).toBe(false);
  });

  it("stays open as long after the provider or the system completed it", () => {
    const done = {
      ...started,
      status: "completed" as const,
      completed_at: "2026-12-20T12:00:00Z",
      completed_by: "provider" as const,
    };
    expect(canReportProblem(done, new Date("2027-01-03T11:59:00Z"))).toBe(true);
    expect(canReportProblem(done, new Date("2027-01-03T12:00:00Z"))).toBe(false);
    expect(canReportProblem({ ...done, completed_by: "admin" }, new Date("2026-12-21"))).toBe(
      false,
    );
  });
});

describe("readStatus", () => {
  it("ignores a status that doesn't exist", () => {
    expect(readStatus("accepted")).toBe("accepted");
    expect(readStatus("paid")).toBeNull();
    expect(readStatus(null)).toBeNull();
  });
});

describe("expired requests", () => {
  const expired = makeBooking({ status: "expired", expired_reason: "no_answer" });

  it("are a status of their own, in every list and filter", () => {
    expect(STATUSES).toContain("expired");
    expect(readStatus("expired")).toBe("expired");
    expect(STATUS_LABEL.expired).toBe("Expired");
    const unanswered = makeBooking({ status: "expired", expired_reason: "no_answer" });
    const unpaid = makeBooking({ status: "expired", expired_reason: "payment_timeout" });
    expect([unanswered, unpaid].map(statusLabel)).toEqual([
      "No answer in time",
      "Not paid in time",
    ]);
    expect([unanswered, unpaid].map(providerStatusLabel)).toEqual([
      "Expired: no answer",
      "Expired: not paid",
    ]);
    expect(ADMIN_STATUS_LABEL.expired).toBe("Expired");
    expect(STATUS_LABEL.rejected).toBe("Not accepted");
  });

  it("say why to each side", () => {
    const now = new Date("2026-12-20T12:00:00Z");
    expect(statusText(expired, now)).toMatch(/didn't answer in time, so the request expired/);
    const started = { ...expired, expired_reason: "date_passed" as const };
    expect(statusText(started, now)).toMatch(/^The tour started before/);
    expect(providerStatusText(expired, now)).toMatch(/^You didn't answer in time/);
    expect(providerStatusText(started, now)).toMatch(/^The tour started before you answered/);
    expect(adminBookingText(expired, now)).toMatch(/^Nobody answered in time/);
    expect(adminBookingText({ ...expired, status: "rejected" }, now)).toBe(
      "The request was declined. The places are free again.",
    );
  });

  it("read as the platform's doing in the audit log", () => {
    const entry = { action: "booking.expired", actor: null, changes: null };
    expect(eventTitle(entry as unknown as Parameters<typeof eventTitle>[0])).toBe(
      "A booking request expired because nobody answered",
    );
  });
});
