"""Swagger, ReDoc y openapi.json publican el mapa de la API: apagados por defecto."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from source.database.config import Settings
from source.main import docs_urls

DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


def test_docs_are_off_by_default():
    assert Settings(database_url="sqlite://", secret_key="x" * 32, _env_file=None).enable_docs is False


def test_app_does_not_serve_docs_by_default(client):
    for path in DOC_PATHS:
        assert client.get(path).status_code == 404


def test_docs_urls_enabled_serves_every_doc_path():
    app = FastAPI(**docs_urls(True))
    with TestClient(app) as c:
        for path in DOC_PATHS:
            assert c.get(path).status_code == 200


def test_docs_urls_disabled_serves_none():
    app = FastAPI(**docs_urls(False))
    with TestClient(app) as c:
        for path in DOC_PATHS:
            assert c.get(path).status_code == 404
