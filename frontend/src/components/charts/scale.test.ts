import { axisTicks } from "./scale";

describe("axisTicks", () => {
  it("uses round, whole numbers that reach the highest bar", () => {
    expect(axisTicks(0)).toEqual([0, 1]);
    expect(axisTicks(1)).toEqual([0, 1]);
    expect(axisTicks(2)).toEqual([0, 1, 2]);
    expect(axisTicks(4)).toEqual([0, 2, 4]);
    expect(axisTicks(10)).toEqual([0, 5, 10]);
    expect(axisTicks(130)).toEqual([0, 50, 100, 150]);
    expect(axisTicks(2900)).toEqual([0, 1000, 2000, 3000]);
  });
});
