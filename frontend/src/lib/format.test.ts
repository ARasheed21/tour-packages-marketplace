import {
  dateParts,
  formatAgo,
  formatDate,
  formatDays,
  formatMoment,
  formatMonth,
  formatPlaces,
  formatPrice,
  formatSoonDate,
  formatStartTime,
  formatTimeLeft,
  formatTourStart,
  formatTravelers,
  formatYourTime,
  totalPrice,
  zoneCity,
} from "./format";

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

  it("leaves out the year only while it is clear which one is meant", () => {
    const now = new Date("2026-12-25T22:30:00Z");
    expect(formatSoonDate("2026-12-25", now)).toBe("Fri, Dec 25");
    expect(formatSoonDate("2027-01-03", now)).toBe("Sun, Jan 3");
    // Late in the evening in America, the tour's day can still be "yesterday" in UTC.
    expect(formatSoonDate("2026-12-24", now)).toBe("Thu, Dec 24");
    expect(formatSoonDate("2026-12-20", now)).toBe("Sun, Dec 20, 2026");
    expect(formatSoonDate("2027-12-20", now)).toBe("Mon, Dec 20, 2027");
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

describe("bookings", () => {
  it("multiplies prices without losing a cent", () => {
    expect(totalPrice("65.00", 3)).toBe("195.00");
    expect(totalPrice("1.10", 3)).toBe("3.30");
    expect(totalPrice("19.99", 100)).toBe("1999.00");
  });

  it("names the time zone of a moment", () => {
    expect(formatMoment("2026-12-19T00:00:00Z", "Africa/Cairo")).toMatch(
      /^Dec 19, 2026, 2:00\sAM GMT\+2$/,
    );
    expect(formatMoment("2026-12-19T00:00:00Z", "America/New_York")).toMatch(/^Dec 18, 2026, 7:00/);
  });

  it("splits a tour date for a calendar leaf, wherever the visitor is", () => {
    expect(dateParts("2026-12-20")).toEqual({ month: "Dec", day: "20", year: "2026" });
    expect(formatTravelers(1)).toBe("1 traveler");
  });
});

describe("formatAgo", () => {
  const now = new Date("2026-12-19T12:00:00Z");
  it.each([
    ["2026-12-19T12:00:20Z", "just now"], // the server's clock is a little ahead
    ["2026-12-19T11:59:15Z", "just now"],
    ["2026-12-19T11:59:00Z", "1 minute ago"],
    ["2026-12-19T09:01:00Z", "2 hours ago"],
    ["2026-12-18T11:00:00Z", "1 day ago"],
    ["2026-12-12T12:00:01Z", "6 days ago"],
    ["2026-12-12T12:00:00Z", "Dec 12, 2026"],
  ])("%s is %s", (moment, words) => {
    expect(formatAgo(moment, now)).toBe(words);
  });
});

describe("time left until a deadline", () => {
  const now = new Date("2026-12-19T12:00:00Z");
  it.each([
    ["2026-12-19T11:59:59Z", null],
    ["2026-12-19T12:00:00Z", "Under an hour left"],
    ["2026-12-19T12:59:59Z", "Under an hour left"],
    ["2026-12-19T13:00:00Z", "1 hour left"],
    ["2026-12-21T11:59:00Z", "47 hours left"],
    ["2026-12-21T12:00:00Z", "2 days left"],
  ])("%s is %s", (moment, words) => {
    expect(formatTimeLeft(moment, now)).toBe(words);
  });
});

describe("tour start times", () => {
  const start = "2099-12-20T08:00:00Z";

  it("shows the start on the tour's own clock", () => {
    expect(formatTourStart(start, "Africa/Cairo")).toBe("Sun, Dec 20, 2099, 10:00 AM (Cairo time)");
    expect(formatStartTime(start, "Africa/Cairo")).toBe("10:00 AM (Cairo time)");
  });

  it("names the zone by its city", () => {
    expect(zoneCity("America/Argentina/Buenos_Aires")).toBe("Buenos Aires");
    expect(zoneCity("UTC")).toBe("UTC");
  });

  it("adds the visitor's own time only when the clocks differ", () => {
    expect(formatYourTime(start, "Africa/Cairo", "America/New_York")).toBe(
      "Sun, Dec 20, 2099, 3:00 AM your time",
    );
    expect(formatYourTime(start, "Africa/Cairo", "Africa/Cairo")).toBeNull();
  });
});
