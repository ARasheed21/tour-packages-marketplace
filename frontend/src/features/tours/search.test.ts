import {
  activeFilterCount,
  lengthLabel,
  NO_FILTERS,
  readFilters,
  sortFound,
  toApiQuery,
  toSearchQuery,
  type TourFilters,
  withUnderstood,
  writeFilters,
} from "./search";
import { makeAnswer, makeFound } from "@/test/search";

const read = (query: string) => readFilters(new URLSearchParams(query));

describe("readFilters", () => {
  it("reads a full address", () => {
    expect(
      read(
        "q=nile&destination=luxor&category=city-tours&month=2027-03&min_price=20&max_price=99.5&length=2-3&min_rating=4&sort=price_asc",
      ),
    ).toEqual({
      ask: null,
      words: null,
      q: "nile",
      destination: "luxor",
      category: "city-tours",
      month: "2027-03",
      minPrice: "20",
      maxPrice: "99.5",
      length: "2-3",
      minRating: "4",
      groupSize: null,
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
        "destination=Not%20a%20slug&category=../x&min_price=abc&max_price=-5&length=x&min_rating=11&group_size=0&sort=random&month=2027-13",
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

describe("a search with a sentence", () => {
  const understood = (changes: Parameters<typeof makeAnswer>[0]) => makeAnswer(changes).understood;

  it("reads a sentence, and prefers it to the old search text", () => {
    expect(read("ask=%20desert%20trip%20&q=nile&words=x&month=2027-03")).toEqual({
      ...NO_FILTERS,
      ask: "desert trip",
      month: "2027-03",
      sort: "best",
    });
    expect(read(`ask=${"a".repeat(250)}`).ask).toHaveLength(200);
    expect(read("ask=%20").ask).toBeNull();
  });

  it("goes through the address and back at every step", () => {
    for (const query of [
      "ask=desert+trip&month=2027-03",
      "words=desert&length=-5&group_size=4&min_rating=4.7&features=hotel_pickup",
      "words=desert&sort=newest",
      "words=&max_price=50", // nothing but filters was understood
      "ask=%D8%B1%D8%AD%D9%84%D8%A9",
    ])
      expect(writeFilters(read(query)).toString()).toBe(query);
  });

  it("is the plain list again when nothing is left of it", () => {
    expect(writeFilters(read("words=")).toString()).toBe("");
    expect(read("words=")).toEqual(NO_FILTERS);
    expect(writeFilters({ ...NO_FILTERS, words: "", sort: "best" }).toString()).toBe("");
  });

  it("has orders of its own", () => {
    expect(read("sort=best").sort).toBe("newest");
    expect(read("ask=x&sort=popularity").sort).toBe("best");
    expect(read("ask=x&sort=price_asc").sort).toBe("price_asc");
  });

  it("asks with the sentence and what was chosen beside it", () => {
    expect(toSearchQuery(read("ask=desert+trip&month=2027-03&sort=rating"))).toEqual({
      q: "desert trip",
      month: "2027-03",
    });
  });

  it("sends both ends of a chosen length, so that the sentence can't change one of them", () => {
    expect(toSearchQuery(read("ask=x&length=8%2B"))).toMatchObject({
      min_duration: 8,
      max_duration: 365,
    });
    expect(toSearchQuery(read("ask=x&length=-5"))).toMatchObject({
      min_duration: 1,
      max_duration: 5,
    });
  });

  it("asks with the words and the filters that are left", () => {
    expect(toSearchQuery(read("words=desert&length=-5&group_size=4"))).toEqual({
      words: "desert",
      max_duration: 5,
      group_size: 4,
    });
    expect(toSearchQuery(read("words=&max_price=50"))).toEqual({ max_price: "50" });
  });

  it("turns what was understood into filters", () => {
    const filters: TourFilters = withUnderstood(
      read("ask=x&sort=price_asc"),
      understood({
        destination: "luxor",
        min_price: "20.50",
        max_price: "200.00",
        max_duration: 5,
        group_size: 2,
        min_rating: 4,
        month: "2027-03",
        features: ["private_tour", "hotel_pickup", "one_of_a_newer_api"],
        words: "desert",
      }),
    );
    expect(filters).toEqual({
      ...NO_FILTERS,
      words: "desert",
      destination: "luxor",
      minPrice: "20.50",
      maxPrice: "200",
      length: "-5",
      groupSize: "2",
      minRating: "4",
      month: "2027-03",
      features: ["hotel_pickup", "private_tour"],
      sort: "price_asc",
    });
    expect(read(writeFilters(filters).toString())).toEqual(filters);
  });

  it.each([
    [1, 1, "1", "1 day"],
    [5, 5, "5", "5 days"],
    [null, 1, "1", "1 day"],
    [null, 5, "-5", "Up to 5 days"],
    [1, 3, "-3", "Up to 3 days"],
    [2, 3, "2-3", "2 to 3 days"],
    [3, 5, "3-5", "3 to 5 days"],
    [8, 365, "8+", "8 days or more"],
    [2, null, "2+", "2 days or more"],
    [null, null, null, null],
  ])("names a length from %s to %s", (min, max, length, label) => {
    const filters = withUnderstood(
      read("ask=x"),
      understood({ min_duration: min, max_duration: max }),
    );
    expect(filters.length).toBe(length);
    if (length) expect(lengthLabel(length)).toBe(label);
  });

  it("sorts what was found, and keeps the best first among equals", () => {
    const tours = [
      makeFound({
        id: "a",
        price_per_person: "90.00",
        from_price: "50.00",
        average_rating: "4.00",
      }),
      makeFound({ id: "b", price_per_person: "100.00", published_at: "2027-01-01T00:00:00Z" }),
      makeFound({ id: "c", price_per_person: "50.00", average_rating: "4.00" }),
    ];
    const ids = (sort: TourFilters["sort"]) => sortFound(tours, sort).map(({ id }) => id);
    expect(ids("best")).toEqual(["a", "b", "c"]);
    expect(ids("price_asc")).toEqual(["a", "c", "b"]);
    expect(ids("price_desc")).toEqual(["b", "a", "c"]);
    expect(ids("newest")).toEqual(["b", "a", "c"]);
    expect(ids("rating")).toEqual(["b", "a", "c"]);
  });
});
