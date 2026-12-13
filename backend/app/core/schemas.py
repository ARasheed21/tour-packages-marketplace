from typing import Annotated, Any, ClassVar

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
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
