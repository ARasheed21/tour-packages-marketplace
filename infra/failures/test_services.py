"""Email, the AI or the photo storage is down. Everything else goes on."""

import io
import ssl
import time
from typing import Any

import httpx
import pytest
from PIL import Image

from lab import BACK_TO_NORMAL, REQUEST_LIMIT, SLACK, TLS, Lab, wait_until


def test_email_down_for_an_hour(lab: Lab) -> None:
    sent = lab.asked("email")
    lab.ways["email"].cut()
    trip, booking = lab.paid()
    failed = "SELECT count(*) FROM notification_deliveries WHERE status = 'failed'"
    wait_until("an email failed", lambda: lab.sql(failed) != "0")
    for _ in range(3):  # it is tried again and again in that hour
        lab.later(hours=0.3)
        lab.tick()
        time.sleep(1)
    assert lab.asked("email") == sent
    assert lab.status(trip, booking) == "accepted"

    # After three failures both services are left alone for 5 minutes. A restart forgets that.
    lab.kill()
    lab.ways["email"].mend()
    lab.later(hours=1)
    lab.start_api()
    wait_until("the emails went out", lambda: lab.asked("email") >= sent + 3)


def test_email_is_silent(lab: Lab) -> None:
    """Whoever books doesn't wait for the email, also while one hangs."""
    sent = lab.asked("email")
    lab.ways["email"].freeze()
    lab.booked()
    sending = "SELECT count(*) FROM notification_deliveries WHERE status = 'sending'"
    wait_until("an email is on its way", lambda: lab.sql(sending) != "0")
    started = time.monotonic()
    lab.booked()
    assert time.monotonic() - started < 3
    assert lab.asked("email") == sent, "it arrived, so nothing was broken"
    lab.kill()
    lab.ways["email"].mend()
    lab.later(hours=1)
    lab.start_api()


@pytest.mark.parametrize(("how", "within"), [("freeze", 7.0), ("cut", 3.0), ("slow", 7.0)])
def test_search_without_the_ai(lab: Lab, how: str, within: float) -> None:
    def search(sentence: str) -> tuple[dict[str, Any], float]:
        started = time.monotonic()
        answer = lab.ask("GET", "/search/tours", params={"q": sentence})
        assert answer.status_code == 200, answer.text
        return answer.json(), time.monotonic() - started

    title = lab.sql("SELECT title FROM tours WHERE status = 'published' ORDER BY id LIMIT 1")
    asked = lab.asked("ai")
    found, _ = search(f"{title} for two people before {how}")
    assert found["mode"] == "full" and lab.asked("ai") > asked, "the AI didn't help before"

    way = lab.ways["ai"]
    way.slow(20_000) if how == "slow" else getattr(way, how)()
    asked = lab.asked("ai")
    found, took = search(f"{title} with a guide {how}")
    assert found["mode"] != "full", "the AI helped, so nothing was broken"
    assert found["items"], "nothing was found by words"
    assert took < within + SLACK, took

    way.mend()
    again = iter(range(100))
    wait_until(
        "the AI helps again",
        lambda: search(f"{title} once more {how} {next(again)}")[0]["mode"] == "full",
        BACK_TO_NORMAL + 10,
    )


def photo() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (400, 300), "teal").save(data, "JPEG")
    return data.getvalue()


@pytest.mark.parametrize("how", ["freeze", "cut"])
def test_photo_storage_down(lab: Lab, how: str) -> None:
    trip = lab.trip()
    provider = trip.date["provider"]
    data = photo()

    def start() -> dict[str, Any]:
        body = {"purpose": "provider_logo", "filename": "logo.jpg", "content_type": "image/jpeg"}
        answer = lab.ask("POST", "/media/uploads", provider, json=body | {"size_bytes": len(data)})
        assert answer.status_code == 201, answer.text
        return dict(answer.json())

    def send(target: dict[str, Any]) -> None:
        """The browser sends the photo to the storage by itself."""
        here = httpx.URL(lab.storage)
        url = httpx.URL(target["url"])
        with httpx.Client(verify=ssl.create_default_context(cafile=TLS / "ca.crt")) as browser:
            browser.post(
                url.copy_with(host=here.host, port=here.port), data=target["fields"],
                files={"file": ("logo.jpg", data, "image/jpeg")}, headers={"Host": url.host},
                extensions={"sni_hostname": url.host},
            ).raise_for_status()  # fmt: skip

    def complete(media: str) -> httpx.Response:
        return lab.ask("POST", f"/media/{media}/complete", provider)

    upload = start()
    send(upload["upload"])
    media = upload["media_id"]

    getattr(lab.ways["storage"], how)()
    started = time.monotonic()
    answer = complete(media)
    assert time.monotonic() - started < REQUEST_LIMIT + SLACK
    assert answer.status_code in (502, 503, 504), answer.text
    assert lab.ask("GET", "/tours").status_code == 200
    lab.booked()

    lab.ways["storage"].mend()
    wait_until("the upload goes on", lambda: complete(media).status_code == 202, BACK_TO_NORMAL)

    def ready() -> bool:
        lab.tick()
        return bool(lab.ask("GET", f"/media/{media}", provider).json()["status"] == "ready")

    wait_until("the photo is ready", ready)
