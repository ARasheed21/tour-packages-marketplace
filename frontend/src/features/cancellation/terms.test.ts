import { FLEXIBLE, MODERATE } from "@/test/cancellation";

import { penaltyFor, penaltyText, periods } from "./terms";

const CAIRO = { startsAt: "2027-02-20T07:00:00Z", timeZone: "Africa/Cairo" };
const texts = (...args: Parameters<typeof periods>) =>
  periods(...args).map(({ when, percent }) => [when, percent]);

describe("periods", () => {
  it("count back from the start while no date is chosen", () => {
    expect(texts(MODERATE)).toEqual([
      ["Up to 7 days before the start", 0],
      ["After that, up to 24 hours before the start", 50],
      ["After that, until the start", 100],
    ]);
  });

  it("name the moments of a departure, on the tour's clock", () => {
    expect(texts(MODERATE, CAIRO)).toEqual([
      ["Until Sat, Feb 13, 2027, 9:00 AM (Cairo time)", 0],
      ["After that, until Fri, Feb 19, 2027, 9:00 AM (Cairo time)", 50],
      ["After that, until the start", 100],
    ]);
  });

  it("don't depend on the order of the rules, and join equal ones", () => {
    const rules = [
      { min_hours_before: 0, penalty_percent: 100 },
      { min_hours_before: 24, penalty_percent: 0 },
      { min_hours_before: 72, penalty_percent: 0 },
    ];
    expect(texts({ ...FLEXIBLE, rules })).toEqual([
      ["Up to 24 hours before the start", 0],
      ["After that, until the start", 100],
    ]);
  });

  it("say so when one penalty counts all the time", () => {
    const rules = [{ min_hours_before: 0, penalty_percent: 30 }];
    expect(texts({ ...FLEXIBLE, rules }, CAIRO)).toEqual([["Until the start", 30]]);
  });

  it("are over after their last moment, not at it", () => {
    const over = (now: string) =>
      periods(FLEXIBLE, CAIRO, new Date(now)).map((period) => period.over);
    expect(over("2027-02-19T07:00:00Z")).toEqual([false, false]);
    expect(over("2027-02-19T07:00:01Z")).toEqual([true, false]);
  });
});

it.each([
  ["400.00", 50, "200.00"],
  ["0.01", 50, "0.01"], // half a cent goes up, as in the API
  ["33.33", 50, "16.67"],
  ["99999999.99", 100, "99999999.99"],
])("takes the penalty from %s at %i percent", (total, percent, penalty) => {
  expect(penaltyFor(total, percent)).toBe(penalty);
});

it("says that the website charges nothing", () => {
  expect(penaltyText({ penalty_percent: 50, penalty_amount: "200.00" }, "USD")).toBe(
    "Penalty under this policy: $200 (50%). Nothing is charged on this website.",
  );
});
