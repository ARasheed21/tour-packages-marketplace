"""The media API in proxy mode (local disk), as the website and other clients use it."""

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.contracts.media import MB
from app.core.clock import utc_now
from app.modules.media.models import Media
from app.modules.users.models import ApprovalStatus, User, UserRole
from tests.conftest import Drain
from tests.factories import make_media, make_provider, make_tour, make_user
from tests.helpers import auth_headers, image_bytes

UPLOADS = "/api/v1/media/uploads"
MEDIA = "/api/v1/media"


@pytest.fixture
async def provider(db_session: AsyncSession) -> User:
    return await make_provider(db_session)


def _body(data: bytes, **values: Any) -> dict[str, Any]:
    return {
        "purpose": "tour_photo",
        "filename": "IMG_0001.jpg",
        "content_type": "image/jpeg",
        "size_bytes": len(data),
    } | values


async def _create(
    client: AsyncClient, user: User, data: bytes, key: str | None = None, **values: Any
) -> Response:
    headers = auth_headers(user) | ({"Idempotency-Key": key} if key else {})
    return await client.post(UPLOADS, headers=headers, json=_body(data, **values))


async def _upload(client: AsyncClient, user: User, data: bytes, **values: Any) -> dict[str, Any]:
    """Create, send through the API, and return the item as complete answers it."""
    created = await _create(client, user, data, **values)
    assert created.status_code == 201, created.text
    upload = created.json()["upload"]
    r = await client.put(upload["url"], headers=auth_headers(user), content=data)
    assert r.status_code == 202, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_the_whole_flow(
    client: AsyncClient, provider: User, drain: Drain, media_root: Path
) -> None:
    data = image_bytes(size=(1600, 1200))
    created = await _create(client, provider, data)
    assert created.status_code == 201, created.text
    body = created.json()
    media_id = body["media_id"]
    assert body["upload"] | {"expires_at": None} == {
        "mode": "proxy",
        "method": "PUT",
        "url": f"/api/v1/media/{media_id}/content",
        "fields": {},
        "expires_at": None,
    }
    pending = await client.get(f"{MEDIA}/{media_id}", headers=auth_headers(provider))
    assert (pending.json()["status"], pending.json()["urls"]) == ("pending", {})

    r = await client.put(body["upload"]["url"], headers=auth_headers(provider), content=data)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "uploaded"

    assert (await drain())["media"] == 1
    item = (await client.get(f"{MEDIA}/{media_id}", headers=auth_headers(provider))).json()
    assert item["status"] == "ready", item
    assert (item["width"], item["height"], item["content_type"]) == (1600, 1200, "image/webp")
    assert set(item["urls"]) == {"thumb", "medium", "large"}
    assert item["attached"] is False and item["error_code"] is None
    for url in item["urls"].values():
        served = await client.get(url)
        assert served.status_code == 200 and served.headers["content-type"] == "image/webp"
    stored = sorted(p.relative_to(media_root).parts[0] for p in media_root.rglob("*.webp"))  # noqa: ASYNC240
    assert stored == ["m", "m", "m"]


async def test_the_raw_upload_is_private_and_gone_after_processing(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, provider: User, drain: Drain
) -> None:
    private_root = Path(app.state.private_storage.root)
    item = await _upload(client, provider, image_bytes())
    row = await db_session.get(Media, item["id"])
    assert row is not None and row.raw_key == f"raw/{item['id']}"
    assert (private_root / row.raw_key).is_file()
    await drain()
    await db_session.refresh(row)
    assert row.status == "ready" and row.raw_key is None
    assert not (private_root / f"raw/{item['id']}").exists()


async def test_complete_checks_the_file(
    app: FastAPI, client: AsyncClient, provider: User, drain: Drain
) -> None:
    data = image_bytes()
    media_id = (await _create(client, provider, data)).json()["media_id"]
    complete = f"{MEDIA}/{media_id}/complete"
    r = await client.post(complete, headers=auth_headers(provider))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_NOT_UPLOADED")
    # A file of another size than announced is thrown away; the upload can be tried again.
    await app.state.private_storage.save(f"raw/{media_id}", data + b"x")
    r = await client.post(complete, headers=auth_headers(provider))
    assert (r.status_code, r.json()["error"]["code"]) == (422, "MEDIA_SIZE_MISMATCH")
    assert r.json()["error"]["details"] == {"declared": len(data), "received": len(data) + 1}
    assert await app.state.private_storage.head(f"raw/{media_id}") is None
    await app.state.private_storage.save(f"raw/{media_id}", data)
    first = await client.post(complete, headers=auth_headers(provider))
    again = await client.post(complete, headers=auth_headers(provider))
    assert first.status_code == again.status_code == 202
    assert first.json()["status"] == again.json()["status"] == "uploaded"


