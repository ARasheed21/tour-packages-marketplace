"""The database's password goes only to a server that proves it is the one in the address."""

import asyncio
import datetime
import ssl
import struct
import subprocess
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import create_engine_from_settings, with_checked_server

LOCAL = "postgresql+asyncpg://tpm:tpm@localhost:5433/tpm"
NEON = "postgresql+asyncpg://u:p@ep-x.eu-central-1.aws.neon.tech/db"
CHECKED_ADDRESS = Path(__file__).parents[3] / "infra" / "backup" / "checked-address.sh"


@pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
def test_an_encrypted_connection_is_always_checked(mode: str) -> None:
    url, args = with_checked_server(f"{NEON}?ssl={mode}", hosted=False)
    assert "ssl" not in url.query and url.password == "p"
    assert args["ssl"].verify_mode is ssl.CERT_REQUIRED and args["ssl"].check_hostname


@pytest.mark.parametrize("query", ["", "?ssl=disable", "?ssl=prefer", "?ssl=allow"])
def test_hosted_has_no_way_around_the_check(query: str) -> None:
    url, args = with_checked_server(NEON + query, hosted=True)
    assert "ssl" not in url.query
    assert args["ssl"].verify_mode is ssl.CERT_REQUIRED


def test_a_developers_database_needs_no_certificate() -> None:
    url, args = with_checked_server(LOCAL, hosted=False)
    assert url.render_as_string(hide_password=False) == LOCAL and args == {}


def _self_made_certificate(folder: Path) -> ssl.SSLContext:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    file = folder / "server.pem"
    file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + certificate.public_bytes(serialization.Encoding.PEM)
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(file)
    return context


async def test_a_false_server_does_not_get_the_password(tmp_path: Path) -> None:
    """It speaks Postgres, encrypts, and asks for the password in clear text."""
    certificate = _self_made_certificate(tmp_path)
    asked = asyncio.Event()
    received: list[bytes] = []

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readexactly(8)  # "do you encrypt?"
            asked.set()
            writer.write(b"S")
            await writer.drain()
            await writer.start_tls(certificate)
            await reader.read(4096)
            writer.write(b"R" + struct.pack("!ii", 8, 3))
            await writer.drain()
            received.append(await reader.read(4096))
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    settings = Settings(
        _env_file=None,
        environment="test",
        jwt_secret=SecretStr("x" * 40),
        database_url=f"postgresql://owner:hunter2@127.0.0.1:{port}/db?sslmode=require",
    )
    engine = create_engine_from_settings(settings)
    try:
        with pytest.raises(ssl.SSLCertVerificationError):
            async with engine.connect():
                pass
    finally:
        await engine.dispose()
        server.close()
    assert asked.is_set()
    assert not any(b"hunter2" in data for data in received)


def _backup_address(url: str) -> subprocess.CompletedProcess[str]:
    script = f'set -euo pipefail; . "{CHECKED_ADDRESS}"; checked_address "$1"'
    return subprocess.run(["bash", "-c", script, "-", url], capture_output=True, text=True)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgresql://u:p@localhost:5432/db", "postgresql://u:p@localhost:5432/db"),
        ("postgresql://u:p@127.0.0.1/db", "postgresql://u:p@127.0.0.1/db"),
        (
            "postgresql://u@ep-x.neon.tech/db?sslmode=require",
            "postgresql://u@ep-x.neon.tech/db?sslmode=require&sslmode=verify-full&sslrootcert=system",
        ),
        (
            "postgresql://localhost:p@ep-x.neon.tech/db",
            "postgresql://localhost:p@ep-x.neon.tech/db?sslmode=verify-full&sslrootcert=system",
        ),
    ],
)
def test_the_backup_checks_every_server_but_this_machine(url: str, expected: str) -> None:
    assert _backup_address(url).stdout == expected


@pytest.mark.parametrize(
    "url", ["host=ep-x.neon.tech dbname=db", "postgresql://u@localhost/db?host=ep-x.neon.tech"]
)
def test_the_backup_refuses_an_address_it_cannot_read(url: str) -> None:
    assert _backup_address(url).returncode != 0
