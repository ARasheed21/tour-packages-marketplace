import { makeTour } from "@/test/tours";

import { bookablePrice, listedPrice, priceOf, pricesDiffer } from "./price";

const TOUR = makeTour({ price_per_person: "65.00", from_price: "50.00" });
const date = (price_per_person?: string | null, available_capacity = 5) => ({
  price_per_person,
  available_capacity,
});

describe("prices", () => {
  it("takes the date's own price before the tour's", () => {
    expect(priceOf(TOUR, date("80.00"))).toBe("80.00");
    expect(priceOf(TOUR, date(null))).toBe("65.00");
    // An API that is older than this page doesn't know prices of dates.
    expect(priceOf(TOUR, date())).toBe("65.00");
    expect(priceOf(TOUR)).toBe("65.00");
  });

  it("lists the lowest price, or the tour's own when the API doesn't name it", () => {
    expect(listedPrice(TOUR)).toBe("50.00");
    expect(listedPrice(makeTour({ from_price: null }))).toBe("65.00");
  });

  it("says whether the dates have different prices", () => {
    expect(pricesDiffer(TOUR, [date("80.00"), date("65.00")])).toBe(true);
    expect(pricesDiffer(TOUR, [date("65.00"), date(null), date()])).toBe(false);
    expect(pricesDiffer(TOUR, [])).toBe(false);
  });

  it("finds the lowest price among the dates that have places", () => {
    const dates = [date("9.00", 0), date("80.00"), date("100.00")];
    expect(bookablePrice(TOUR, dates)).toEqual({ price: "80.00", differs: true });
    expect(bookablePrice(TOUR, [date("9.00", 0), date("80.00")])).toEqual({
      price: "80.00",
      differs: false,
    });
    // Nothing to book, or not loaded yet.
    expect(bookablePrice(TOUR, [date("9.00", 0)])).toEqual({ price: "50.00", differs: false });
    expect(bookablePrice(TOUR)).toEqual({ price: "50.00", differs: false });
  });
});
