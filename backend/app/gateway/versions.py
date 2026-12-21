"""API versions and deprecation (GW§6.10)."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import format_datetime
from typing import Any, Literal

from fastapi import Depends, Request

from app.gateway.routes import add_header


@dataclass(frozen=True)
class ApiVersion:
    name: str  # "v1"
    status: Literal["current", "deprecated", "retired"] = "current"
    sunset: date | None = None
    link: str | None = None

    @property
    def prefix(self) -> str:
        return f"/api/{self.name}"


def _http_date(day: date) -> str:
    return format_datetime(datetime(day.year, day.month, day.day, tzinfo=UTC), usegmt=True)


def deprecated(sunset: date, link: str | None = None) -> Any:
    """A route (or a whole router, in its dependencies) that will go away: its answers carry
    `Deprecation`, `Sunset` and `Link` headers, and the access log names the version."""

    async def _deprecated(request: Request) -> None:
        add_header(request, "Deprecation", "true")
        add_header(request, "Sunset", _http_date(sunset))
        if link:
            add_header(request, "Link", f'<{link}>; rel="deprecation"')
        request.scope.setdefault("state", {})["version"] = "deprecated"

    _deprecated.gateway_deprecated = (sunset, link)  # type: ignore[attr-defined]
    return Depends(_deprecated)


def version_marker(version: ApiVersion) -> Any:
    """Names the version in the access log; adds deprecation headers when it is deprecated."""

    async def _version(request: Request) -> None:
        request.scope.setdefault("state", {})["version"] = version.name
        if version.status != "current" and version.sunset is not None:
            add_header(request, "Deprecation", "true")
            add_header(request, "Sunset", _http_date(version.sunset))
            if version.link:
                add_header(request, "Link", f'<{version.link}>; rel="deprecation"')

    return Depends(_version)
