import time

import pytest
import structlog
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.errors import MAX_REPORTED_ERRORS


async def test_unknown_route_uses_envelope(client: AsyncClient) -> None:
    r = await client.get("/nope")
    body = r.json()
    assert r.status_code == 404
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["error"]["request_id"] == r.headers["X-Request-ID"]


async def test_generated_request_id_has_prefix(client: AsyncClient) -> None:
    r = await client.get("/health")
    assert r.headers["X-Request-ID"].startswith("req_")


async def test_incoming_request_id_is_echoed(client: AsyncClient) -> None:
    r = await client.get("/health", headers={"X-Request-ID": "req_abc"})
    assert r.headers["X-Request-ID"] == "req_abc"


async def test_malformed_json_is_validation_error(
    client: AsyncClient, app_with_echo_route: FastAPI
) -> None:
    r = await client.post(
        "/_test/echo", content=b"{bad", headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(r.json()["error"]["details"], list)
    assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]


async def test_missing_field_reports_field_name(
    client: AsyncClient, app_with_echo_route: FastAPI
) -> None:
    r = await client.post("/_test/echo", json={})
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["field"] == "value"


async def test_unhandled_exception_is_500_without_trace(
    client: AsyncClient, app_with_boom_route: FastAPI
) -> None:
    r = await client.get("/_test/boom")
    assert r.status_code == 500
    assert r.json()["error"] == {
        "code": "INTERNAL_ERROR",
        "message": "An unexpected error occurred.",
        "details": None,
        "request_id": r.headers["X-Request-ID"],
    }


async def test_wrong_content_type_is_validation_error(
    client: AsyncClient, app_with_echo_route: FastAPI
) -> None:
    r = await client.post("/_test/echo", content=b"value=x", headers={"Content-Type": "text/plain"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert r.json()["error"]["request_id"] == r.headers["X-Request-ID"]


async def test_database_errors_are_logged_without_personal_data(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both SQLAlchemy and PostgreSQL like to quote the values of the row that failed."""
    values = {"email": "victim@example.com", "name": "Secret\nName"}
    stmt = text(
        "INSERT INTO users (id, email, name, password_hash, role, status)"
        " VALUES (gen_random_uuid(), :email, :name, '!', NULL, 'active')"
    )
    async with app.state.engine.connect() as conn:
        try:
            await conn.execute(stmt, values)
        except IntegrityError as exc:
            structlog.get_logger().error("unhandled_exception", exc_info=exc)
    await app.state.engine.dispose()
    out = capsys.readouterr().out
    assert "NotNullViolation" in out and "INSERT INTO users" in out  # still useful
    assert "victim" not in out and "Secret" not in out and "Name" not in out


async def test_a_body_with_many_mistakes_is_answered_quickly(client: AsyncClient) -> None:
    body = {f"k{i}": 1 for i in range(40_000)} | {"account_type": "traveler"}
    started = time.perf_counter()
    r = await client.post("/api/v1/auth/register", json=body)
    took = time.perf_counter() - started
    details = r.json()["error"]["details"]
    assert r.status_code == 422 and len(details) == MAX_REPORTED_ERRORS
    assert not any(d["field"].startswith("traveler") for d in details)
    assert took < 5  # a search per mistake took 17 seconds
