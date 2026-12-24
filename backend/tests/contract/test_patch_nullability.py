"""PATCH bodies: fields that reject null must not be advertised as nullable."""

from typing import Any

import pytest

from scripts.export_openapi import build_openapi

NON_NULLABLE = {
    "CategoryUpdate": ["name", "slug", "status"],
    "DestinationUpdate": ["name", "slug", "status", "country_code"],
    "ProviderProfileUpdate": ["business_name"],
    "UpdateMeRequest": ["name"],
}
NULLABLE = {
    "CategoryUpdate": ["description"],
    "ProviderProfileUpdate": ["logo_media_id", "phone"],
    "UpdateMeRequest": ["phone"],
}


def _allows_null(prop: dict[str, Any]) -> bool:
    return prop.get("type") == "null" or any(o.get("type") == "null" for o in prop.get("anyOf", []))


@pytest.mark.parametrize(("model", "fields"), NON_NULLABLE.items())
def test_non_nullable_fields(model: str, fields: list[str]) -> None:
    props = build_openapi()["components"]["schemas"][model]["properties"]
    for field in fields:
        assert not _allows_null(props[field]), (model, field, props[field])


@pytest.mark.parametrize(("model", "fields"), NULLABLE.items())
def test_nullable_fields_stay_nullable(model: str, fields: list[str]) -> None:
    props = build_openapi()["components"]["schemas"][model]["properties"]
    for field in fields:
        assert _allows_null(props[field]), (model, field)
