import os
import re
from datetime import timedelta
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.gateway.identity.tokens import KeyRing, parse_keys

_HEADER_NAME = re.compile(r"[A-Za-z0-9-]+")
_LOCAL_HOSTS = frozenset({None, "", "localhost", "127.0.0.1", "::1"})


def normalise_database_url(url: str) -> str:
    """Accept the address as hosts such as Neon show it, which is meant for libpq.

    asyncpg calls `sslmode` `ssl` and does not know `channel_binding`."""
    try:
        parsed = make_url(url)
    except ArgumentError:
        # Not the original error: it repeats the address, which holds the password.
        raise ValueError("DATABASE_URL is not a database address") from None
    if parsed.drivername in ("postgres", "postgresql"):
        parsed = parsed.set(drivername="postgresql+asyncpg")
    query = dict(parsed.query)
    query.pop("channel_binding", None)
    if (mode := query.pop("sslmode", None)) is not None:
        query.setdefault("ssl", mode)
    return parsed.set(query=query).render_as_string(hide_password=False)


class Settings(BaseSettings):
    # A variable that is set but empty counts as not set.
    # hide_input: a startup error must not print secrets into the host's logs.
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )

    environment: Literal["local", "test", "staging", "production"] = "local"
    database_url: str
    jwt_secret: SecretStr
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 30
    # Optional ring of signing keys, so the secret can change without signing anyone out:
    # [{"kid": "k1", "secret": "...", "status": "current"}, {"kid": "k0", ...}]. Without it,
    # JWT_SECRET is the one key, named k0 (docs/runbooks/deploy.md).
    jwt_keys: SecretStr | None = None
    jwt_issuer: str = "tpm-api"
    jwt_audience: str = "tpm-web"
    # A sign-in ends this many days after it began, however often it was used.
    session_absolute_days: int = Field(default=90, ge=1)
    # The OAuth web client id from Google Cloud (public). Empty: Google sign-in is off.
    google_client_id: str | None = None
    # The secret of the Turnstile widget (bot check) on sign-up, password recovery and repeated
    # failed sign-ins. Empty: the check is off. Set it only once the website has the site key.
    turnstile_secret: SecretStr | None = None
    # The websites whose pages may call the API with the visitor's cookie. None unless named.
    cors_origins: list[str] = []
    refresh_cookie_secure: bool = True
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    log_level: str = "INFO"
    # The header in which the hosting proxy puts the visitor's address. Only set this when the
    # proxy always overwrites it, or visitors can choose their own address.
    client_ip_header: str | None = None
    # Shared with the website's server, which passes its visitors' addresses on with it.
    # EDGE_SECRETS: the current and the previous one, comma separated, so the secret can change
    # without downtime (docs/runbooks/deploy.md). PROXY_SECRET is the older name of one.
    proxy_secret: SecretStr | None = None
    edge_secrets: SecretStr | None = None
    # API calls that skip the website's server: "report" logs and counts them, "enforce"
    # refuses them (403 EDGE_REQUIRED). Default: "report" when hosted, else "off".
    origin_lock: Literal["off", "report", "enforce"] | None = None
    # Host headers the API answers. Empty: any (the hosting proxy already routes by host).
    allowed_hosts: list[str] = []
    # At most this many requests inside the app at once; more get 503 SERVER_BUSY at once.
    max_in_flight: int = Field(default=64, ge=1)
    # Seconds a request may take (504 TIMEOUT after). Statements get one second less.
    request_budget_seconds: float = Field(default=15.0, ge=2.0)
    # Where the limits that must not double are counted: "memory" (one copy of the API) or
    # "postgres" (several, docs/runbooks/copies.md). The general limits stay in memory.
    rate_limit_store: Literal["memory", "postgres"] = "memory"
    # Needed to read /metrics anywhere but on a developer's machine.
    metrics_token: SecretStr | None = None
    # How often unanswered booking requests are looked for and closed. 0 turns it off.
    booking_expiry_interval_seconds: int = 300
    # "inline": the API process relays events and sends notifications in the background.
    # "off": it does not (tests, or a separate `python -m app.worker`).
    notifications_worker: Literal["inline", "off"] = "inline"
    # The website, for links in emails.
    site_url: str = "http://localhost:5173"
    # Emails to one address per UTC day. Over it, more are recorded as skipped.
    notification_email_daily_cap: int = 50
    # Emails per UTC day that one traveler's own actions can cause, to them and to others. Over
    # it, more are recorded as skipped: everybody shares the email provider's day.
    traveler_email_daily_cap: int = Field(default=20, ge=1)
    # Password reset emails per 24 hours, to one account and to everybody together. The total keeps
    # a part of the email provider's day (100 at Gmail) for bookings and alerts.
    reset_email_account_daily_cap: int = Field(default=10, ge=1)
    reset_email_daily_cap: int = Field(default=50, ge=1)
    # The commit that runs, which Railway sets. Shown in /metrics and with every trace.
    railway_git_commit_sha: str | None = None
    # Where traces, warnings and errors go (docs/runbooks/monitoring.md): both, as Grafana Cloud
    # shows them. Unset: nothing is sent.
    otel_exporter_otlp_endpoint: str | None = None
    otel_exporter_otlp_headers: SecretStr | None = None
    # Calls POST /internal/tick (the scheduled jobs). Unset: the tick answers 404.
    jobs_token: SecretStr | None = None

    # Which application wrote an audit entry, for when several share one log.
    audit_source: str = "tour-marketplace"
    # Days until an audit entry loses its address and browser, until sign-ins and password
    # resets are deleted, and until everything else is.
    audit_ip_retention_days: int = Field(default=90, ge=1)
    audit_session_retention_days: int = Field(default=90, ge=1)
    audit_retention_days: int = Field(default=730, ge=1)

    # Counting visits and bookings (docs/analytics). "off" collects nothing new.
    analytics: Literal["on", "off"] = "on"
    # Days raw events are kept, months detailed totals and the offer history are, and how many
    # raw events there may be before the oldest go early.
    analytics_raw_days: int = Field(default=90, ge=3)
    analytics_detail_months: int = Field(default=25, ge=1)
    analytics_max_rows: int = Field(default=600_000, ge=1000)

    # Online payments. "off" (default), "test" (no real money) or "live". Then all five of
    # Paymob's values are needed, and they have to belong to the same mode (docs/payments).
    payments: Literal["off", "test", "live"] = "off"
    # "fake" is a page of our own, for tests and local work. Never when hosted.
    payments_gateway: Literal["paymob", "fake"] = "paymob"
    paymob_secret_key: SecretStr | None = None
    paymob_public_key: SecretStr | None = None
    paymob_api_key: SecretStr | None = None
    paymob_hmac_secret: SecretStr | None = None
    paymob_integration_ids: str | None = None  # numbers, comma separated: cards, wallets

    # Search by meaning, with Cloudflare Workers AI (docs/search). "off": tours are indexed by their
    # words only. "on" also needs the account's ID and a token for Workers AI.
    search_ai: Literal["off", "on"] = "off"
    cloudflare_account_id: str | None = None
    cloudflare_ai_token: SecretStr | None = None

    # Encrypts the bank details of providers: 32+ random characters. Several, comma separated:
    # the first one encrypts, all of them read. Unset: nobody can enter bank details.
    payout_details_key: SecretStr | None = None

    # Uploaded images: a public S3-compatible bucket if one is named, else local disk at /media.
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str = "auto"
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_public_url: str | None = None  # default: the bucket's own address
    # A second, private bucket (same keys) for raw uploads in quarantine and private files.
    s3_private_bucket: str | None = None
    media_root: str = "uploads"
    media_base_url: str = "http://localhost:8000/media"
    media_local_private_root: str = "uploads-private"
    # "direct": browsers send files straight to the private bucket with a presigned form.
    # "proxy": they send them through the API. Local disk always uses "proxy".
    media_upload_mode: Literal["direct", "proxy"] = "direct"

    # Emails go through the providers in this order, each only if its settings are complete:
    # a script in a Google account (scripts/gmail_sender.gs) and Mailjet. When one fails or is
    # out of quota the next is tried. With none, emails are only logged.
    email_providers: list[Literal["gmail_script", "mailjet"]] = ["gmail_script", "mailjet"]
    mailjet_api_key: SecretStr | None = None
    mailjet_secret_key: SecretStr | None = None
    email_from: str | None = None  # for Mailjet. The script uses its owner's address
    email_script_url: SecretStr | None = None
    email_script_key: SecretStr | None = None
    email_from_name: str = "Tour Packages Marketplace"
    # Who hears about unexpected errors, at most once an hour.
    alert_email: str | None = None
    # How much the database may hold at its host, to warn before it is full. Neon's Free plan: 1 GB.
    # 0 turns the warning off.
    database_limit_mb: int = Field(default=1000, ge=0)

    @property
    def version(self) -> str | None:
        return self.railway_git_commit_sha[:12] if self.railway_git_commit_sha else None

    @property
    def otlp_headers(self) -> dict[str, str]:
        """As in OpenTelemetry's settings: name=value, comma separated, with %20 for a space. Not
        with its own reader, which logs a value that it can't read, and that is a secret."""
        value = self.otel_exporter_otlp_headers
        if value is None:
            return {}
        found = {}
        for part in value.get_secret_value().strip(" \"'").split(","):
            name, _, content = part.partition("=")
            content = unquote(content).strip()
            if not (_HEADER_NAME.fullmatch(name.strip()) and content.isprintable() and content):
                return {}
            found[name.strip().lower()] = content
        return found

    @property
    def hosted(self) -> bool:
        return self.environment in ("staging", "production")

    @property
    def origin_lock_in_use(self) -> Literal["off", "report", "enforce"]:
        if self.origin_lock is not None:
            return self.origin_lock
        return "report" if self.hosted else "off"

    @property
    def edge_secret_ring(self) -> list[str]:
        """Every accepted edge secret, the current one first."""
        ring = []
        if self.edge_secrets is not None:
            ring = [s.strip() for s in self.edge_secrets.get_secret_value().split(",")]
        if self.proxy_secret is not None:
            ring.append(self.proxy_secret.get_secret_value())
        return list(dict.fromkeys(s for s in ring if s))

    @property
    def paymob_integrations(self) -> tuple[int, ...]:
        ids = (self.paymob_integration_ids or "").split(",")
        return tuple(int(i) for i in ids if i.strip())

    @property
    def payout_details_keys(self) -> list[str]:
        value = self.payout_details_key.get_secret_value() if self.payout_details_key else ""
        return [key.strip() for key in value.split(",") if key.strip()]

    @property
    def media_upload_mode_in_use(self) -> Literal["direct", "proxy"]:
        return self.media_upload_mode if self.s3_bucket else "proxy"

    @field_validator("database_url")
    @classmethod
    def _asyncpg_url(cls, v: str) -> str:
        return normalise_database_url(v)

    @field_validator("jwt_secret")
    @classmethod
    def _secret_long_enough(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        return v

    @field_validator("jwt_keys")
    @classmethod
    def _jwt_keys_valid(cls, v: SecretStr | None) -> SecretStr | None:
        if v is not None:
            keys = parse_keys(v.get_secret_value())
            KeyRing(keys, issuer="check", audience="check", ttl=timedelta(minutes=1))
        return v

    @field_validator("jobs_token")
    @classmethod
    def _jobs_token_long_enough(cls, v: SecretStr | None) -> SecretStr | None:
        if v is not None and len(v.get_secret_value().encode()) < 32:
            raise ValueError("JOBS_TOKEN must be at least 32 bytes")
        return v

    @field_validator("site_url", "otel_exporter_otlp_endpoint")
    @classmethod
    def _no_trailing_slash(cls, v: str | None) -> str | None:
        return v.rstrip("/") if v is not None else None

    @field_validator("proxy_secret")
    @classmethod
    def _proxy_secret_long_enough(cls, v: SecretStr | None) -> SecretStr | None:
        if v is not None and len(v.get_secret_value().encode()) < 32:
            raise ValueError("PROXY_SECRET must be at least 32 bytes")
        return v

    @field_validator("edge_secrets")
    @classmethod
    def _edge_secrets_long_enough(cls, v: SecretStr | None) -> SecretStr | None:
        if v is not None and any(
            len(s.strip().encode()) < 32 for s in v.get_secret_value().split(",") if s.strip()
        ):
            raise ValueError("each of EDGE_SECRETS must be at least 32 bytes")
        return v

    @field_validator("payout_details_key")
    @classmethod
    def _payout_key_long_enough(cls, v: SecretStr | None) -> SecretStr | None:
        keys = v.get_secret_value().split(",") if v is not None else []
        if any(len(key.strip().encode()) < 32 for key in keys if key.strip()):
            raise ValueError("each of PAYOUT_DETAILS_KEY must be at least 32 bytes")
        return v

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.s3_bucket and not (
            self.s3_endpoint_url and self.s3_access_key_id and self.s3_secret_access_key
        ):
            raise ValueError(
                "S3_BUCKET also needs S3_ENDPOINT_URL, S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY"
            )
        if self.s3_bucket and not self.s3_private_bucket:
            raise ValueError("S3_BUCKET also needs S3_PRIVATE_BUCKET, for uploads in quarantine")
        if self.s3_private_bucket and self.s3_private_bucket == self.s3_bucket:
            raise ValueError("S3_PRIVATE_BUCKET must not be the public S3_BUCKET")
        if (self.mailjet_api_key or self.mailjet_secret_key) and not (
            self.mailjet_api_key and self.mailjet_secret_key and self.email_from
        ):
            raise ValueError(
                "Emails need MAILJET_API_KEY, MAILJET_SECRET_KEY and EMAIL_FROM together"
            )
        if bool(self.email_script_url) != bool(self.email_script_key):
            raise ValueError("EMAIL_SCRIPT_URL and EMAIL_SCRIPT_KEY are needed together")
        if self.email_script_url and not self.email_script_url.get_secret_value().startswith(
            "https://script.google.com/macros/s/"
        ):
            raise ValueError("EMAIL_SCRIPT_URL is not the address of a deployed Google script")
        return self

    @model_validator(mode="after")
    def _telemetry_complete(self) -> Self:
        address = self.otel_exporter_otlp_endpoint
        if bool(address) != bool(self.otel_exporter_otlp_headers):
            raise ValueError(
                "OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_EXPORTER_OTLP_HEADERS are needed together"
            )
        if address is None:
            return self
        parts = urlsplit(address)
        local = not self.hosted and parts.scheme == "http" and parts.hostname in _LOCAL_HOSTS
        if not (parts.scheme == "https" and parts.hostname) and not local:
            raise ValueError("OTEL_EXPORTER_OTLP_ENDPOINT must be an https address")
        if not self.otlp_headers:
            raise ValueError("OTEL_EXPORTER_OTLP_HEADERS must look like Authorization=Basic%20...")
        return self

    @model_validator(mode="after")
    def _search_complete(self) -> Self:
        names = ("cloudflare_account_id", "cloudflare_ai_token")
        missing = [name.upper() for name in names if not getattr(self, name)]
        if self.search_ai == "on" and missing:
            raise ValueError(f"SEARCH_AI=on also needs {' and '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _payments_complete(self) -> Self:
        if self.payments == "off":
            return self
        if self.payments_gateway == "fake":
            if self.hosted or self.payments == "live":
                raise ValueError("PAYMENTS_GATEWAY=fake is only for tests and local work")
            return self
        missing = [
            name.upper()
            for name in (
                "paymob_secret_key",
                "paymob_public_key",
                "paymob_api_key",
                "paymob_hmac_secret",
                "paymob_integration_ids",
            )
            if not getattr(self, name)  # an empty one is as bad: anyone can sign with nothing
        ]
        if missing:
            raise ValueError(f"PAYMENTS={self.payments} also needs {', '.join(missing)}")
        try:
            known = self.paymob_integrations
        except ValueError:
            known = ()
        if not known:
            raise ValueError("PAYMOB_INTEGRATION_IDS must be numbers, separated by commas")
        if self.hosted:
            self._paymob_mode_matches()
        return self

    def _paymob_mode_matches(self) -> None:
        """Paymob's keys say their mode, as in sk_test_… and egy_sk_live_…"""
        other = "live" if self.payments == "test" else "test"
        for name in ("paymob_secret_key", "paymob_public_key"):
            key = getattr(self, name).get_secret_value()
            if f"_{other}_" in key or f"_{self.payments}_" not in key:
                raise ValueError(f"{name.upper()} is not a {self.payments} key")

    @model_validator(mode="after")
    def _safe_when_hosted(self) -> Self:
        if not self.hosted:
            return self
        if self.jwt_secret.get_secret_value().startswith("change-me"):
            raise ValueError("JWT_SECRET still has the example value")
        if not self.refresh_cookie_secure:
            raise ValueError("REFRESH_COOKIE_SECURE must be on when hosted")
        if make_url(self.database_url).host in _LOCAL_HOSTS:
            raise ValueError("DATABASE_URL points to this machine")
        if not all(origin.startswith("https://") for origin in self.cors_origins):
            raise ValueError("CORS_ORIGINS must only hold https addresses when hosted")
        return self


@lru_cache
def get_settings() -> Settings:
    # Tests must not pick up a developer's local .env file.
    env_file = None if os.environ.get("ENVIRONMENT") == "test" else ".env"
    return Settings(_env_file=env_file)
