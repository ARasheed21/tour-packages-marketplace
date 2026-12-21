"""A short load test against a local API: many requests at once, mixed reads and writes.

    uv run python scripts/load_smoke.py [--url http://localhost:8000] [--requests 200]

Prints the p50/p95 time, how many were shed (503) and how many failed (500). The gateway should
shed under pressure and never answer 500."""

import argparse
import asyncio
import statistics
import time
from collections import Counter

import httpx

PATHS = (
    ("GET", "/api/v1/tours", None),
    ("GET", "/api/v1/categories", None),
    ("GET", "/api/v1/destinations", None),
    ("GET", "/health", None),
    ("POST", "/api/v1/auth/login", {"email": "nobody@example.com", "password": "wrong-pass1"}),
)


async def one(client: httpx.AsyncClient, i: int) -> tuple[int, float]:
    method, path, body = PATHS[i % len(PATHS)]
    started = time.perf_counter()
    try:
        response = await client.request(method, path, json=body)
        status = response.status_code
    except httpx.HTTPError:
        status = 0
    return status, time.perf_counter() - started


async def main(url: str, total: int) -> int:
    limits = httpx.Limits(max_connections=total)
    async with httpx.AsyncClient(base_url=url, timeout=30, limits=limits) as client:
        results = await asyncio.gather(*(one(client, i) for i in range(total)))
    seconds = sorted(s for _, s in results)
    codes = Counter(status for status, _ in results)
    p95 = seconds[int(len(seconds) * 0.95) - 1]
    print(f"requests: {total}")
    print(f"p50: {statistics.median(seconds) * 1000:.0f} ms, p95: {p95 * 1000:.0f} ms")
    print(f"statuses: {dict(sorted(codes.items()))}")
    print(f"shed (503): {codes[503]}, errors (500): {codes[500]}, no answer: {codes[0]}")
    return 1 if codes[500] or codes[0] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--requests", type=int, default=200)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.url, args.requests)))
