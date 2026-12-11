"""Punto de entrada: `python -m source.gateway`."""

import asyncio
import logging

from source.database.config import settings
from source.database.database import SessionLocal
from source.gateway.server import serve


async def main() -> None:
    server = await serve(
        settings.gateway_host, settings.gateway_port, session_factory=SessionLocal
    )
    logging.getLogger("itertrack.gateway").info(
        "Gateway Teltonika escuchando en %s:%s", settings.gateway_host, settings.gateway_port
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main())
