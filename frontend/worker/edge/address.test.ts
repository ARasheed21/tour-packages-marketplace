// @vitest-environment node
import { contains, limitKey, parseAddress, parseNetwork } from "./address";

const inside = (network: string, address: string) => {
  const [n, a] = [parseNetwork(network), parseAddress(address)];
  return n !== null && a !== null && contains(n, a);
};

it.each([
  ["203.0.113.7/32", "203.0.113.7", true],
  ["203.0.113.7", "203.0.113.8", false],
  ["203.0.113.0/25", "203.0.113.127", true],
  ["203.0.113.0/25", "203.0.113.128", false],
  ["2001:db8::/48", "2001:db8:0:ffff::1", true],
  ["2001:db8::/48", "2001:db8:1::1", false],
  ["::1/128", "::1", true],
  ["0.0.0.0/8", "::1", false],
  ["203.0.113.0/24", "::ffff:203.0.113.7", true],
])("%s holds %s: %s", (network, address, expected) => {
  expect(inside(network, address)).toBe(expected);
});

it.each([
  "",
  "1.2.3",
  "1.2.3.256",
  "1.2.3.4.5",
  "a.b.c.d",
  ":::",
  "1::2::3",
  "1:2:3",
  "12345::",
  "::1.2.3",
])("does not take %j for an address", (text) => {
  expect(parseAddress(text)).toBeNull();
});

it.each(["1.2.3.4/33", "::/129", "1.2.3.4/", "1.2.3.4/8/8", "1.2.3.4/-1"])(
  "does not take %j for a network",
  (text) => {
    expect(parseNetwork(text)).toBeNull();
  },
);

it("counts IPv4 by address and IPv6 by /64", () => {
  expect(limitKey("203.0.113.7")).toBe("203.0.113.7");
  expect(limitKey("2001:db8:0:1::9")).toBe(limitKey("2001:db8:0:1:ffff::1"));
  expect(limitKey("2001:db8:0:1::9")).not.toBe(limitKey("2001:db8:0:2::9"));
});
