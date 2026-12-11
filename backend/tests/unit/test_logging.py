from app.core.logging import mask_email


def test_mask_email() -> None:
    assert mask_email("ahmed@example.com") == "a***@example.com"


def test_mask_email_without_at_sign() -> None:
    assert mask_email("garbage") == "***"
