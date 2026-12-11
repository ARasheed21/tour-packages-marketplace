from fastapi import FastAPI
from httpx import AsyncClient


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
