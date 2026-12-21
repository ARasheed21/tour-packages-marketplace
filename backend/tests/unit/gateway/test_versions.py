from datetime import date

from app.gateway import ApiVersion, deprecated, version_marker
from tests.unit.gateway.helpers import bare_app, client


async def test_deprecated_routes_say_so_and_when_they_go() -> None:
    app = bare_app()

    @app.get("/api/v1/old", dependencies=[deprecated(date(2027, 6, 30), "/docs/changes")])
    async def old() -> dict[str, str]:
        return {"ok": "old"}

    async with client(app) as c:
        r = await c.get("/api/v1/old")
        current = await c.get("/api/v1/things")
    assert r.headers["Deprecation"] == "true"
    assert r.headers["Sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"
    assert r.headers["Link"] == '</docs/changes>; rel="deprecation"'
    assert "Deprecation" not in current.headers


async def test_a_deprecated_version_marks_all_its_routes() -> None:
    app = bare_app()
    v0 = ApiVersion("v0", status="deprecated", sunset=date(2027, 1, 31))

    @app.get("/api/v0/thing", dependencies=[version_marker(v0)])
    async def thing() -> dict[str, str]:
        return {"ok": "v0"}

    async with client(app) as c:
        r = await c.get("/api/v0/thing")
    assert r.headers["Sunset"] == "Sun, 31 Jan 2027 00:00:00 GMT"
    assert v0.prefix == "/api/v0"
