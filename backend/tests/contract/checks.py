import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from httpx import Response

from scripts.export_openapi import build_openapi


@lru_cache
def operations() -> list[tuple[str, re.Pattern[str], dict[str, Any]]]:
    found = [
        (method.upper(), path, operation)
        for path, item in build_openapi()["paths"].items()
        for method, operation in item.items()
    ]
    found.sort(key=lambda o: o[1].count("{"))  # /tours/mine before /tours/{tour_id}
    return [(m, re.compile(re.sub(r"\{[^}]+\}", "[^/]+", p) + "$"), o) for m, p, o in found]


def undocumented(method: str, path: str, status: int, body: Callable[[], Any]) -> str | None:
    """A complaint when an operation answers with an error its documentation leaves out."""
    if status < 400 or status == 500:
        return None
    for known, pattern, operation in operations():
        if known == method and pattern.match(path):
            code = body()["error"]["code"]
            documented = operation["responses"].get(str(status), {}).get("x-error-codes", [])
            return None if code in documented else f"{method} {path}: {status} {code}"
    return None


async def check_documented(response: Response) -> None:
    if response.status_code >= 400:
        await response.aread()
        request = response.request
        problem = undocumented(
            request.method, request.url.path, response.status_code, response.json
        )
        assert problem is None, f"not in the API documentation: {problem}"
