from typing import Annotated, Literal

from pydantic import Field

from app.core.schemas import RequestModel


def _text(pattern: str, longest: int) -> object:
    return Field(pattern=pattern, max_length=longest)


# Anybody can send these, and they go into the logs. So each is a name from our own code: there is
# no place for a message, an address or an id.
ErrorName = Annotated[str, _text(r"^[A-Z][A-Za-z]*$", 40)]
RoutePattern = Annotated[str, _text(r"^(/|(/([a-z][a-z-]*|:[A-Za-z]+\??|\*))+)$", 120)]
Version = Annotated[str, _text(r"^([0-9a-f]{12}|dev)$", 12)]
Place = Annotated[str, _text(r"^/assets/[A-Za-z0-9_.-]{1,80}\.js:[0-9]{1,7}:[0-9]{1,7}$", 110)]
RequestId = Annotated[str, _text(r"^[A-Za-z0-9._-]+$", 64)]


class WebsiteErrorIn(RequestModel):
    kind: Literal["page", "script", "promise"] = Field(
        description="`page`: a page could not be shown. Else the page is still there: `script`, or "
        "a `promise` nobody waited for."
    )
    name: ErrorName = Field(description="The kind of error.", examples=["TypeError"])
    page: RoutePattern = Field(
        description="The page as the router knows it, not its address.",
        examples=["/tours/:tourId/:slug?"],
    )
    version: Version = Field(description="The commit the website was built from, or `dev`.")
    place: Place | None = Field(
        default=None,
        description="File, line and column.",
        examples=["/assets/TourPage-B1x9.js:10:2417"],
    )
    request_id: RequestId | None = Field(
        default=None, description="The last answer of the API before the error."
    )
