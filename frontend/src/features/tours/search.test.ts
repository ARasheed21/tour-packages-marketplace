import { activeFilterCount, NO_FILTERS, readFilters, toApiQuery, writeFilters } from "./search";

const read = (query: string) => readFilters(new URLSearchParams(query));

describe("readFilters", () => {
  it("reads a full address", () => {
    expect(
      read(
        "q=nile&destination=luxor&category=city-tours&month=2027-03&min_price=20&max_price=99.5&length=2-3&min_rating=4&sort=price_asc",
      ),
    ).toEqual({
      q: "nile",
      destination: "luxor",
      category: "city-tours",
      month: "2027-03",
      minPrice: "20",
      maxPrice: "99.5",
      length: "2-3",
      minRating: "4",
      features: [],
      sort: "price_asc",
    });
  });

  it("reads each known feature once, in the order of the list", () => {
    const query = "features=pets_allowed&features=hotel_pickup&features=free_beer";
    expect(read(`${query}&features=pets_allowed`).features).toEqual([
      "hotel_pickup",
      "pets_allowed",
    ]);
  });

  it("ignores what the API would refuse", () => {
    expect(
      read(
        "destination=Not%20a%20slug&category=../x&min_price=abc&max_price=-5&length=9&min_rating=11&sort=random&month=2027-13",
      ),
    ).toEqual(NO_FILTERS);
    expect(read("min_price=100000000&max_price=1.234")).toEqual(NO_FILTERS);
    expect(read(`destination=${"a".repeat(81)}`)).toEqual(NO_FILTERS);
  });

  it("never cuts an emoji in half, which no address can hold", () => {
    expect(read(`q=${"a".repeat(99)}🐪🐪`).q).toBe(`${"a".repeat(99)}🐪`);
    const broken = new URLSearchParams();
    broken.get = (key) => (key === "q" ? "nile\ud83d" : null);
    expect(readFilters(broken).q).toBe("nile");
  });

  it("trims and shortens the search text", () => {
    expect(read("q=%20%20nile%00%20").q).toBe("nile");
    expect(read(`q=${"a".repeat(150)}`).q).toHaveLength(100);
    expect(read("q=%20%20").q).toBeNull();
  });
});

describe("writeFilters", () => {
  it("leaves out empty filters and the default order", () => {
    expect(writeFilters(NO_FILTERS).toString()).toBe("");
    expect(writeFilters({ ...NO_FILTERS, q: "red sea", sort: "rating" }).toString()).toBe(
      "q=red+sea&sort=rating",
    );
  });

  it("survives a round trip", () => {
    const query =
      "q=nile&destination=luxor&month=2027-03&min_price=20&length=8%2B&min_rating=4.5&features=hotel_pickup&features=private_tour";
    expect(writeFilters(read(query)).toString()).toBe(query);
  });
});

describe("toApiQuery", () => {
  it("asks for every feature", () => {
    expect(toApiQuery(read("features=hotel_pickup&features=private_tour"))).toEqual({
      features: ["hotel_pickup", "private_tour"],
      sort: "newest",
    });
  });

  it("asks for the month", () => {
    expect(toApiQuery(read("month=2027-03"))).toEqual({ month: "2027-03", sort: "newest" });
  });

  it("turns a length into a range of days", () => {
    expect(toApiQuery(read("length=2-3"))).toEqual({
      min_duration: 2,
      max_duration: 3,
      sort: "newest",
    });
    expect(toApiQuery(read("length=8%2B"))).toEqual({ min_duration: 8, sort: "newest" });
  });
});

describe("activeFilterCount", () => {
  it("counts a price range once, and not the search text or the order", () => {
    expect(activeFilterCount(read("q=nile&min_price=5&max_price=50&length=1&sort=rating"))).toBe(2);
    expect(activeFilterCount(read("month=2027-03"))).toBe(1);
    expect(activeFilterCount(read("features=hotel_pickup&features=private_tour"))).toBe(2);
  });
});
