import { cn } from "./cn";

it("knows that text-caption is a size, so a color next to it keeps both", () => {
  expect(cn("text-caption text-accent")).toBe("text-caption text-accent");
  expect(cn("text-caption", "text-sm")).toBe("text-sm");
});
