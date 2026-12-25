import { comingMonths, isOver, monthOf, readMonth } from "./months";

describe("months", () => {
  it("reads only months that the API takes", () => {
    expect(readMonth("2027-03")).toBe("2027-03");
    for (const wrong of [null, "", "2027-3", "2027-13", "2027-00", "1999-12", "2027-03-01"]) {
      expect(readMonth(wrong)).toBeNull();
    }
  });

  it("goes on into the next year, also from the last day of a month", () => {
    expect(comingMonths(4, new Date(2026, 10, 30))).toEqual([
      "2026-11",
      "2026-12",
      "2027-01",
      "2027-02",
    ]);
    expect(comingMonths(12, new Date(2027, 0, 31))).toHaveLength(12);
  });

  it("knows which months are over", () => {
    const now = new Date(2026, 11, 25);
    expect(isOver("2026-11", now)).toBe(true);
    expect(isOver("2026-12", now)).toBe(false);
    expect(isOver("2027-01", now)).toBe(false);
  });

  it("takes the month of a day", () => {
    expect(monthOf("2027-03-14")).toBe("2027-03");
  });
});
