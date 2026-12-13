import { formatDate, formatDays, formatMonth, formatPlaces, formatPrice } from "./format";

describe("formatPrice", () => {
  it("drops empty cents and groups thousands", () => {
    expect(formatPrice("65.00", "USD")).toBe("$65");
    expect(formatPrice("1250.50", "USD")).toBe("$1,250.50");
  });
});

describe("dates", () => {
  it("shows the tour's calendar day, wherever the visitor is", () => {
    // new Date("2026-12-20") is midnight UTC, which is still the 19th in America.
    expect(formatDate("2026-12-20")).toBe("Sun, Dec 20, 2026");
    expect(formatMonth("2026-12-20T23:30:00Z")).toBe("December 2026");
  });
});

describe("counts", () => {
  it("uses the singular for one", () => {
    expect(formatDays(1)).toBe("1 day");
    expect(formatDays(4)).toBe("4 days");
    expect(formatPlaces(1)).toBe("1 place left");
    expect(formatPlaces(12)).toBe("12 places left");
    expect(formatPlaces(0)).toBe("Sold out");
  });
});
