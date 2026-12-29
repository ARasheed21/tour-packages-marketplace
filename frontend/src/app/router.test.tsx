import { matchRoutes } from "react-router";

import { pagePattern, routes } from "./router";

it.each([
  ["/", "/"],
  ["/tours", "/tours"],
  ["/tours/0190a5b2/nile-cruise", "/tours/:tourId/:slug?"],
  ["/no/such/page", "/*"],
])("names %s without its ids", (address, pattern) => {
  expect(pagePattern(matchRoutes(routes, address) ?? [])).toBe(pattern);
});

it("gives every page a name the API accepts", () => {
  const accepted = /^(\/|(\/([a-z][a-z-]*|:[A-Za-z]+\??|\*))+)$/;
  const names: string[] = [];
  const walk = (list: typeof routes, above: typeof routes) => {
    for (const route of list) {
      const chain = [...above, route];
      names.push(pagePattern(chain.map((r) => ({ route: r }))));
      walk(route.children ?? [], chain);
    }
  };
  walk(routes, []);
  expect(names.length).toBeGreaterThan(40);
  expect(names.filter((name) => !accepted.test(name) || name.length > 120)).toEqual([]);
});
