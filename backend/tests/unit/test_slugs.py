import pytest

from app.core.slugs import slugify


def test_simple_name() -> None:
    assert slugify("Desert Safari") == "desert-safari"


def test_accents_and_punctuation() -> None:
    assert slugify("  Café   Paris!! ") == "cafe-paris"


def test_long_names_are_trimmed_cleanly() -> None:
    slug = slugify("a" * 79 + " b" * 50)
    assert len(slug) <= 80
    assert not slug.endswith("-")


def test_empty_result_is_rejected() -> None:
    with pytest.raises(ValueError):
        slugify("!!!")
