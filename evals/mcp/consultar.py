"""Consulta el MCP real sobre la flota inventada, sin red ni servidor.

    python -m evals.mcp.consultar listar
    python -m evals.mcp.consultar llamar p01 flota_en_vivo '{"patente": "AC101BD"}'

`llamar` anota cada consulta en `$EVAL_REGISTRO` (JSONL) para que `corregir` vea qué
herramienta se usó y con qué argumentos.
"""

import json
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

os.environ.update(
    DATABASE_URL="sqlite:///:memory:",
    SECRET_KEY="clave-de-evaluacion-0123456789abcdef0123456789",
    ROUTING_PROVIDER="none", GEOCODER_PROVIDER="none", MCP_INCLUDE_NAMES="false",
    GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="", GOOGLE_PUBLIC_URL="",
    MCP_PUBLIC_URL="https://flota.example.com",
)

import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import source.mcp.montaje as montaje
from evals.mcp.flota import AHORA, USUARIO, sembrar
from source.database.database import Base, get_db
from source.main import app
from tests.mcp_apoyo import ORIGEN, conectar, llamar, rpc


@contextmanager
def mcp() -> Iterator[tuple[TestClient, str]]:
    """Una persona conectada al MCP, con el reloj del proceso en `AHORA`."""
    with tempfile.TemporaryDirectory() as carpeta, time_machine.travel(AHORA, tick=True):
        motor = create_engine(f"sqlite:///{carpeta}/eval.db", connect_args={"timeout": 30})
        sesiones = sessionmaker(bind=motor)
        Base.metadata.create_all(bind=motor)
        with sesiones() as db:
            sembrar(db)

        def get_db_eval() -> Iterator[Any]:
            with sesiones() as db:
                yield db

        montaje.SessionLocal = sesiones
        app.dependency_overrides[get_db] = get_db_eval
        with TestClient(app, base_url=ORIGEN, follow_redirects=False) as http:
            yield http, conectar(http, USUARIO).acceso
        motor.dispose()


def main(argumentos: list[str]) -> int:
    if argumentos == ["listar"]:
        with mcp() as (http, token):
            inicio = rpc(http, token, "initialize", {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "evaluacion", "version": "1"},
            })
            herramientas = rpc(http, token, "tools/list")["tools"]
        print(json.dumps({
            "instrucciones": inicio["instructions"],
            "herramientas": [
                {k: h[k] for k in ("name", "description", "inputSchema")} for h in herramientas
            ],
        }, ensure_ascii=False, indent=1))
        return 0
    if len(argumentos) not in (3, 4) or argumentos[0] != "llamar":
        print(__doc__)
        return 2
    pregunta, herramienta = argumentos[1], argumentos[2]
    args = json.loads(argumentos[3]) if len(argumentos) == 4 else {}
    with mcp() as (http, token):
        resultado = llamar(http, token, herramienta, args)
    if registro := os.environ.get("EVAL_REGISTRO"):
        with Path(registro).open("a", encoding="utf-8") as archivo:
            archivo.write(json.dumps(
                {"pregunta": pregunta, "herramienta": herramienta, "args": args,
                 "error": resultado["isError"]}, ensure_ascii=False) + "\n")
    if resultado["isError"]:
        print("ERROR:", resultado["content"][0]["text"])
    else:
        print(json.dumps(resultado["structuredContent"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
