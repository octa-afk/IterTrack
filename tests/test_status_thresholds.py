"""Umbrales de estado por organización: sin señal y detenido."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient

from source.database.database import get_db
from source.main import app
from source.models.truck import TrackingPoint, Truck
from source.models.user import User
from source.services.auth import get_current_user

ROOT = Path(__file__).resolve().parent.parent
MIGRATION = ROOT / "alembic" / "versions" / "c5d9e2f7a3b1_add_status_thresholds_and_token_version.py"


def _user(db_session, org, username, role):
    user = User(
        username=username,
        email=f"{username}@example.com",
        full_name=username.title(),
        hashed_password="x",
        organization_id=org.id,
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture()
def users(db_session, test_org, test_org2):
    return {
        "admin": _user(db_session, test_org, "ana", "org_admin"),
        "member": _user(db_session, test_org, "beto", "member"),
        "platform": _user(db_session, test_org, "root", "platform_admin"),
        "other_admin": _user(db_session, test_org2, "carla", "org_admin"),
    }


@pytest.fixture()
def as_user(db_session, users):
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:

        def _as(name):
            app.dependency_overrides[get_current_user] = lambda: users[name]
            return client

        yield _as
    app.dependency_overrides.clear()


def _url(org):
    return f"/organizations/{org.id}/settings"


def test_el_admin_cambia_solo_un_umbral(as_user, test_org):
    client = as_user("admin")
    response = client.patch(_url(test_org), json={"stale_after_min": 30})
    assert response.status_code == 200
    assert response.json() == {"speed_limit_kmh": 90, "stale_after_min": 30, "idle_below_kmh": 3}
    response = client.patch(_url(test_org), json={"idle_below_kmh": 5, "speed_limit_kmh": 70})
    assert response.json() == {"speed_limit_kmh": 70, "stale_after_min": 30, "idle_below_kmh": 5}


@pytest.mark.parametrize("name", ["member", "platform"])
def test_solo_un_org_admin_cambia_los_umbrales(as_user, test_org, name):
    assert as_user(name).patch(_url(test_org), json={"idle_below_kmh": 5}).status_code == 403


def test_organizacion_ajena_responde_404(as_user, test_org2):
    assert as_user("admin").patch(_url(test_org2), json={"stale_after_min": 20}).status_code == 404
    assert as_user("member").get(_url(test_org2)).status_code == 404


@pytest.mark.parametrize("value", [2, 120])
def test_extremos_validos_de_sin_senal(as_user, test_org, value):
    assert as_user("admin").patch(_url(test_org), json={"stale_after_min": value}).status_code == 200


@pytest.mark.parametrize("value", [1, 20])
def test_extremos_validos_de_detenido(as_user, test_org, value):
    assert as_user("admin").patch(_url(test_org), json={"idle_below_kmh": value}).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"stale_after_min": 1},
        {"stale_after_min": 121},
        {"stale_after_min": None},
        {"stale_after_min": 10.5},
        {"idle_below_kmh": 0},
        {"idle_below_kmh": 21},
        {"idle_below_kmh": None},
        {"idle_below_kmh": "poco"},
        {"idle_below_kmh": 3, "otro": 1},
    ],
)
def test_entradas_invalidas_responden_422(as_user, test_org, body):
    assert as_user("admin").patch(_url(test_org), json=body).status_code == 422


def _punto(db, truck_id, minutes_ago, speed):
    now = datetime.now(UTC)
    at = now - timedelta(minutes=minutes_ago)
    db.add(
        TrackingPoint(
            truck_id=truck_id, lat=-31.4, long=-64.2, speed=speed, heading=0.0,
            recorded_at=at, received_at=at,
        )
    )


def test_la_flota_en_vivo_usa_los_umbrales_de_cada_organizacion(
    as_user, db_session, test_org, test_org2
):
    db_session.add_all(
        [
            Truck(id=1, plate="AAA111", organization_id=test_org.id),
            Truck(id=2, plate="BBB222", organization_id=test_org2.id),
        ]
    )
    # Mismo dato en las dos: 15 min sin reportar y 5 km/h.
    for truck_id in (1, 2):
        _punto(db_session, truck_id, 15, 5.0)
    db_session.commit()

    # Por defecto (10 min) las dos están sin señal.
    assert as_user("member").get("/trucks/live").json()[0]["status"] == "stop"
    as_user("admin").patch(_url(test_org), json={"stale_after_min": 30})
    assert as_user("member").get("/trucks/live").json()[0]["status"] == "move"
    # La otra organización no se ve afectada.
    assert as_user("other_admin").get("/trucks/live").json()[0]["status"] == "stop"

    # 5 km/h es movimiento con 3 y detenido con 8.
    as_user("admin").patch(_url(test_org), json={"idle_below_kmh": 8})
    assert as_user("member").get("/trucks/live").json()[0]["status"] == "idle"


def test_los_reportes_usan_los_umbrales_de_cada_organizacion(
    as_user, db_session, test_org, test_org2
):
    db_session.add_all(
        [
            Truck(id=1, plate="AAA111", organization_id=test_org.id),
            Truck(id=2, plate="BBB222", organization_id=test_org2.id),
        ]
    )
    base = datetime.now(UTC) - timedelta(hours=2)
    # Dos tramos en movimiento (40 km/h, ~110 m entre puntos) separados por 15 min sin señal.
    for truck_id in (1, 2):
        for bloque, desfase in enumerate((0, 15 * 60 + 100)):
            for i in range(10):
                at = base + timedelta(seconds=desfase + 10 * i)
                db_session.add(
                    TrackingPoint(
                        truck_id=truck_id, lat=-31.4 + 0.001 * i + 0.02 * bloque,
                        long=-64.18, speed=40.0, heading=90, recorded_at=at, received_at=at,
                    )
                )
    db_session.commit()

    # `as_user` cambia el usuario de toda la app: se pide de nuevo en cada paso.
    def recorridos(name):
        return len(as_user(name).get("/reports/drives").json())

    assert recorridos("admin") == 2  # 15 min > 10 min: el corte parte el recorrido
    as_user("admin").patch(_url(test_org), json={"stale_after_min": 30})
    assert recorridos("admin") == 1  # con 30 min se une
    assert recorridos("other_admin") == 2  # la otra organización conserva el suyo

    # El resumen de la plataforma no mezcla: cada camión usa su organización.
    resumen = {r["plate"]: r["drives"] for r in as_user("platform").get("/reports/summary").json()}
    assert resumen == {"AAA111": 1, "BBB222": 2}


def test_umbral_de_detenido_cambia_los_recorridos(as_user, db_session, test_org):
    db_session.add(Truck(id=1, plate="AAA111", organization_id=test_org.id))
    base = datetime.now(UTC) - timedelta(hours=2)
    for i in range(10):
        at = base + timedelta(seconds=10 * i)
        db_session.add(
            TrackingPoint(
                truck_id=1, lat=-31.4 + 0.001 * i, long=-64.18, speed=6.0, heading=90,
                recorded_at=at, received_at=at,
            )
        )
    db_session.commit()
    client = as_user("admin")
    assert len(client.get("/reports/drives").json()) == 1
    client.patch(_url(test_org), json={"idle_below_kmh": 10})
    assert client.get("/reports/drives").json() == []


def test_la_migracion_agrega_los_umbrales_y_la_version_y_se_revierte():
    spec = importlib.util.spec_from_file_location("migracion_umbrales", MIGRATION)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE organizations (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR)"))
        conn.execute(sa.text("INSERT INTO organizations (name) VALUES ('Vieja')"))
        conn.execute(sa.text("INSERT INTO users (username) VALUES ('ana')"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        row = conn.execute(
            sa.text("SELECT stale_after_min, idle_below_kmh FROM organizations")
        ).one()
        assert tuple(row) == (10, 3)
        assert conn.execute(sa.text("SELECT token_version FROM users")).scalar() == 0
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE organizations SET stale_after_min = 1"))
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE organizations SET idle_below_kmh = 99"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        assert {c["name"] for c in sa.inspect(conn).get_columns("organizations")} == {"id", "name"}
        assert {c["name"] for c in sa.inspect(conn).get_columns("users")} == {"id", "username"}
