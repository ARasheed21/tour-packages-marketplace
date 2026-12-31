from fastapi import FastAPI
from httpx import AsyncClient


async def test_health_returns_ok(client: AsyncClient) -> None:
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_health_says_which_commit_runs(app: FastAPI, client: AsyncClient) -> None:
    before = app.state.settings
    commit = {"railway_git_commit_sha": "0123456789abcdef" * 2}
    app.state.settings = before.model_copy(update=commit)
    try:
        r = await client.get("/health")
    finally:
        app.state.settings = before
    assert r.json() == {"status": "ok", "version": "0123456789ab"}
