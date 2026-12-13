import { homeFor, safeNext } from "./roles";

describe("safeNext", () => {
  it.each(["/account/profile", "/tours?q=nile"])("keeps the same-site path %s", (path) => {
    expect(safeNext(path)).toBe(path);
  });

  it.each(["https://evil.example", "//evil.example", "/\\evil.example", "", null, undefined])(
    "drops %s, which could leave the site",
    (value) => {
      expect(safeNext(value)).toBeNull();
    },
  );
});

describe("homeFor", () => {
  it("sends each role to its own page", () => {
    expect(homeFor("traveler")).toBe("/account/bookings");
    expect(homeFor("provider")).toBe("/provider");
    expect(homeFor("admin")).toBe("/admin");
  });
});
