"""`seed_demo --history-days`: recorridos pasados sólo para la demo."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from scripts.demo_history import HORA_LOCAL, MAX_HISTORY_DAYS, seed_history
from scripts.seed_demo import DemoSeedConfig, seed_demo, seed_demo_history
from source.database.database import get_db
from source.main import app
from source.models.alert import Alert
from source.models.destination import Trip
from source.models.device import Device, DeviceAssignment
from source.models.ingestion import IngestedPoint, RejectedIngestPoint
from source.models.organization import Organization
from source.models.truck import TrackingPoint, Truck
from source.models.user import User
from source.services.auth import get_current_user
from source.services.reports import MAX_POINTS


def _config() -> DemoSeedConfig:
    return DemoSeedConfig(
        org_name="Demo Corp",
        admin_username="demo-admin",
        admin_email="demo-admin@example.com",
        admin_full_name="Demo Admin",
        admin_password="clave-larga-de-prueba",
        member_username="demo",
        member_email="demo@example.com",
        member_full_name="Demo",
        member_password="clave-larga-de-prueba",
        truck_count=3,
        base_id=1,
        base_plate="ABC123",
        device_prefix="SIM",
    )


@pytest.fixture()
def demo(db_session):
    seed_demo(db_session, _config())
    return db_session.query(Organization).filter_by(name="Demo Corp").one()


def _reportes(db_session) -> TestClient:
    admin = db_session.query(User).filter_by(username="demo-admin").one()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: admin
    return TestClient(app)


def _medianoche_de_hoy() -> datetime:
    return datetime.now(HORA_LOCAL).replace(hour=0, minute=0, second=0, microsecond=0)


def _rango(dias: int) -> dict[str, str]:
    fin = datetime.now(UTC)
    return {"from": (fin - timedelta(days=dias)).isoformat(), "to": fin.isoformat()}


def _utc(momento: datetime) -> datetime:
    return momento.replace(tzinfo=UTC)


def test_siete_dias_llenan_los_cinco_reportes(db_session, demo):
    resultado = seed_demo_history(db_session, _config(), 7)

    assert resultado.skipped_trucks == []
    assert resultado.points == db_session.query(TrackingPoint).count()
    assert resultado.points == db_session.query(IngestedPoint).count()
    assert resultado.rejected > 0
    assert resultado.points < MAX_POINTS / 4  # margen para la telemetría en vivo

    try:
        with _reportes(db_session) as client:
            rango = _rango(8)
            positions = client.get("/reports/positions", params=rango).json()
            drives = client.get("/reports/drives", params=rango).json()
            stops = client.get("/reports/stops", params=rango).json()
            summary = client.get("/reports/summary", params=rango).json()
            logs = client.get("/reports/logs", params=rango).json()
    finally:
        app.dependency_overrides.clear()

    assert positions["items"] and logs["items"]
    assert {row["result"] for row in logs["items"]} == {"accepted", "rejected"}
    assert {row["plate"] for row in drives} == {"ABC123", "DEF456", "XYZ789"}
    assert len(drives) > 20
    assert stops and all(row["duration_s"] >= 120 for row in stops)
    assert all(row["distance_m"] > 1000 and row["stops"] > 0 for row in summary)
    assert any(row["max_speed_kmh"] > demo.speed_limit_kmh for row in summary)
    assert all(row["avg_speed_kmh"] < 70 for row in summary)


def test_son_dias_anteriores_en_horario_laboral_y_con_actividad_distinta(db_session, demo):
    seed_demo_history(db_session, _config(), 14)

    horas = [
        _utc(p.recorded_at).astimezone(HORA_LOCAL) for p in db_session.query(TrackingPoint)
    ]
    assert max(horas) < _medianoche_de_hoy()
    assert min(horas) >= _medianoche_de_hoy() - timedelta(days=14)
    assert all(7 <= h.hour < 20 for h in horas)
    por_dia: dict = {}
    for h in horas:
        por_dia[h.date()] = por_dia.get(h.date(), 0) + 1
    laborables = [n for dia, n in por_dia.items() if dia.weekday() < 5]
    finde = [por_dia.get(dia, 0) for dia in _ultimos_dias(14) if dia.weekday() >= 5]
    assert len(set(laborables)) > 1
    assert sum(finde) / len(finde) < sum(laborables) / len(laborables) * 0.6


def _ultimos_dias(n: int):
    hoy = _medianoche_de_hoy().date()
    return [hoy - timedelta(days=atras) for atras in range(1, n + 1)]


def test_el_mes_entero_entra_en_el_tope_de_los_reportes(db_session, demo):
    resultado = seed_demo_history(db_session, _config(), MAX_HISTORY_DAYS)

    assert resultado.points < MAX_POINTS


def test_repetirlo_no_duplica_ni_mueve_los_viajes(db_session, demo):
    antes = [(t.status, [s.status for s in t.stops]) for t in db_session.query(Trip)]
    primero = seed_demo_history(db_session, _config(), 7)
    segundo = seed_demo_history(db_session, _config(), 7)

    assert segundo.points == 0 and segundo.rejected == 0
    assert db_session.query(TrackingPoint).count() == primero.points
    assert [(t.status, [s.status for s in t.stops]) for t in db_session.query(Trip)] == antes
    assert db_session.query(Alert).count() == 0


def test_se_regenera_igual_despues_de_que_el_simulador_borre_el_recorrido(db_session, demo):
    """`DELETE /trucks/{id}/iter` borra posiciones pero no lo ingerido."""
    primero = seed_demo_history(db_session, _config(), 7)
    columnas = (TrackingPoint.truck_id, TrackingPoint.recorded_at, TrackingPoint.lat)
    original = db_session.query(*columnas).order_by(*columnas).all()
    db_session.query(TrackingPoint).delete()
    db_session.commit()

    segundo = seed_demo_history(db_session, _config(), 7)

    assert segundo.points == primero.points
    assert db_session.query(IngestedPoint).count() == primero.points
    assert db_session.query(RejectedIngestPoint).count() == primero.rejected
    assert db_session.query(*columnas).order_by(*columnas).all() == original


def test_no_toca_otras_organizaciones_ni_camiones_con_hardware_real(db_session, demo):
    ajena = Organization(name="Cliente", invitation_code="CLIENTE")
    db_session.add(ajena)
    db_session.flush()
    db_session.add(Truck(id=50, plate="CLI001", organization_id=ajena.id))
    # El camión 2 pasa a tener un ESP32 de verdad.
    abierta = db_session.query(DeviceAssignment).filter_by(truck_id=2, valid_to=None).one()
    abierta.valid_to = datetime.now(UTC)
    real = Device(identifier="ESP32-REAL", token_hash="h" * 64, organization_id=demo.id)
    db_session.add(real)
    db_session.flush()
    db_session.add(DeviceAssignment(device_id=real.id, truck_id=2))
    db_session.commit()

    resultado = seed_demo_history(db_session, _config(), 7)

    assert resultado.skipped_trucks == [2]
    camiones = {truck_id for (truck_id,) in db_session.query(TrackingPoint.truck_id).distinct()}
    assert camiones == {1, 3}


def test_un_camion_de_la_flota_que_ya_no_es_de_la_demo_se_saltea(db_session, demo):
    ajena = Organization(name="Cliente", invitation_code="CLIENTE")
    db_session.add(ajena)
    db_session.flush()
    db_session.get(Truck, 3).organization_id = ajena.id
    db_session.commit()

    resultado = seed_demo_history(db_session, _config(), 3)

    assert resultado.skipped_trucks == [3]
    assert db_session.query(TrackingPoint).filter_by(truck_id=3).count() == 0


def test_el_reset_borra_el_historial(db_session, demo):
    seed_demo_history(db_session, _config(), 7)

    seed_demo(db_session, _config(), reset=True)

    assert db_session.query(TrackingPoint).count() == 0
    assert db_session.query(IngestedPoint).count() == 0
    assert db_session.query(RejectedIngestPoint).count() == 0


@pytest.mark.parametrize("dias", [-1, MAX_HISTORY_DAYS + 1])
def test_los_dias_tienen_tope(db_session, demo, dias):
    with pytest.raises(ValueError):
        seed_history(db_session, demo, [], "SIM", dias)


def test_sin_historial_el_seed_no_escribe_posiciones(db_session, demo):
    assert seed_demo_history(db_session, _config(), 0).points == 0
    assert db_session.query(TrackingPoint).count() == 0


@pytest.mark.parametrize(
    "argumentos", [["--history-days", "32"], ["--renew", "--history-days", "1"]]
)
def test_la_linea_de_comandos_rechaza_combinaciones_invalidas(monkeypatch, argumentos):
    from scripts import seed_demo as modulo

    monkeypatch.setattr("sys.argv", ["seed_demo", *argumentos])
    monkeypatch.setattr(modulo, "SessionLocal", lambda: pytest.fail("no debe abrir la base"))

    try:
        assert modulo.main() != 0
    except SystemExit as salida:  # argparse corta antes de volver
        assert salida.code != 0
