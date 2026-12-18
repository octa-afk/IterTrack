"""Punto de entrada: `python -m source.gateway`."""

import asyncio
import logging

from source.database.config import settings
from source.database.database import SessionLocal
from source.gateway.server import build_ssl_context, serve


async def main() -> None:
    ssl_context = None
    if settings.gateway_tls_enabled:
        if not (settings.gateway_tls_cert_file and settings.gateway_tls_key_file):
            raise RuntimeError(
                "GATEWAY_TLS_ENABLED=true necesita GATEWAY_TLS_CERT_FILE y "
                "GATEWAY_TLS_KEY_FILE."
            )
        ssl_context = build_ssl_context(
            settings.gateway_tls_cert_file, settings.gateway_tls_key_file
        )

    server = await serve(
        settings.gateway_host,
        settings.gateway_port,
        session_factory=SessionLocal,
        ssl_context=ssl_context,
    )
    logging.getLogger("itertrack.gateway").info(
        "Gateway Teltonika escuchando en %s:%s (TLS %s)",
        settings.gateway_host,
        settings.gateway_port,
        "activado" if ssl_context else "desactivado",
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main())