async def test_what_is_refused_up_front(client: AsyncClient, provider: User) -> None:
    data = image_bytes()
    cases = [
        ({"content_type": "image/svg+xml"}, 415, "MEDIA_TYPE_NOT_ALLOWED"),
        ({"content_type": "application/pdf"}, 415, "MEDIA_TYPE_NOT_ALLOWED"),
        ({"size_bytes": 10 * MB + 1}, 413, "MEDIA_TOO_LARGE"),
        ({"purpose": "nonsense"}, 422, "MEDIA_WRONG_PURPOSE"),
        ({"purpose": "Not A Purpose"}, 422, "VALIDATION_ERROR"),
        ({"size_bytes": 0}, 422, "VALIDATION_ERROR"),
    ]
    for values, status, code in cases:
        r = await _create(client, provider, data, **values)
        assert (r.status_code, r.json()["error"]["code"]) == (status, code), values
    ok = await _create(client, provider, data, size_bytes=10 * MB, content_type="IMAGE/PNG")
    assert ok.status_code == 201, ok.text


@pytest.mark.parametrize(
    ("role", "approval", "purpose", "allowed"),
    [
        (UserRole.traveler, None, "tour_photo", False),
        (UserRole.provider, ApprovalStatus.pending, "tour_photo", False),
        (UserRole.provider, ApprovalStatus.pending, "provider_logo", True),
        # No feature uses these yet.
        (UserRole.provider, ApprovalStatus.approved, "document", False),
        (UserRole.traveler, None, "avatar", False),
        (UserRole.traveler, None, "review_photo", False),
        (UserRole.admin, None, "avatar", False),
    ],
)
async def test_who_may_upload_what(
    client: AsyncClient,
    db_session: AsyncSession,
    role: UserRole,
    approval: ApprovalStatus | None,
    purpose: str,
    allowed: bool,
) -> None:
    if role is UserRole.provider:
        assert approval is not None
        user = await make_provider(db_session, approval_status=approval)
    else:
        user = await make_user(db_session, role=role)
    content_type = "application/pdf" if purpose == "document" else "image/jpeg"
    r = await _create(client, user, b"x" * 100, purpose=purpose, content_type=content_type)
    if allowed:
        assert r.status_code == 201, r.text
    else:
        assert (r.status_code, r.json()["error"]["code"]) == (403, "FORBIDDEN")


