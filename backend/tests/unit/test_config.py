from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
from sqlalchemy.engine import make_url

from app.core.config import Settings, normalise_database_url

NEON = "postgresql://u:p%40ss@ep-x.eu-central-1.aws.neon.tech/db?sslmode=require&channel_binding=require"
SECRET = "x" * 40


def _settings(**values: Any) -> Settings:
    defaults: dict[str, Any] = {"database_url": NEON, "jwt_secret": SECRET}
    return Settings(_env_file=None, **(defaults | values))


def test_neon_address_works_with_asyncpg() -> None:
    url = make_url(normalise_database_url(NEON))
    _, options = PGDialect_asyncpg().create_connect_args(url)
    assert url.drivername == "postgresql+asyncpg"
    assert options["ssl"] == "require"
    assert options["password"] == "p@ss"
    assert "sslmode" not in options and "channel_binding" not in options


def test_local_address_is_unchanged() -> None:
    url = "postgresql+asyncpg://tpm:tpm@localhost:5433/tpm"
    assert normalise_database_url(url) == url


def test_broken_address_does_not_repeat_the_password() -> None:
    with pytest.raises(ValidationError) as caught:
        _settings(database_url="postgresql//u:hunter2@host/db")
    assert "DATABASE_URL" in str(caught.value) and "hunter2" not in str(caught.value)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"jwt_secret": "change-me-to-a-long-random-string-of-48-chars"}, "JWT_SECRET"),
        ({"refresh_cookie_secure": False}, "REFRESH_COOKIE_SECURE"),
        ({"database_url": "postgresql://u:p@localhost/db"}, "DATABASE_URL"),
        ({"cors_origins": ["http://localhost:5173"]}, "CORS_ORIGINS"),
        ({"cors_origins": ["*"]}, "CORS_ORIGINS"),
    ],
)
@pytest.mark.parametrize("environment", ["staging", "production"])
def test_unsafe_settings_are_refused_when_hosted(
    environment: str, values: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _settings(environment=environment, **values)
    _settings(environment="local", **values)  # fine on a developer's machine


def test_no_website_may_call_the_api_unless_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CORS_ORIGINS")
    assert _settings(environment="staging").cors_origins == []
    named = _settings(environment="staging", cors_origins=["https://app.example.com"])
    assert named.cors_origins == ["https://app.example.com"]


def test_incomplete_services_are_refused() -> None:
    with pytest.raises(ValidationError, match="S3_ENDPOINT_URL"):
        _settings(s3_bucket="images")
    with pytest.raises(ValidationError, match="EMAIL_FROM"):
        _settings(mailjet_api_key="key", mailjet_secret_key="secret")
    with pytest.raises(ValidationError, match="MAILJET_SECRET_KEY"):
        _settings(mailjet_api_key="key", email_from="no-reply@x.com")
    script = "https://script.google.com/macros/s/abc/exec"
    for values in ({"email_script_url": script}, {"email_script_key": "key"}):
        with pytest.raises(ValidationError, match="together"):
            _settings(**values)
    with pytest.raises(ValidationError, match="EMAIL_SCRIPT_URL"):
        _settings(email_script_url="https://evil.example/exec", email_script_key="key")
    _settings(email_script_url=script, email_script_key="key")


def test_empty_variable_means_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "S3_BUCKET",
        "MAILJET_API_KEY",
        "METRICS_TOKEN",
        "CLIENT_IP_HEADER",
        "PROXY_SECRET",
    ):
        monkeypatch.setenv(name, "")
    settings = _settings()
    assert settings.s3_bucket is settings.mailjet_api_key is settings.metrics_token is None
    assert settings.client_ip_header is settings.proxy_secret is None


def test_short_proxy_secret_is_refused() -> None:
    with pytest.raises(ValidationError, match="PROXY_SECRET"):
        _settings(proxy_secret="short")
    _settings(proxy_secret=SECRET)


def test_short_jobs_token_is_refused() -> None:
    with pytest.raises(ValidationError, match="JOBS_TOKEN"):
        _settings(jobs_token="short")
    assert _settings(jobs_token=SECRET).jobs_token is not None


def test_notification_defaults() -> None:
    settings = _settings(site_url="https://tours.example/")
    assert settings.site_url == "https://tours.example"
    assert settings.email_providers == ["gmail_script", "mailjet"]
    assert settings.notification_email_daily_cap == 50
    with pytest.raises(ValidationError):
        _settings(email_providers=["carrier_pigeon"])
