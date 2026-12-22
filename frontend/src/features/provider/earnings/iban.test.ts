import { ibanProblem } from "./iban";

describe("An IBAN", () => {
  it.each([
    "EG380019000500000000263180002",
    "eg38 0019 0005 0000 0000 2631 8000 2",
    "GB82 WEST 1234 5698 7654 32",
  ])("can be %s", (iban) => expect(ibanProblem(iban)).toBeNull());

  it.each([
    ["", "Enter"],
    ["12345", "two letters"],
    ["EG38001900050000000026318000", "This one has 28"],
    ["EG380019000500000000263180003", "isn't right"],
  ])("can't be '%s'", (iban, problem) => expect(ibanProblem(iban)).toContain(problem));
});