async def test_the_same_key_gives_the_same_item(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    data = image_bytes()
    first = await _create(client, provider, data, key="abc")
    again = await _create(client, provider, data, key="abc")
    assert first.status_code == again.status_code == 201
    assert first.json()["media_id"] == again.json()["media_id"]
    other = await _create(client, provider, data, key="abc", filename="other.jpg")
    assert (other.status_code, other.json()["error"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    # Another user's key is theirs alone.
    someone = await make_provider(db_session)
    theirs = await _create(client, someone, data, key="abc")
    assert theirs.json()["media_id"] != first.json()["media_id"]
    # After an hour the key is free again.
    row = await db_session.get(Media, first.json()["media_id"])
    assert row is not None
    row.created_at = utc_now() - timedelta(hours=2)
    await db_session.flush()
    later = await _create(client, provider, data, key="abc")
    assert later.status_code == 201 and later.json()["media_id"] != first.json()["media_id"]


async def test_the_quota(client: AsyncClient, db_session: AsyncSession, provider: User) -> None:
    await make_media(db_session, provider, size_bytes=500 * MB - 1000)
    await make_media(db_session, provider, status="failed", size_bytes=100 * MB)  # not counted
    await make_media(db_session, provider, purpose="avatar", size_bytes=10 * MB)  # another quota
    assert (await _create(client, provider, b"x" * 1000)).status_code == 201
    r = await _create(client, provider, b"x")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_QUOTA_EXCEEDED")
    assert r.json()["error"]["details"] == {"quota_bytes": 500 * MB, "used_bytes": 500 * MB}


async def test_the_quota_counts_what_may_still_take_space(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    now = utc_now()
    # Removed, but its files wait for the cleanup.
    await make_media(
        db_session, provider, status="deleted", size_bytes=100 * MB, expires_at=now, raw_key=None
    )
    # Made small already, but the form may bring the announced size again.
    await make_media(db_session, provider, size_bytes=MB, declared_size=300 * MB)
    # Older: only what is stored.
    await make_media(
        db_session,
        provider,
        size_bytes=100 * MB,
        declared_size=400 * MB,
        created_at=now - timedelta(hours=2),
    )
    r = await _create(client, provider, b"x")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_QUOTA_EXCEEDED")
    assert r.json()["error"]["details"]["used_bytes"] == 500 * MB


async def test_no_uploads_when_the_storage_is_nearly_full(
    app: FastAPI, client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    app.state.media.budget_bytes = 100 * MB
    someone = await make_provider(db_session)
    await make_media(db_session, someone, size_bytes=90 * MB)
    r = await _create(client, provider, b"x")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_STORAGE_FULL")
    # The bank confirmations of admins still have room.
    admin = await make_user(db_session, role=UserRole.admin)
    r = await _create(client, admin, b"x", purpose="payout_proof", content_type="application/pdf")
    assert r.status_code == 201


async def test_a_finished_upload_gives_no_second_form(
    client: AsyncClient, provider: User, drain: Drain
) -> None:
    data = image_bytes()
    first = await _create(client, provider, data, key="abc")
    await client.put(first.json()["upload"]["url"], headers=auth_headers(provider), content=data)
    again = await _create(client, provider, data, key="abc")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")


async def test_items_of_others_do_not_exist(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    item = await make_media(db_session, provider, status="pending")
    other = await make_provider(db_session)
    for method, path in (
        ("GET", f"{MEDIA}/{item.id}"),
        ("POST", f"{MEDIA}/{item.id}/complete"),
        ("PUT", f"{MEDIA}/{item.id}/content"),
        ("DELETE", f"{MEDIA}/{item.id}"),
        ("GET", f"{MEDIA}/{uuid7()}"),
    ):
        r = await client.request(method, path, headers=auth_headers(other), content=b"x")
        assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND"), path
    admin = await make_user(db_session, role=UserRole.admin)
    seen = await client.get(f"{MEDIA}/{item.id}", headers=auth_headers(admin))
    assert seen.status_code == 200


async def test_delete(client: AsyncClient, db_session: AsyncSession, provider: User) -> None:
    loose = await make_media(db_session, provider)
    used = await make_media(
        db_session, provider, attached_type="tour", attached_id=uuid7(), attached_at=utc_now()
    )
    h = auth_headers(provider)
    r = await client.delete(f"{MEDIA}/{used.id}", headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_ALREADY_ATTACHED")
    assert (await client.delete(f"{MEDIA}/{loose.id}", headers=h)).status_code == 204
    assert (await client.delete(f"{MEDIA}/{loose.id}", headers=h)).status_code == 204
    assert (await client.get(f"{MEDIA}/{loose.id}", headers=h)).status_code == 404
    await db_session.refresh(loose)
    assert loose.status == "deleted" and loose.expires_at is not None


async def test_the_proxy_upload_size_limit(
    app: FastAPI, client: AsyncClient, provider: User
) -> None:
    data = b"x" * 100
    created = await _create(client, provider, data, purpose="provider_logo")
    url = created.json()["upload"]["url"]
    big = b"x" * (5 * MB + 1)  # a logo takes 5 MB
    r = await client.put(url, headers=auth_headers(provider), content=big)
    assert (r.status_code, r.json()["error"]["code"]) == (413, "MEDIA_TOO_LARGE")
    huge = b"x" * (10 * MB + 65_537)  # over every purpose: the middleware stops it
    r = await client.put(url, headers=auth_headers(provider), content=huge)
    assert (r.status_code, r.json()["error"]["code"]) == (413, "PAYLOAD_TOO_LARGE")


async def test_direct_mode_takes_no_file_through_the_api(
    app: FastAPI, client: AsyncClient, provider: User
) -> None:
    created = await _create(client, provider, b"x")
    app.state.media.mode = "direct"
    url = created.json()["upload"]["url"]
    r = await client.put(url, headers=auth_headers(provider), content=b"x")
    assert r.status_code == 404


async def test_a_slow_file_holds_no_connection(
    client: AsyncClient, db_session: AsyncSession, provider: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = await _create(client, provider, b"xy")
    events: list[str] = []
    commit = db_session.commit

    async def watched() -> None:
        events.append("commit")
        await commit()

    async def body() -> AsyncIterator[bytes]:
        for part in (b"x", b"y"):
            events.append("body")
            yield part

    monkeypatch.setattr(db_session, "commit", watched)
    url = created.json()["upload"]["url"]
    r = await client.put(url, headers=auth_headers(provider), content=body())
    assert r.status_code == 202, r.text
    # httpx's test transport sends each part only when the API asks for it.
    assert events[:3] == ["commit", "body", "body"]


async def test_a_bad_file_fails_with_a_reason(
    client: AsyncClient, db_session: AsyncSession, provider: User, drain: Drain
) -> None:
    item = await _upload(client, provider, b"<html><script>alert(1)</script></html>")
    await drain()
    failed = (await client.get(f"{MEDIA}/{item['id']}", headers=auth_headers(provider))).json()
    assert (failed["status"], failed["error_code"], failed["urls"]) == (
        "failed",
        "unsupported_content",
        {},
    )


async def test_documents_are_private_and_download(
    client: AsyncClient, db_session: AsyncSession, drain: Drain, media_root: Path
) -> None:
    admin = await make_user(db_session, role=UserRole.admin)
    pdf = b"%PDF-1.4\n%fake but signed\n"
    item = await _upload(
        client,
        admin,
        pdf,
        purpose="payout_proof",
        content_type="application/pdf",
        filename="Licence 2026.pdf",
    )
    await drain()
    view = (await client.get(f"{MEDIA}/{item['id']}", headers=auth_headers(admin))).json()
    assert view["status"] == "ready", view
    link = view["urls"]["file"]
    assert "/media-private/d/" in link and "sig=" in link
    served = await client.get(link)
    assert served.status_code == 200 and served.content == pdf
    assert served.headers["content-disposition"].startswith(
        'attachment; filename="Licence 2026.pdf"'
    )
    assert served.headers["cache-control"] == "private, no-store"
    tampered = link.replace("exp=", "exp=9")
    assert (await client.get(tampered)).status_code == 404
    assert (await client.get(urlsplit(link).path)).status_code == 404  # no signature
    assert not list(media_root.rglob("*.pdf"))  # never in the public store  # noqa: ASYNC240

    fake = await _upload(
        client, admin, b"MZ not a pdf", purpose="payout_proof", content_type="application/pdf"
    )
    await drain()
    failed = (await client.get(f"{MEDIA}/{fake['id']}", headers=auth_headers(admin))).json()
    assert (failed["status"], failed["error_code"]) == ("failed", "unsupported_content")


async def test_the_upload_rate_limit(app: FastAPI, client: AsyncClient, provider: User) -> None:
    from app.gateway import RateLimiter

    app.state.rate_limiter = RateLimiter(enabled=True)
    for _ in range(30):
        await _create(client, provider, b"x", purpose="nonsense")
    r = await _create(client, provider, b"x")
    assert (r.status_code, r.json()["error"]["code"]) == (429, "RATE_LIMITED")


async def test_attaching_through_a_tour(
    client: AsyncClient, db_session: AsyncSession, provider: User, drain: Drain
) -> None:
    tour = await make_tour(db_session, provider, with_image=False)
    url = f"/api/v1/provider/tours/{tour.id}/images"
    h = auth_headers(provider)
    item = await _upload(client, provider, image_bytes(size=(800, 600)))
    r = await client.post(url, headers=h, json={"media_id": item["id"], "alt_text": " Nile "})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_NOT_READY")
    await drain()
    r = await client.post(url, headers=h, json={"media_id": item["id"], "alt_text": " Nile "})
    assert r.status_code == 201, r.text
    image = r.json()
    assert image["media_id"] == item["id"] and image["alt_text"] == "Nile"
    assert set(image["urls"]) == {"thumb", "medium", "large"}
    assert image["url"] == image["urls"]["large"]
    again = await client.post(url, headers=h, json={"media_id": item["id"]})
    assert (again.status_code, again.json()["id"]) == (201, image["id"])  # a retry: the same
    other = await make_tour(db_session, provider, with_image=False)
    r = await client.post(
        f"/api/v1/provider/tours/{other.id}/images", headers=h, json={"media_id": item["id"]}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_ALREADY_ATTACHED")
    view = (await client.get(f"{MEDIA}/{item['id']}", headers=h)).json()
    assert view["attached"] is True
    row = await db_session.get(Media, item["id"])
    assert row is not None and (row.attached_type, row.attached_id) == ("tour", tour.id)
    assert row.expires_at is None

    # The tour pages show every size.
    detail = (await client.get(f"/api/v1/provider/tours/{tour.id}", headers=h)).json()
    assert detail["images"][0]["urls"] == image["urls"]

    avatar = await make_media(db_session, provider, purpose="avatar")
    r = await client.post(url, headers=h, json={"media_id": str(avatar.id)})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "MEDIA_WRONG_PURPOSE")
    foreign = await make_media(db_session, await make_provider(db_session))
    r = await client.post(url, headers=h, json={"media_id": str(foreign.id)})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "NOT_FOUND")
    r = await client.post(url, headers=h, json={"media_id": "nope"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "VALIDATION_ERROR")
    assert r.json()["error"]["details"][0]["field"] == "media_id"
    r = await client.post(url, headers=h, json={"media_id": item["id"], "extra": 1})
    assert r.status_code == 422

    # Removing the photo lets the item go; the cleanup job removes its files.
    gone = await client.delete(f"{url}/{image['id']}", headers=h)
    assert gone.status_code == 204
    await db_session.refresh(row)
    assert row.status == "deleted" and row.attached_type is None


async def test_no_item_is_lost_without_its_files(
    client: AsyncClient, db_session: AsyncSession, provider: User
) -> None:
    """Every ready item names its files; the cleanup job can always find them."""
    await _upload(client, provider, image_bytes())
    rows = (await db_session.execute(select(Media))).scalars().all()
    assert all(r.raw_key for r in rows if r.status == "uploaded")
