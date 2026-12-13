import { makeBooking } from "@/test/bookings";

import { canCancel, cancelRule, readStatus, statusText } from "./status";

const DEADLINE = "2026-12-19T00:00:00Z";
const before = new Date("2026-12-18T23:59:00Z");
const after = new Date("2026-12-19T00:01:00Z");
const at = (status: "pending" | "accepted" | "rejected" | "cancelled" | "completed") =>
  makeBooking({ status, date: "2026-12-20", cancellation_deadline: DEADLINE });

describe("canCancel", () => {
  it("lets a waiting request be cancelled even after the deadline", () => {
    expect(canCancel(at("pending"), after)).toBe(true);
  });

  it("ends with the deadline for an accepted booking", () => {
    expect(canCancel(at("accepted"), before)).toBe(true);
    expect(canCancel(at("accepted"), new Date(DEADLINE))).toBe(true);
    expect(canCancel(at("accepted"), after)).toBe(false);
  });

  it("leaves the answer to the API when it doesn't name a deadline", () => {
    const booking = { ...at("accepted"), cancellation_deadline: undefined };
    expect(canCancel(booking, after)).toBe(true);
    expect(cancelRule(booking, after)).toBeNull();
  });

  it.each(["rejected", "cancelled", "completed"] as const)("is over for %s", (status) => {
    expect(canCancel(at(status), before)).toBe(false);
    expect(cancelRule(at(status), before)).toBeNull();
  });
});

describe("texts", () => {
  it("names the deadline before it and says so after it", () => {
    expect(cancelRule(at("accepted"), before)).toMatch(/^You can cancel until Dec 1[89], 2026/);
    expect(cancelRule(at("accepted"), after)).toMatch(/^The time to cancel ended on Dec 1[89]/);
    expect(cancelRule(at("pending"), before)).toMatch(/Once it is accepted, .*until Dec 1[89]/);
    expect(cancelRule(at("pending"), after)).toMatch(/Once it is accepted, you can't cancel/);
  });

  it("explains an accepted trip that is over but not marked as completed", () => {
    const late = new Date("2026-12-21T10:00:00Z");
    expect(statusText(at("accepted"), late)).toMatch(/once Nile Adventures marks it as completed/);
    expect(statusText(at("accepted"), before)).toMatch(/expecting you/);
  });
});

describe("readStatus", () => {
  it("ignores a status that doesn't exist", () => {
    expect(readStatus("accepted")).toBe("accepted");
    expect(readStatus("paid")).toBeNull();
    expect(readStatus(null)).toBeNull();
  });
});

it("sends people to the provider only when they can see how to reach them", () => {
  const late = at("accepted");
  expect(cancelRule(late, after)).not.toMatch(/Contact/);
  const provider = { ...late.provider, phone: "+20100" };
  expect(cancelRule({ ...late, provider }, after)).toMatch(/Contact the provider/);
});
