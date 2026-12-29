from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from httpx import AsyncClient
from moto import mock_aws
from opentelemetry.trace import StatusCode
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.storage import LocalStorage, S3Storage, create_storage
from app.gateway import GatewayMetrics
from app.main import create_app
from app.modules.tours.models import TourImage
from tests.conftest import Drain
from tests.factories import make_provider, make_tour
from tests.helpers import add_photo
from tests.tracing import Spans

ENDPOINT = "https://storage.example.com"
S3 = {
    "s3_bucket": "images",
    "s3_private_bucket": "private",
    "s3_endpoint_url": ENDPOINT,
    "s3_region": "eu-central-1",
    "s3_access_key_id": "id",
    "s3_secret_access_key": "secret",
}


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> Iterator[S3Storage]:
    monkeypatch.setenv("MOTO_S3_CUSTOM_ENDPOINTS", ENDPOINT)
    with mock_aws():
        made = create_storage(_with(**S3))
        assert isinstance(made, S3Storage)
        yield made


def _with(**values: Any) -> Any:
    settings = get_settings()
    return type(settings)(
        _env_file=None,
        database_url=settings.database_url,
        jwt_secret=settings.jwt_secret,
        **values,
    )


def _make_bucket(storage: S3Storage) -> None:
    storage.client.create_bucket(
        Bucket="images", CreateBucketConfiguration={"LocationConstraint": "eu-central-1"}
    )


def test_local_disk_without_a_bucket() -> None:
    assert isinstance(create_storage(_with()), LocalStorage)


def test_media_is_only_served_from_local_disk() -> None:
    def served(app: FastAPI) -> bool:
        return any(getattr(r, "name", None) == "media" for r in app.routes)

    assert served(create_app(_with()))
    assert not served(create_app(_with(**S3)))


async def test_save_and_delete(storage: S3Storage) -> None:
    _make_bucket(storage)
    await storage.save("tours/1/a.webp", b"data")
    saved = storage.client.get_object(Bucket="images", Key="tours/1/a.webp")
    assert saved["Body"].read() == b"data"
    assert saved["ContentType"] == "image/webp"
    assert "immutable" in saved["CacheControl"]
    assert storage.url("tours/1/a.webp") == f"{ENDPOINT}/images/tours/1/a.webp"

    await storage.delete("tours/1/a.webp")
    with pytest.raises(ClientError):
        storage.client.head_object(Bucket="images", Key="tours/1/a.webp")
    await storage.delete("tours/1/a.webp")  # already gone is fine


async def test_bucket_calls_are_measured(storage: S3Storage) -> None:
    storage.metrics = metrics = GatewayMetrics()
    _make_bucket(storage)
    await storage.save("tours/1/a.webp", b"data")
    assert await storage.head("missing") is None
    storage.bucket = "gone"
    with pytest.raises(ClientError):
        await storage.save("tours/1/a.webp", b"data")

    def count(outcome: str) -> float | None:
        labels = {"service": "storage", "outcome": outcome}
        return metrics.registry.get_sample_value("outbound_requests_total", labels)

    assert (count("ok"), count("refused")) == (1, 2)
    timed = "outbound_request_duration_seconds_count"
    assert metrics.registry.get_sample_value(timed, {"service": "storage"}) == 3


async def test_a_missing_file_is_no_error_in_a_trace(storage: S3Storage, spans: Spans) -> None:
    _make_bucket(storage)
    assert await storage.head("missing") is None
    assert spans.one("head_object storage").status.status_code is StatusCode.UNSET


def test_public_address_can_be_a_cdn() -> None:
    storage = S3Storage(boto3.client("s3", region_name="us-east-1"), "b", "https://cdn.example/")
    assert storage.url("k.webp") == "https://cdn.example/k.webp"


async def test_failed_upload_leaves_no_image(
    storage: S3Storage, app: FastAPI, client: AsyncClient, db_session: AsyncSession, drain: Drain
) -> None:
    app.state.media.public = storage  # and the bucket does not exist
    provider = await make_provider(db_session)
    tour = await make_tour(db_session, provider, with_image=False)
    r = await add_photo(client, provider, tour.id, drain)  # saving the sizes fails: retried later
    assert (r.status_code, r.json()["error"]["code"]) == (409, "MEDIA_NOT_READY")
    assert (await db_session.execute(select(func.count(TourImage.id)))).scalar_one() == 0
