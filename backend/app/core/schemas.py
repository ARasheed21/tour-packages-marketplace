import datetime as dt
import re
from typing import Annotated, Any, ClassVar

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
    field_validator,
)


def reject_nul(v: object) -> object:
    """PostgreSQL text cannot hold NUL, so refuse it here instead of failing on write."""
    values = v if isinstance(v, list) else [v]
    if any(isinstance(item, str) and "\x00" in item for item in values):
        raise ValueError("must not contain NUL characters")
    return v


class RequestModel(BaseModel):
    """Base for request bodies: unknown fields are rejected (blocks mass assignment)."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="after")
    @classmethod
    def _reject_nul(cls, v: object) -> object:
        return reject_nul(v)


def _strip_null_from_schema(schema: dict[str, Any], model: type[BaseModel]) -> None:
    nullable: frozenset[str] = getattr(model, "NULLABLE", frozenset())
    for name, prop in schema.get("properties", {}).items():
        options = prop.get("anyOf")
        if name in nullable or not options:
            continue
        kept = [o for o in options if o.get("type") != "null"]
        if len(kept) == 1:
            del prop["anyOf"]
            prop.update(kept[0])
        else:
            prop["anyOf"] = kept


class PatchModel(RequestModel):
    """Partial update body. Omitted fields are left alone; null is accepted only for the
    fields listed in NULLABLE (it clears them) and rejected with 422 for all others."""

    NULLABLE: ClassVar[frozenset[str]] = frozenset()

    model_config = ConfigDict(extra="forbid", json_schema_extra=_strip_null_from_schema)

    @field_validator("*", mode="after")
    @classmethod
    def _reject_null(cls, v: object, info: Any) -> object:
        if v is None and info.field_name not in cls.NULLABLE:
            raise ValueError("cannot be null")
        return v


class ResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


SearchText = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=100), AfterValidator(reject_nul)
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, Field(min_length=8, max_length=128)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=32)]


def dialable(phone: str | None) -> str | None:
    """The number as another system takes it: an optional + and 7 to 15 digits. None for text that
    isn't one, such as "ask at the desk"."""
    if phone is None or not re.fullmatch(r"\s*\+?[\d\s().\-/]+", phone):
        return None
    digits = "".join(str(int(char)) for char in phone if char.isdecimal())  # in any script
    if not 7 <= len(digits) <= 15:
        return None
    return f"+{digits}" if phone.lstrip().startswith("+") else digits


def _dialable(phone: str) -> str:
    if dialable(phone) is None:
        raise ValueError("Enter a phone number, such as +20 100 000 0000.")
    return phone


DialablePhone = Annotated[Phone, AfterValidator(_dialable)]


def _hh_mm(value: dt.time) -> str:
    return value.strftime("%H:%M")


_HH_MM_SCHEMA = {
    "type": "string",
    "pattern": r"^([01][0-9]|2[0-3]):[0-5][0-9]$",
    "examples": ["09:00"],
    "description": "Local time of day, `HH:MM`, in the tour's time zone.",
}


def _whole_minute(value: dt.time) -> dt.time:
    if value.tzinfo is not None:
        raise ValueError("a local time, without a time zone or offset")
    if value.second or value.microsecond:
        raise ValueError("whole minutes only, such as 09:30")
    return value


# A time of day as the clock shows it where the tour is: "09:30", never with an offset.
LocalTime = Annotated[
    dt.time,
    AfterValidator(_whole_minute),
    PlainSerializer(_hh_mm, return_type=str, when_used="json"),
    WithJsonSchema(_HH_MM_SCHEMA),
]
