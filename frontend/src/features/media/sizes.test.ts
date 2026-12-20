import { biggest, srcSet } from "./sizes";

describe("srcSet", () => {
  it("lists the sizes smallest first with their widths", () => {
    expect(srcSet({ large: "l.webp", thumb: "t.webp", medium: "m.webp" })).toBe(
      "t.webp 320w, m.webp 960w, l.webp 2048w",
    );
  });

  it("is left out for an old photo with only its large size", () => {
    expect(srcSet({ large: "l.webp" })).toBeUndefined();
    expect(biggest({ large: "l.webp" })).toBe("l.webp");
  });

  it("picks the biggest there is", () => {
    expect(biggest({ thumb: "t.webp", medium: "m.webp" })).toBe("m.webp");
  });
});
