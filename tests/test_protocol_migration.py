"""La migración que agrega `devices.protocol`, ejecutada de punta a punta.

Corre sólo esa revisión sobre una tabla `devices` mínima en SQLite: alcanza para
comprobar el default de las filas existentes, el CHECK y que el downgrade
deja la tabla como estaba.
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "a7d3e9f1b2c4_add_protocol_to_devices.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("migracion_protocol", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def conn():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            sa.text("CREATE TABLE devices (id INTEGER PRIMARY KEY, identifier VARCHAR NOT NULL)")
        )
        connection.execute(sa.text("INSERT INTO devices (identifier) VALUES ('AA:BB:CC:DD:EE:01')"))
        yield connection


def _columns(connection) -> set[str]:
    return {c["name"] for c in sa.inspect(connection).get_columns("devices")}


def test_upgrade_deja_http_en_los_equipos_existentes_y_aplica_el_check(conn):
    migration = _load()
    with Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()

    assert conn.execute(sa.text("SELECT protocol FROM devices")).scalar() == "http"
    conn.execute(sa.text("INSERT INTO devices (identifier, protocol) VALUES ('356307042441013', 'teltonika')"))
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text("INSERT INTO devices (identifier, protocol) VALUES ('x', 'mqtt')"))


def test_downgrade_quita_la_columna_y_conserva_los_equipos(conn):
    migration = _load()
    with Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
        migration.downgrade()

    assert _columns(conn) == {"id", "identifier"}
    assert conn.execute(sa.text("SELECT count(*) FROM devices")).scalar() == 1


def test_la_revision_cuelga_de_la_cabeza_anterior_y_es_la_unica_cabeza():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = MIGRATION.parent.parent.parent
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(cfg)

    assert script.get_heads() == ["a7d3e9f1b2c4"]
    assert script.get_revision("a7d3e9f1b2c4").down_revision == "c1a4b7d2e903"
