"""Black-box tests for TLS support in the IterTrack Teltonika gateway.

The contract exercised here comes exclusively from SPEC.md. Tests use real
TCP sockets, a real TLS handshake, and an in-memory SQLite database.
"""

from __future__ import annotations

import asyncio
import ipaddress
import ssl
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy import Integer, create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from source.database.database import Base
from source.gateway.server import build_ssl_context, serve
from source.models.organization import Organization
from source.models.truck import Truck
from source.services.devices import provision_device

HOST = "127.0.0.1"
VALID_IMEI = "356307042441013"
UNKNOWN_IMEI = "999999999999999"
PROTOCOL_TIMEOUT_S = 3.0


def _greeting(imei: str) -> bytes:
    imei_bytes = imei.encode("ascii")
    return len(imei_bytes).to_bytes(2, "big") + imei_bytes


def _client_ssl_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _sample_value(column):
    try:
        python_type = column.type.python_type
    except NotImplementedError:
        return "test"
    if python_type is bool:
        return True
    if python_type is int:
        return 1
    if python_type is float:
        return 1.0
    if python_type is Decimal:
        return Decimal("1")
    if python_type is datetime:
        return datetime.now(UTC).replace(tzinfo=None)
    if python_type is date:
        return date.today()
    return "test"


def _make_minimal_model(model_cls, **overrides):
    """Instantiate a model filling only required columns without defaults."""
    values = {}
    for column in model_cls.__table__.columns:
        if column.key in overrides:
            continue
        if column.primary_key and isinstance(column.type, Integer):
            continue
        if column.nullable:
            continue
        if column.default is not None or column.server_default is not None:
            continue
        values[column.key] = _sample_value(column)
    values.update(overrides)
    return model_cls(**values)


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def provisioned_imei(session_factory):
    session = session_factory()
    try:
        organization = _make_minimal_model(Organization)
        session.add(organization)
        session.flush()

        truck = _make_minimal_model(
            Truck,
            plate="TLS-0001",
            active=True,
            organization_id=organization.id,
        )
        session.add(truck)
        session.flush()

        provision_device(session, VALID_IMEI, truck.id, "teltonika")
        session.commit()
    finally:
        session.close()
    return VALID_IMEI


@pytest.fixture
def server_cert_files(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "AR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "IterTrack Test"),
            x509.NameAttribute(NameOID.COMMON_NAME, "localhost"),
        ]
    )
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.ip_address(HOST)),
                ]
            ),
            critical=False,
        )
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )

    cert_path = tmp_path / "server.crt"
    key_path = tmp_path / "server.key"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return str(cert_path), str(key_path)


async def _close_writer(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with suppress(Exception):
        await asyncio.wait_for(writer.wait_closed(), timeout=5.0)


async def _stop_server(server: asyncio.Server) -> None:
    server.close()
    with suppress(Exception):
        await asyncio.wait_for(server.wait_closed(), timeout=5.0)


def _server_port(server: asyncio.Server) -> int:
    sockets = server.sockets
    assert sockets, "server returned no listening sockets"
    return sockets[0].getsockname()[1]


async def _run_tls_greeting(
    session_factory,
    server_ssl: ssl.SSLContext,
    imei: str,
    expected_response: bytes,
) -> None:
    server = await serve(
        HOST,
        0,
        session_factory=session_factory,
        ssl_context=server_ssl,
    )
    port = _server_port(server)
    writer = None
    try:
        reader, writer = await asyncio.open_connection(
            HOST,
            port,
            ssl=_client_ssl_context(),
        )
        writer.write(_greeting(imei))
        await writer.drain()

        response = await asyncio.wait_for(
            reader.readexactly(1),
            timeout=PROTOCOL_TIMEOUT_S,
        )
        assert response == expected_response

        if expected_response == b"\x01":
            try:
                trailing = await asyncio.wait_for(reader.read(1), timeout=0.25)
            except TimeoutError:
                trailing = None
            assert trailing != b"", (
                "server closed the TLS connection after accepting the IMEI"
            )
    finally:
        if writer is not None:
            await _close_writer(writer)
        await _stop_server(server)


async def _run_plaintext_accept(session_factory, imei: str) -> None:
    server = await serve(
        HOST,
        0,
        session_factory=session_factory,
        ssl_context=None,
    )
    port = _server_port(server)
    writer = None
    try:
        reader, writer = await asyncio.open_connection(HOST, port)
        writer.write(_greeting(imei))
        await writer.drain()

        response = await asyncio.wait_for(
            reader.readexactly(1),
            timeout=PROTOCOL_TIMEOUT_S,
        )
        assert response == b"\x01"
    finally:
        if writer is not None:
            await _close_writer(writer)
        await _stop_server(server)


async def _run_plaintext_against_tls_server(
    session_factory,
    server_ssl: ssl.SSLContext,
    imei: str,
) -> None:
    server = await serve(
        HOST,
        0,
        session_factory=session_factory,
        ssl_context=server_ssl,
    )
    port = _server_port(server)
    writer = None
    try:
        reader, writer = await asyncio.open_connection(HOST, port)
        try:
            writer.write(_greeting(imei))
            await writer.drain()
        except (OSError, ssl.SSLError):
            return

        try:
            data = await asyncio.wait_for(
                reader.read(1),
                timeout=PROTOCOL_TIMEOUT_S,
            )
        except (TimeoutError, OSError, ssl.SSLError):
            return

        assert data not in (b"\x01", b"\x00"), (
            "TLS-only server returned a plaintext Teltonika response"
        )
    finally:
        if writer is not None:
            await _close_writer(writer)
        await _stop_server(server)


def test_tls_accepts_provisioned_teltonika_imei(
    server_cert_files,
    session_factory,
    provisioned_imei,
):
    cert_file, key_file = server_cert_files
    server_ssl = build_ssl_context(cert_file, key_file)
    asyncio.run(
        _run_tls_greeting(session_factory, server_ssl, provisioned_imei, b"\x01")
    )


def test_tls_rejects_unknown_imei(server_cert_files, session_factory, provisioned_imei):
    cert_file, key_file = server_cert_files
    server_ssl = build_ssl_context(cert_file, key_file)
    asyncio.run(
        _run_tls_greeting(session_factory, server_ssl, UNKNOWN_IMEI, b"\x00")
    )


def test_tls_server_does_not_answer_plaintext_client(
    server_cert_files,
    session_factory,
    provisioned_imei,
):
    cert_file, key_file = server_cert_files
    server_ssl = build_ssl_context(cert_file, key_file)
    asyncio.run(
        _run_plaintext_against_tls_server(
            session_factory,
            server_ssl,
            provisioned_imei,
        )
    )


def test_plaintext_mode_still_accepts_valid_imei(
    session_factory,
    provisioned_imei,
):
    asyncio.run(_run_plaintext_accept(session_factory, provisioned_imei))
