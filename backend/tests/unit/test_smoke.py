"""The short test after a deploy, against a small website of its own. Against the real API it runs
in CI (the job `rollback`)."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from scripts import smoke

COMMIT = "0123456789ab" + "c" * 28
TOUR = {"id": "t1", "title": "Pyramids"}
FULL = {"id": "d0", "available_capacity": 0}
FREE = {"id": "d1", "available_capacity": 3}


class Site:
    """Answers by path, without what follows the question mark. A list: one after the other."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.answers: dict[str, Any] = {
            "/": (200, f'<meta name="app-version" content="{COMMIT[:12]}">'),
            "/health": (200, {"status": "ok", "version": COMMIT[:12]}),
            "/api/v1/tours": (200, {"items": [TOUR]}),
            "/api/v1/tours/t1": (200, TOUR),
            "/api/v1/tours/t1/dates": (200, [FULL, FREE]),
            "/api/v1/auth/register": (201, {}),
            "/api/v1/auth/login": (200, {"access_token": "token"}),
            "/api/v1/bookings": (201, {"id": "b1"}),
            "/api/v1/me/bookings": (200, {"items": [{"id": "b1"}]}),
            "/api/v1/bookings/b1/cancel": (200, {"status": "cancelled"}),
        }
        self.url = ""

    def answer(self, method: str, target: str) -> tuple[int, str]:
        self.asked.append((method, target))
        found = self.answers.get(target.split("?")[0], (404, {}))
        if isinstance(found, list):
            found = found.pop(0) if len(found) > 1 else found[0]
        status, body = found
        return status, body if isinstance(body, str) else json.dumps(body)

    def paths(self, method: str) -> list[str]:
        return [target.split("?")[0] for verb, target in self.asked if verb == method]


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:

    monkeypatch.setattr(smoke.Visitor.__init__, "__defaults__", (0,))
    monkeypatch.setattr(smoke.wait_for, "__defaults__", (0.01,))
    found = Site()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            status, body = found.answer(self.command, self.path)
            self.send_response(status)
            if status == 302:
                self.send_header("Location", body)
            self.end_headers()
            self.wfile.write(body.encode())

        do_POST = do_GET

        def log_message(self, *_: Any) -> None: ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    found.url = f"http://127.0.0.1:{server.server_port}"
    yield found
    server.shutdown()
    server.server_close()


def run(site: Site, *more: str) -> int:
    return smoke.main([site.url, "--api", site.url, "--version", COMMIT, *more])


def test_everything_works(site: Site) -> None:
    assert run(site, "--write") == 0
    assert site.paths("POST")[-1] == "/api/v1/bookings/b1/cancel"


def test_without_write_it_only_reads(site: Site) -> None:
    assert run(site) == 0
    assert site.paths("POST") == []


def test_no_answer_can_come_from_the_edges_memory(site: Site) -> None:
    run(site)
    run(site)
    asked = [target for _, target in site.asked if "/api/" in target]
    assert len(asked) == len(set(asked))


def test_it_waits_for_the_new_version(site: Site) -> None:
    old = (200, {"status": "ok", "version": "f" * 12})
    # Asleep, then the version before, then the new one.
    site.answers["/health"] = [(502, ""), old, site.answers["/health"]]
    assert run(site, "--wait", "20") == 0


@pytest.mark.parametrize(
    "health", [(200, {"status": "ok"}), (200, "[]"), (200, "<html>"), (500, "")]
)
def test_another_version_fails(site: Site, health: tuple[int, Any]) -> None:
    site.answers["/health"] = health
    assert run(site) == 1
    assert site.paths("GET").count("/api/v1/tours") == 0


def test_an_older_website_fails(site: Site) -> None:
    site.answers["/"] = (200, '<meta name="app-version" content="ffffffffffff">')
    assert run(site) == 1


def test_a_server_that_wakes_up_is_asked_again(site: Site) -> None:
    site.answers["/api/v1/tours"] = [(502, ""), (503, ""), site.answers["/api/v1/tours"]]
    assert run(site) == 0


@pytest.mark.parametrize(
    ("path", "answer"),
    [
        ("/api/v1/tours", (200, {"items": []})),
        ("/api/v1/tours", (500, {})),
        ("/api/v1/tours", (200, "<html>")),
        ("/api/v1/tours", (200, {"other": 1})),
        ("/api/v1/tours/t1", (200, {"title": "Another one"})),
        ("/api/v1/tours/t1/dates", (200, [FULL])),
        ("/api/v1/auth/login", (401, {})),
        ("/api/v1/bookings", (500, {})),
        ("/api/v1/me/bookings", (200, {"items": []})),
        ("/api/v1/bookings/b1/cancel", (200, {"status": "pending"})),
    ],
)
def test_a_wrong_answer_fails(site: Site, path: str, answer: tuple[int, Any]) -> None:
    site.answers[path] = answer
    assert run(site, "--write") == 1


def test_a_place_that_doesnt_have_the_website_yet_is_asked_again(
    site: Site, capsys: pytest.CaptureFixture[str]
) -> None:
    site.answers["/api/v1/tours/t1"] = [(404, "nothing here"), (200, TOUR)]
    assert run(site) == 0
    assert "404, trying again" in capsys.readouterr().out


def test_a_search_that_finds_something_else_fails(site: Site) -> None:
    right = site.answers["/api/v1/tours"]
    site.answers["/api/v1/tours"] = [right, (200, {"items": [{"id": "t2", "title": "Luxor"}]})]
    assert run(site) == 1


@pytest.mark.parametrize(
    ("title", "searched"),
    [
        ("Pyramids", "Pyramids"),
        ("x" * 100, "x" * 100),
        ("a " + "x" * 98 + " b", "a " + "x" * 98),
        ("word " * 30, ("word " * 20).strip()),
        ("x" * 160, "x" * 100),
    ],
)
def test_a_long_title_is_searched_by_its_first_words(title: str, searched: str) -> None:
    assert smoke.words(title) == searched


def test_a_booking_that_isnt_shown_is_still_cancelled(site: Site) -> None:
    site.answers["/api/v1/me/bookings"] = (200, {"items": []})
    assert run(site, "--write") == 1
    assert "/api/v1/bookings/b1/cancel" in site.paths("POST")


def test_it_doesnt_follow_to_another_address(site: Site) -> None:
    site.answers["/api/v1/auth/register"] = (302, "https://example.com/")
    assert run(site, "--write") == 1


@pytest.mark.parametrize(
    ("address", "allowed"),
    [
        ("https://tour-packages-staging.ara4eed21.workers.dev", True),
        ("http://localhost:8788", True),
        ("https://tour-packages.ara4eed21.workers.dev", False),
        ("https://tour-packages-marketplace-production.up.railway.app", False),
        ("https://tour-packages-staging.ara4eed21.workers.dev.example.com", False),
        ("https://localhost@tour-packages.ara4eed21.workers.dev", False),
        ("http://tour-packages-staging.ara4eed21.workers.dev", False),
    ],
)
def test_it_only_books_on_staging(address: str, allowed: bool) -> None:
    assert smoke.may_write(address) is allowed


def test_the_live_site_is_refused_before_anything_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke, "call", None)
    assert smoke.main(["https://tour-packages.ara4eed21.workers.dev", "--write"]) == 2
