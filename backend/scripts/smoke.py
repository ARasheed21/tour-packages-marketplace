"""The short test after a deploy: does this website, with its API, do what people come for?

    python scripts/smoke.py https://… --api https://… --version 1a2b3c… --wait 900 [--write]

It first waits until both run the given commit, then reads: tours, one tour, its dates, a search.
With --write it also makes an account, signs in, books and cancels. That is for staging and for a
developer's machine only, and refused elsewhere.

Python's standard library only, so that a workflow can run it without installing anything. It
prints which step failed, never what an answer holds."""

import argparse
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode, urlsplit

LOCAL = ("localhost", "127.0.0.1", "::1")
# The only hosted addresses it may write to.
STAGING = ("tour-packages-staging.ara4eed21.workers.dev",)
VERSION_LENGTH = 12
SEARCH_LENGTH = 100
PAUSE_SECONDS = 10
# How often a read is tried. A sleeping server answers 502 at first, and just after a deploy a place
# of Cloudflare's that doesn't have the website yet answers 404. A real fault stays.
TRIES = 4


class Failed(Exception):
    """Something is wrong. The text is safe to print."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """--write was allowed for one address, so nothing may lead to another one."""

    def redirect_request(self, *_: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def call(
    url: str, body: dict[str, Any] | None = None, token: str | None = None, timeout: float = 40
) -> tuple[int, str]:
    """The status and the text. Status 0: no answer."""
    request = urllib.request.Request(url, method="GET" if body is None else "POST")  # noqa: S310
    # Cloudflare turns Python's own name away.
    request.add_header("User-Agent", "tour-packages-smoke")
    if body is not None:
        request.data = json.dumps(body).encode()
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with _opener.open(request, timeout=timeout) as answer:
            return answer.status, answer.read().decode(errors="replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read().decode(errors="replace")
    except (OSError, ValueError):  # no connection, a time limit, half an answer
        return 0, ""


def api_version(api: str) -> str | None:
    status, text = call(f"{api}/health", timeout=15)
    try:
        return json.loads(text).get("version") if status == 200 else None
    except (ValueError, AttributeError):
        return None


def website_version(site: str) -> str | None:
    status, text = call(f"{site}/", timeout=15)
    found = re.search(r'<meta name="app-version" content="([0-9a-f]+)"', text)
    return found[1] if status == 200 and found else None


def wait_for(
    version: str,
    running: dict[str, Callable[[], str | None]],
    seconds: float,
    pause: float = PAUSE_SECONDS,
) -> None:
    """Until each of them runs this version."""
    wanted = version[:VERSION_LENGTH]
    started = time.monotonic()
    missing = dict(running)
    while True:
        seen = {name: ask() for name, ask in missing.items()}
        for name, found in seen.items():
            if found == wanted:
                print(f"ok  {name} runs {wanted} after {time.monotonic() - started:.0f} s")
                del missing[name]
        if not missing:
            return
        if time.monotonic() - started >= seconds:
            still = ", ".join(f"{name} runs {seen[name] or 'no known one'}" for name in missing)
            raise Failed(f"{wanted} is not live after {seconds:.0f} s: {still}")
        time.sleep(pause)


class Visitor:
    """Somebody who uses the website's API."""

    def __init__(self, site: str, pause: float = PAUSE_SECONDS) -> None:
        self.api = f"{site}/api/v1"
        self.pause = pause
        self.token: str | None = None

    def get(self, path: str, what: str, **query: str) -> Any:
        # An address nobody asked for before. The website's server keeps public answers for a day,
        # and would give an old one while the API behind it is broken.
        url = f"{self.api}{path}?{urlencode(query | {'smoke': secrets.token_hex(8)})}"
        status, text = 0, ""
        for turn in range(TRIES):
            if turn:
                time.sleep(self.pause)
            status, text = call(url, token=self.token)
            if status == 200:
                break
            if turn < TRIES - 1:
                print(f"..  {what}: {status or 'no answer'}, trying again")
        return self._answer(status, text, 200, what)

    def post(self, path: str, body: dict[str, Any], expected: int, what: str) -> Any:
        """Sent once: a second try could do it twice."""
        status, text = call(self.api + path, body, self.token)
        return self._answer(status, text, expected, what)

    def _answer(self, status: int, text: str, expected: int, what: str) -> Any:
        if status != expected:
            raise Failed(f"{what}: {status or 'no answer'} instead of {expected}")
        try:
            return json.loads(text)
        except ValueError:
            raise Failed(f"{what}: the answer isn't JSON") from None


