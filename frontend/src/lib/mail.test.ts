import { mailto } from "./mail";

it("keeps an address an address", () => {
  expect(mailto("mona@example.com")).toBe("mailto:mona@example.com");
  expect(mailto("a?cc=x@evil.example")).toBe("mailto:a%3Fcc%3Dx@evil.example");
});
