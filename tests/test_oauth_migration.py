"""La migración de las tablas OAuth, ejecutada de punta a punta en SQLite."""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from source.database.database import Base

ROOT = Path(__file__).resolve().parent.parent
MIGRATION = ROOT / "alembic" / "versions" / "a9e4c7b2d5f8_add_oauth_tables.py"
TABLAS = {"oauth_clients", "oauth_grants", "oauth_codes", "oauth_tokens"}


def _load():
    spec = importlib.util.spec_from_file_location("migracion_oauth", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def conn():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("PRAGMA foreign_keys=ON"))
        connection.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        connection.execute(sa.text("INSERT INTO users (id) VALUES (1), (2)"))
        yield connection


def _aplicar(conn, *pasos):
    with Operations.context(MigrationContext.configure(conn)):
        for paso in pasos:
            getattr(_load(), paso)()


def _cargar(conn):
    ahora = datetime.now(UTC)
    tablas = Base.metadata.tables
    conn.execute(
        tablas["oauth_clients"].insert(),
        [{"client_id": c, "client_name": c, "redirect_uris": ["https://a.example/"]} for c in "ab"],
    )
    for permiso, usuario, cliente in ((1, 1, "a"), (2, 2, "a"), (3, 2, "b")):
        conn.execute(
            tablas["oauth_grants"].insert(),
            {"id": permiso, "user_id": usuario, "client_id": cliente, "token_version": 0},
        )
        comun = {"grant_id": permiso, "resource": "r", "expires_at": ahora}
        conn.execute(
            tablas["oauth_codes"].insert(),
            {**comun, "code_hash": str(permiso), "code_challenge": "c", "redirect_uri": "u",
             "redirect_uri_explicit": True},
        )  # fmt: skip
        conn.execute(
            tablas["oauth_tokens"].insert(),
            {**comun, "token_hash": str(permiso), "kind": "access"},
        )


def _permisos(conn, tabla="oauth_grants", columna="id"):
    return set(conn.execute(sa.text(f"SELECT {columna} FROM {tabla}")).scalars())


def test_upgrade_deja_lo_mismo_que_los_modelos(conn):
    _aplicar(conn, "upgrade")
    contexto = MigrationContext.configure(
        conn,
        opts={
            "include_name": lambda nombre, tipo, _: tipo != "table" or nombre in TABLAS,
            "include_object": lambda _o, nombre, tipo, *_: tipo != "table" or nombre in TABLAS,
        },
    )
    assert compare_metadata(contexto, Base.metadata) == []


@pytest.mark.parametrize(
    ("borrado", "quedan"),
    [
        ("DELETE FROM users WHERE id = 1", {2, 3}),
        ("DELETE FROM oauth_clients WHERE client_id = 'a'", {3}),
        ("DELETE FROM oauth_grants WHERE id = 3", {1, 2}),
    ],
)
def test_los_borrados_arrastran_permisos_codigos_y_tokens(conn, borrado, quedan):
    _aplicar(conn, "upgrade")
    _cargar(conn)
    conn.execute(sa.text(borrado))

    assert _permisos(conn) == quedan
    assert _permisos(conn, "oauth_codes", "grant_id") == quedan
    assert _permisos(conn, "oauth_tokens", "grant_id") == quedan


def test_el_check_rechaza_otro_tipo_de_token(conn):
    _aplicar(conn, "upgrade")
    _cargar(conn)
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text("UPDATE oauth_tokens SET kind = 'otro'"))


def test_downgrade_quita_solo_las_tablas_nuevas(conn):
    _aplicar(conn, "upgrade", "downgrade")
    assert sa.inspect(conn).get_table_names() == ["users"]
    assert _permisos(conn, "users") == {1, 2}


def test_la_revision_cuelga_de_la_cabeza_anterior_sin_abrir_ramas():
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)

    assert script.get_heads() == ["a9e4c7b2d5f8"]
    assert script.get_revision("a9e4c7b2d5f8").down_revision == "d8f1b3a6c2e4"