def check(right: bool, problem: str) -> None:
    if not right:
        raise Failed(problem)


def words(title: str) -> str:
    """The title, or its first words: a search takes 100 characters, and a title may be longer."""
    if len(title) <= SEARCH_LENGTH:
        return title
    return title[: SEARCH_LENGTH + 1].rsplit(" ", 1)[0][:SEARCH_LENGTH]


def read(visitor: Visitor) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """What every visitor does. Gives a tour and a date that can be booked, if there is one."""
    tours = visitor.get("/tours", "the list of tours", limit="50")["items"]
    check(bool(tours), "the list of tours is empty")
    print(f"ok  {len(tours)} tours")

    first = tours[0]
    check(
        visitor.get(f"/tours/{first['id']}", "the page of a tour")["title"] == first["title"],
        "the page of a tour shows another one",
    )
    print("ok  the page of a tour")

    # The first one's own title must find it.
    found = visitor.get("/tours", "a search", q=words(first["title"]), limit="50")["items"]
    check(first["id"] in [tour["id"] for tour in found], "a search for a tour's title misses it")
    print("ok  a search")

    for tour in tours:
        dates = visitor.get(f"/tours/{tour['id']}/dates", "the dates of a tour")
        free = [date for date in dates if date["available_capacity"] > 0]
        if free:
            print("ok  the dates of a tour")
            return tour, free[-1]  # the last one, which nobody misses for a minute
    return None


def book(visitor: Visitor, tour: dict[str, Any], date: dict[str, Any]) -> None:
    """A new traveler books and cancels."""
    email = f"smoke-{secrets.token_hex(8)}@example.com"
    password = secrets.token_urlsafe(18)
    account = {"account_type": "traveler", "name": "Smoke Test", "email": email}
    visitor.post("/auth/register", account | {"password": password}, 201, "signing up")
    signed_in = visitor.post(
        "/auth/login", {"email": email, "password": password}, 200, "signing in"
    )
    visitor.token = signed_in["access_token"]
    print("ok  signed up and in")

    order = {
        "tour_id": tour["id"],
        "tour_date_id": date["id"],
        "number_of_travelers": 1,
        "contact_name": "Smoke Test",
        "contact_email": email,
    }
    booking = visitor.post("/bookings", order, 201, "booking")
    try:
        mine = visitor.get("/me/bookings", "the traveler's bookings")["items"]
        check([b["id"] for b in mine] == [booking["id"]], "the traveler doesn't see the booking")
        print("ok  booked")
    finally:  # also when it isn't there: the place must be free again
        path = f"/bookings/{booking['id']}/cancel"
        cancelled = visitor.post(path, {}, 200, "cancelling")
    check(cancelled["status"] == "cancelled", "the cancelled booking isn't cancelled")
    print("ok  cancelled")


def may_write(site: str) -> bool:
    parts = urlsplit(site)
    if parts.hostname in LOCAL:
        return True
    return parts.scheme == "https" and parts.hostname in STAGING


def address(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise argparse.ArgumentTypeError("must start with https://")
    return value.rstrip("/")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])  # type: ignore[union-attr]
    parser.add_argument("site", type=address, help="the website")
    parser.add_argument("--api", type=address, help="the API's own address, for its version")
    parser.add_argument("--version", help="the commit that both have to run")
    parser.add_argument("--wait", type=float, default=0, help="seconds to wait for it")
    parser.add_argument("--write", action="store_true", help="also book (staging only)")
    given = parser.parse_args(arguments)
    if given.write and not may_write(given.site):
        print("--write is only for staging and this machine.", file=sys.stderr)
        return 2
    if given.version and not re.fullmatch(r"[0-9a-f]{12,40}", given.version):
        print("--version must be a commit, 12 characters or more.", file=sys.stderr)
        return 2
    try:
        if given.version:
            running = {"the website": lambda: website_version(given.site)}
            if given.api:
                running["the API"] = lambda: api_version(given.api)
            wait_for(given.version, running, given.wait)
        visitor = Visitor(given.site)
        bookable = read(visitor)
        if given.write:
            if bookable is None:
                raise Failed("no tour has a date with a free place")
            book(visitor, *bookable)
    except Failed as problem:
        print(f"FAILED  {problem}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, IndexError) as problem:
        # The answer had another shape. Its text could quote the answer.
        print(f"FAILED  an answer looks different: {type(problem).__name__}", file=sys.stderr)
        return 1
    print("Everything works.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
