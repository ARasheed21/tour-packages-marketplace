// The visitors of the load tests. lab.py chooses the test and reads the file with every request.
import http from "k6/http";
import { sleep } from "k6";
import { SharedArray } from "k6/data";
import exec from "k6/execution";
import { Trend } from "k6/metrics";

const target = new SharedArray("target", () => [JSON.parse(open("/out/target.json"))]);
const travelers = new SharedArray("travelers", () => JSON.parse(open("/out/target.json")).travelers);
const dates = new SharedArray("dates", () => JSON.parse(open("/out/target.json")).dates);
const tours = new SharedArray("tours", () => JSON.parse(open("/out/target.json")).tours);
const { wanted, destinations, categories } = target[0];

const API = `http://${__ENV.TARGET || "api"}:8000/api/v1`;
const EDGE = "the-edge-of-the-lab-the-edge-of-the-lab";
const PASSWORD = "Passw0rd!";
const waited = new Trend("waited", true);

// --- which test --------------------------------------------------------------------------

const RATE = Number(__ENV.RATE || 50);
const SECONDS = Number(__ENV.SECONDS || 60);
// A server that has just started opens its connections and prepares its queries first. Live that
// is long over, so these seconds aren't measured.
const WARM = 10;
const warm = { ...steady(10, -WARM, WARM), preAllocatedVUs: 20 };

// A fixed rate: a new visitor comes when it is time, however long the others still wait.
function steady(rate, from, seconds, exec = "visit") {
  return {
    executor: "constant-arrival-rate",
    exec,
    rate,
    timeUnit: "1s",
    startTime: `${WARM + from}s`,
    duration: `${seconds}s`,
    preAllocatedVUs: Math.min(Math.max(rate * 2, 50), 600),
    maxVUs: 1500,
    gracefulStop: "20s",
  };
}

const TESTS = {
  mixed: () => ({ warm, [`r${RATE}`]: steady(RATE, 0, SECONDS) }),
  steps: () =>
    Object.fromEntries([
      ["warm", warm],
      ...__ENV.RATES.split(",").map((rate, i) => [`r${rate}`, steady(Number(rate), i * SECONDS, SECONDS)]),
    ]),
  spike: () => ({
    warm,
    normal: steady(RATE, 0, SECONDS),
    peak: steady(RATE * 4, Number(__ENV.PEAK_FROM), Number(__ENV.PEAK_SECONDS)),
  }),
  "last-places": () => ({
    people: { executor: "per-vu-iterations", exec: "wantTheLastPlaces", vus: 200, iterations: 1, maxDuration: "2m" },
  }),
  // One of each kind, slowly, to see that the lab itself works.
  look: () => ({ look: { executor: "shared-iterations", exec: "lookAround", vus: 1, iterations: 1 } }),
};

export const options = {
  scenarios: TESTS[__ENV.TEST](),
  discardResponseBodies: true,
  noConnectionReuse: false,
  summaryTrendStats: ["med", "p(95)", "max"],
};

// --- one visitor -------------------------------------------------------------------------

const any = (list) => list[Math.floor(Math.random() * list.length)];
// Of a hundred tours a few get most of the visits.
const popular = () => tours[Math.floor(Math.random() ** 3 * tours.length)];
const uuid = () =>
  "xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx".replace(/x/g, () => Math.floor(Math.random() * 16).toString(16));
// Everybody has their own address, as behind the real edge. So the limits work and don't interfere.
const address = () =>
  `10.${Math.floor(Math.random() * 256)}.${Math.floor(Math.random() * 256)}.${1 + Math.floor(Math.random() * 254)}`;

function ask(kind, method, path, { body, token, headers, keep } = {}) {
  return http.request(method, API + path, body ? JSON.stringify(body) : null, {
    headers: {
      "X-Proxy-Secret": EDGE,
      "X-Visitor-IP": address(),
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    tags: { name: kind },
    timeout: "20s",
    responseType: keep ? "text" : "none",
  });
}

function tourList() {
  const query = ["limit=12"];
  const r = Math.random();
  if (r < 0.3) query.push(`destination=${any(destinations)}`);
  else if (r < 0.4) query.push(`category=${any(categories)}`);
  else if (r < 0.5) query.push("sort=price_asc");
  else if (r < 0.6) query.push("sort=rating");
  else if (r < 0.65) query.push("q=nile");
  else if (r < 0.7) query.push("min_price=50&max_price=200");
  return ask("tour_list", "GET", `/tours?${query.join("&")}`);
}

const THINGS = ["boat trip", "museum visit", "food walk", "desert night", "temple tour", "snorkeling day"];
const EXTRAS = ["with children", "for two people", "with a guide", "near the sea", "in the morning", "for beginners"];

function search() {
  // 1,080 sentences, a few of them popular. The first time the AI is asked, later the answer is kept.
  const sentence = `${any(THINGS)} ${any(EXTRAS)} number ${Math.floor(Math.random() ** 3 * 30)}`;
  return ask("search", "GET", `/search/tours?q=${encodeURIComponent(sentence)}`);
}

function book(date, traveler, key = `load-${uuid()}`) {
  return ask("book", "POST", "/bookings", {
    token: traveler.token,
    headers: { "Idempotency-Key": key },
    body: {
      tour_id: date.tour,
      tour_date_id: date.id,
      number_of_travelers: 1,
      contact_name: "Load Test",
      contact_email: traveler.email,
    },
  });
}

const signIn = () =>
  ask("sign_in", "POST", "/auth/login", { body: { email: any(travelers).email, password: PASSWORD } });
const own = (path) => ask("own", "GET", path, { token: any(travelers).token });

// Share of the requests, and what it does. 100 together.
const MIX = [
  [40, tourList],
  [15, () => ask("tour_page", "GET", `/tours/${popular()}`)],
  [10, () => ask("tour_dates", "GET", `/tours/${popular()}/dates`)],
  [5, () => ask("tour_reviews", "GET", `/tours/${popular()}/reviews`)],
  [5, () => ask("catalog", "GET", "/categories")],
  [5, () => ask("catalog", "GET", "/destinations")],
  [5, () => ask("catalog", "GET", "/tour-features")],
  [5, search],
  [3, () => own("/me/bookings")],
  [3, () => own("/me")],
  [1, signIn],
  [3, () => book(any(dates), any(travelers))],
];

export function visit() {
  let at = Math.random() * 100;
  for (const [share, what] of MIX) {
    at -= share;
    if (at < 0) return void what();
  }
}

export function lookAround() {
  for (const [, what] of MIX) what();
}

// 200 people press "Book" for the last 10 places at the same moment. Who is told that the server is
// busy presses again, with the same key, as the website does.
export function wantTheLastPlaces() {
  const traveler = travelers[exec.vu.idInTest - 1];
  const key = `load-${uuid()}`;
  sleep(Math.max(0, 5 - (Date.now() - exec.scenario.startTime) / 1000)); // all are here first
  const started = Date.now();
  for (let tries = 0; tries < 20; tries++) {
    const answer = book(wanted, traveler, key);
    if (answer.status !== 503) break;
    sleep(Number(answer.headers["Retry-After"] || 1) + Math.random());
  }
  waited.add(Date.now() - started);
}
