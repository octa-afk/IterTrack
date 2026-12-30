"""Reportes de flota: alcance por organización, tramos, resumen, registros y CSV."""

import csv
import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import source.services.reports as reports
from source.main import app
from source.models.device import Device, DeviceAssignment
from source.models.ingestion import IngestedPoint, RejectedIngestPoint
from source.models.truck import TrackingPoint, Truck
from source.services.auth import get_current_user

NOW = datetime.now(UTC)
T0 = NOW - timedelta(hours=3)


def _point(db, truck_id, at, lat, speed, long=-64.18):
    db.add(
        TrackingPoint(
            truck_id=truck_id, lat=lat, long=long, speed=speed, heading=90, recorded_at=at
        )
    )


def _drive(db, truck_id, start, n=10, lat0=-31.40, speed=40.0, step_s=10):
    """`n` puntos en movimiento, ~110 m entre cada uno. Devuelve el instante siguiente."""
    for i in range(n):
        _point(db, truck_id, start + timedelta(seconds=step_s * i), lat0 + 0.001 * i, speed)
    return start + timedelta(seconds=step_s * n)


def _park(db, truck_id, start, seconds, lat=-31.39, step_s=30):
    for i in range(seconds // step_s):
        _point(db, truck_id, start + timedelta(seconds=step_s * i), lat, 0.0)
    return start + timedelta(seconds=seconds)


def _get(client, path, **params):
    return client.get(f"/reports/{path}", params=params)


# --- acceso y alcance -------------------------------------------------------


@pytest.mark.parametrize("path", ["positions", "drives", "stops", "summary", "logs"])
def test_sin_token_responde_401(db_session, path):
    with TestClient(app) as anonimo:
        assert anonimo.get(f"/reports/{path}").status_code == 401


def test_un_miembro_puede_leer_reportes(client, db_session, test_user, test_truck):
    app.dependency_overrides[get_current_user] = lambda: test_user
    _point(db_session, test_truck.id, NOW - timedelta(minutes=5), -31.4, 10)
    db_session.commit()
    assert test_user.role == "member"
    assert len(_get(client, "positions").json()["items"]) == 1


def test_no_mezcla_camiones_de_otra_organizacion(admin_client, db_session, test_truck, test_org2):
    ajeno = Truck(id=2, plate="AJENO1", organization_id=test_org2.id)
    db_session.add(ajeno)
    _point(db_session, test_truck.id, NOW - timedelta(minutes=5), -31.4, 10)
    _point(db_session, ajeno.id, NOW - timedelta(minutes=5), -31.5, 10)
    db_session.commit()

    plates = {i["plate"] for i in _get(admin_client, "positions").json()["items"]}
    assert plates == {"TEST123"}
    assert _get(admin_client, "positions", truck_id=2).status_code == 404
    for path in ("drives", "stops", "summary", "logs"):
        assert _get(admin_client, path, truck_id=2).status_code == 404


def test_platform_admin_ve_todas_las_organizaciones(
    platform_client, db_session, test_truck, test_org2
):
    db_session.add(Truck(id=2, plate="AJENO1", organization_id=test_org2.id))
    _point(db_session, 1, NOW - timedelta(minutes=5), -31.4, 10)
    _point(db_session, 2, NOW - timedelta(minutes=5), -31.5, 10)
    db_session.commit()

    plates = {i["plate"] for i in _get(platform_client, "positions").json()["items"]}
    assert plates == {"TEST123", "AJENO1"}


# --- período ----------------------------------------------------------------


def test_periodo_invertido_o_demasiado_largo_es_422(admin_client, test_truck):
    desde = (NOW - timedelta(hours=1)).isoformat()
    hasta = NOW.isoformat()
    assert _get(admin_client, "positions", **{"from": hasta, "to": desde}).status_code == 422
    largo = (NOW - timedelta(days=40)).isoformat()
    respuesta = _get(admin_client, "positions", **{"from": largo, "to": hasta})
    assert respuesta.status_code == 422
    assert "31" in respuesta.json()["detail"]


def test_el_rango_filtra_por_la_hora_de_medicion(admin_client, db_session, test_truck):
    _point(db_session, 1, NOW - timedelta(hours=30), -31.4, 10)
    _point(db_session, 1, NOW - timedelta(hours=1), -31.4, 10)
    db_session.commit()

    assert len(_get(admin_client, "positions").json()["items"]) == 1  # últimas 24 h
    desde = (NOW - timedelta(hours=31)).isoformat()
    todo = _get(admin_client, "positions", **{"from": desde, "to": NOW.isoformat()})
    assert len(todo.json()["items"]) == 2


# --- posiciones -------------------------------------------------------------


def test_posiciones_del_mas_nuevo_al_mas_viejo_y_truncadas(
    admin_client, db_session, test_truck, monkeypatch
):
    for minutes in (30, 20, 10):
        _point(db_session, 1, NOW - timedelta(minutes=minutes), -31.4, 10)
    db_session.commit()
    monkeypatch.setattr(reports, "MAX_ROWS", 2)

    body = _get(admin_client, "positions").json()
    assert body["truncated"] is True
    assert len(body["items"]) == 2
    assert body["items"][0]["recorded_at"] > body["items"][1]["recorded_at"]


# --- recorridos y detenciones -----------------------------------------------


def test_un_alto_largo_separa_dos_recorridos(admin_client, db_session, test_truck):
    fin = _drive(db_session, 1, T0)
    fin = _park(db_session, 1, fin, 300)  # 5 min detenido
    _drive(db_session, 1, fin, lat0=-31.39)
    db_session.commit()

    drives = _get(admin_client, "drives").json()
    stops = _get(admin_client, "stops").json()
    assert len(drives) == 2
    assert len(stops) == 1
    assert stops[0]["duration_s"] >= 240
    assert drives[0]["start_at"] > drives[1]["start_at"]  # el más nuevo primero
    primero = drives[1]
    assert 900 < primero["distance_m"] < 1100  # 9 saltos de ~111 m
    assert primero["max_speed_kmh"] == 40
    assert primero["plate"] == "TEST123"


def test_un_semaforo_no_parte_el_recorrido(admin_client, db_session, test_truck):
    fin = _drive(db_session, 1, T0)
    fin = _park(db_session, 1, fin, 60)  # 1 min: menos que MIN_STOP
    _drive(db_session, 1, fin, lat0=-31.39)
    db_session.commit()

    assert len(_get(admin_client, "drives").json()) == 1
    assert _get(admin_client, "stops").json() == []


def test_un_corte_de_senal_no_une_los_tramos(admin_client, db_session, test_truck):
    fin = _drive(db_session, 1, T0)
    _drive(db_session, 1, fin + timedelta(minutes=30), lat0=-31.39)  # > STALE_AFTER
    db_session.commit()

    assert len(_get(admin_client, "drives").json()) == 2


def test_ruido_de_gps_no_es_un_recorrido(admin_client, db_session, test_truck):
    for i in range(5):  # 5 puntos con velocidad, pero a pocos metros
        _point(db_session, 1, T0 + timedelta(seconds=10 * i), -31.4 + 0.00001 * i, 8.0)
    db_session.commit()

    assert _get(admin_client, "drives").json() == []


# --- resumen ----------------------------------------------------------------


def test_resumen_por_camion(admin_client, db_session, test_truck, test_org):
    db_session.add(Truck(id=2, plate="SINDAT", organization_id=test_org.id))
    fin = _drive(db_session, 1, T0)
    _park(db_session, 1, fin, 300)
    db_session.commit()

    filas = {r["plate"]: r for r in _get(admin_client, "summary").json()}
    ok = filas["TEST123"]
    assert ok["drives"] == 1 and ok["stops"] == 1
    assert 900 < ok["distance_m"] < 1100
    assert 35 < ok["avg_speed_kmh"] < 45
    assert ok["max_speed_kmh"] == 40
    assert ok["moving_s"] == 90
    assert ok["stopped_s"] >= 240
    assert ok["points"] == 20
    vacio = filas["SINDAT"]  # sin telemetría: aparece, en cero
    assert vacio["points"] == 0 and vacio["first_at"] is None and vacio["distance_m"] == 0


def test_demasiados_puntos_piden_acotar(admin_client, db_session, test_truck, monkeypatch):
    _drive(db_session, 1, T0, n=10)
    db_session.commit()
    monkeypatch.setattr(reports, "MAX_POINTS", 5)

    respuesta = _get(admin_client, "summary")
    assert respuesta.status_code == 422
    assert "acotá" in respuesta.json()["detail"]


# --- registros de ingesta ---------------------------------------------------


def _equipo(db, org_id, truck_id, identifier="SIM-001"):
    device = Device(identifier=identifier, token_hash=identifier * 4, organization_id=org_id)
    db.add(device)
    db.flush()
    assignment = DeviceAssignment(device_id=device.id, truck_id=truck_id, valid_from=T0)
    db.add(assignment)
    db.flush()
    return device, assignment


def test_registros_mezclan_aceptados_y_rechazados(
    platform_client, db_session, test_truck, test_org
):
    device, assignment = _equipo(db_session, test_org.id, test_truck.id)
    db_session.add(
        IngestedPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            truck_id=test_truck.id,
            batch_id="b1",
            sequence=1,
            lat=-31.4,
            long=-64.18,
            speed=30,
            heading=10,
            recorded_at=NOW - timedelta(minutes=10),
            received_at=NOW - timedelta(minutes=9),
        )
    )
    db_session.add(
        RejectedIngestPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            batch_id="b2",
            sequence=2,
            reason="invalid_point",
            raw_payload='{"lat": 999}',
            rejected_at=NOW - timedelta(minutes=2),
        )
    )
    db_session.commit()

    items = _get(platform_client, "logs").json()["items"]
    assert [i["result"] for i in items] == ["rejected", "accepted"]  # el más nuevo primero
    rechazado, aceptado = items
    assert rechazado["reason"] == "invalid_point"
    assert rechazado["data"] == '{"lat": 999}'
    assert rechazado["device"] == "SIM-001" and rechazado["plate"] == "TEST123"
    assert aceptado["reason"] is None
    assert json.loads(aceptado["data"])["speed"] == 30


def test_registros_de_otra_organizacion_no_se_ven(
    admin_client, db_session, test_truck, test_org, test_org2
):
    ajeno = Truck(id=2, plate="AJENO1", organization_id=test_org2.id)
    db_session.add(ajeno)
    db_session.flush()
    device, assignment = _equipo(db_session, test_org2.id, ajeno.id, "SIM-AJENO")
    db_session.add(
        RejectedIngestPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            batch_id="x",
            sequence=1,
            reason="no_assignment",
            raw_payload="{}",
            rejected_at=NOW - timedelta(minutes=1),
        )
    )
    db_session.commit()

    assert _get(admin_client, "logs").json()["items"] == []


def test_registros_filtrados_por_camion(admin_client, db_session, test_truck, test_org):
    otro = Truck(id=2, plate="OTRO22", organization_id=test_org.id)
    db_session.add(otro)
    db_session.flush()
    for truck, ident in ((test_truck, "SIM-1"), (otro, "SIM-2")):
        device, assignment = _equipo(db_session, test_org.id, truck.id, ident)
        db_session.add(
            RejectedIngestPoint(
                device_id=device.id,
                assignment_id=assignment.id,
                batch_id=ident,
                sequence=1,
                reason="invalid_point",
                raw_payload="{}",
                rejected_at=NOW - timedelta(minutes=1),
            )
        )
    db_session.commit()

    assert len(_get(admin_client, "logs").json()["items"]) == 2
    solo = _get(admin_client, "logs", truck_id=2).json()["items"]
    assert [i["device"] for i in solo] == ["SIM-2"]


def test_el_dato_rechazado_largo_se_recorta(platform_client, db_session, test_truck, test_org):
    device, assignment = _equipo(db_session, test_org.id, test_truck.id)
    db_session.add(
        RejectedIngestPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            batch_id="b",
            sequence=1,
            reason="invalid_point",
            raw_payload="x" * 10_000,
            rejected_at=NOW - timedelta(minutes=1),
        )
    )
    db_session.commit()

    data = _get(platform_client, "logs").json()["items"][0]["data"]
    assert len(data) == reports.MAX_DATA_CHARS + 1 and data.endswith("…")


@pytest.mark.parametrize(
    ("fixture", "ve_datos"),
    [("admin_client", False), ("client", False), ("platform_client", True)],
)
def test_el_dato_crudo_es_solo_de_plataforma(
    request, db_session, test_user, test_truck, test_org, fixture, ve_datos
):
    cliente = request.getfixturevalue(fixture)
    if fixture == "client":
        app.dependency_overrides[get_current_user] = lambda: test_user
    device, assignment = _equipo(db_session, test_org.id, test_truck.id)
    db_session.add(
        RejectedIngestPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            batch_id="b",
            sequence=1,
            reason="invalid_point",
            raw_payload='{"secreto": 1}',
            rejected_at=NOW - timedelta(minutes=1),
        )
    )
    db_session.commit()

    fila = _get(cliente, "logs").json()["items"][0]
    assert ("data" in fila) is ve_datos
    assert fila["reason"] == "invalid_point" and fila["plate"] == "TEST123"

    respuesta = _get(cliente, "logs", format="csv")
    filas = _filas_csv(respuesta)
    assert ("Datos" in filas[0]) is ve_datos
    assert ("secreto" in respuesta.text) is ve_datos
    assert len(filas[1]) == len(filas[0])
    assert filas[1][4] == "Punto inválido"


# --- CSV --------------------------------------------------------------------


def _filas_csv(respuesta):
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="' in respuesta.headers["content-disposition"]
    assert respuesta.content.startswith(b"\xef\xbb\xbf")  # BOM para Excel
    return list(
        csv.reader(io.StringIO(respuesta.content.decode("utf-8-sig")), delimiter=";")
    )


def test_csv_de_posiciones(admin_client, db_session, test_truck):
    _point(db_session, 1, NOW - timedelta(minutes=5), -31.4, 22.5)
    db_session.commit()

    filas = _filas_csv(_get(admin_client, "positions", format="csv"))
    assert filas[0] == [
        "Fecha (hora de Córdoba)",
        "Patente",
        "Latitud",
        "Longitud",
        "Velocidad (km/h)",
        "Rumbo (°)",
    ]
    assert filas[1][1] == "TEST123" and filas[1][4] == "22,5"


@pytest.mark.parametrize("path", ["drives", "stops", "summary", "logs"])
def test_csv_de_cada_reporte_trae_encabezado(admin_client, test_truck, path):
    filas = _filas_csv(_get(admin_client, path, format="csv"))
    assert len(filas) >= 1
    assert ("Equipo" if path == "logs" else "Patente") in filas[0]


def test_csv_no_ejecuta_formulas(admin_client, db_session, test_org):
    db_session.add(Truck(id=7, plate="=HYPERLINK(1)", organization_id=test_org.id))
    _point(db_session, 7, NOW - timedelta(minutes=5), -31.4, 10)
    db_session.commit()

    filas = _filas_csv(_get(admin_client, "positions", format="csv"))
    assert filas[1][1] == "'=HYPERLINK(1)"
    assert filas[1][2] == "-31,400000"  # el número negativo no es texto: sin comilla


@pytest.mark.parametrize("prefijo", ["+", "-", "@"])
def test_csv_bloquea_cada_prefijo_de_formula(admin_client, db_session, test_org, prefijo):
    db_session.add(Truck(id=7, plate=f"{prefijo}CMD", organization_id=test_org.id))
    _point(db_session, 7, NOW - timedelta(minutes=5), -31.4, 10)
    db_session.commit()

    assert _filas_csv(_get(admin_client, "positions", format="csv"))[1][1] == f"'{prefijo}CMD"


def test_csv_usa_punto_y_coma_y_coma_decimal(admin_client, db_session, test_truck):
    _point(db_session, 1, NOW - timedelta(minutes=5), -31.4, 22.5)
    db_session.commit()

    crudo = _get(admin_client, "positions", format="csv").content.decode("utf-8-sig")
    linea = crudo.splitlines()[1]
    assert linea.count(";") == 5
    assert "-31,400000;-64,180000;22,5;90" in linea


def test_csv_fecha_en_hora_de_cordoba(admin_client, db_session, test_truck):
    _point(db_session, 1, datetime(2026, 3, 5, 15, 30, 45, tzinfo=UTC), -31.4, 10)
    db_session.commit()

    respuesta = _get(
        admin_client,
        "positions",
        format="csv",
        **{"from": "2026-03-05T00:00:00Z", "to": "2026-03-06T00:00:00Z"},
    )
    assert _filas_csv(respuesta)[1][0] == "05/03/2026 12:30:45"  # UTC-3


def test_csv_zona_horaria_configurable(admin_client, db_session, test_truck, monkeypatch):
    monkeypatch.setattr(reports.settings, "report_timezone", "UTC")
    _point(db_session, 1, datetime(2026, 3, 5, 15, 30, 45, tzinfo=UTC), -31.4, 10)
    db_session.commit()

    filas = _filas_csv(
        _get(
            admin_client,
            "positions",
            format="csv",
            **{"from": "2026-03-05T00:00:00Z", "to": "2026-03-06T00:00:00Z"},
        )
    )
    assert filas[0][0] == "Fecha (hora UTC)"
    assert filas[1][0] == "05/03/2026 15:30:45"


def test_csv_redondea_sin_ruido_de_coma_flotante(admin_client, db_session, test_truck):
    db_session.add(
        TrackingPoint(
            truck_id=1,
            lat=-31.123456789,
            long=-64.1,
            speed=22.300000000000004,
            heading=89.99999999,
            recorded_at=NOW - timedelta(minutes=5),
        )
    )
    db_session.commit()

    fila = _filas_csv(_get(admin_client, "positions", format="csv"))[1]
    assert fila[2:] == ["-31,123457", "-64,100000", "22,3", "90"]


def test_csv_de_recorridos_en_km_y_horas(admin_client, db_session, test_truck):
    _drive(db_session, 1, T0)
    db_session.commit()

    filas = _filas_csv(_get(admin_client, "drives", format="csv"))
    assert "Distancia (km)" in filas[0] and "Duración (h:mm:ss)" in filas[0]
    assert "Inicio (hora de Córdoba)" in filas[0]
    fila = dict(zip(filas[0], filas[1], strict=True))
    assert fila["Duración (h:mm:ss)"] == "0:01:30"
    assert fila["Distancia (km)"].startswith("0,9") or fila["Distancia (km)"].startswith("1,0")
    assert len(fila["Distancia (km)"].split(",")[1]) == 2
    assert fila["Velocidad máxima (km/h)"] == "40,0"
    assert fila["Latitud inicial"] == "-31,400000"


def test_csv_de_detenciones_y_resumen(admin_client, db_session, test_truck):
    fin = _drive(db_session, 1, T0)
    _park(db_session, 1, fin, 3750)  # 125 puntos cada 30 s: 1 h 2 min
    db_session.commit()

    stops = _filas_csv(_get(admin_client, "stops", format="csv"))
    assert dict(zip(stops[0], stops[1], strict=True))["Duración (h:mm:ss)"] == "1:02:00"
    resumen = _filas_csv(_get(admin_client, "summary", format="csv"))
    fila = dict(zip(resumen[0], resumen[1], strict=True))
    assert fila["En movimiento (h:mm:ss)"] == "0:01:30"
    assert fila["Detenido (h:mm:ss)"] == "1:02:00"
    assert fila["Puntos"] == "135"


def test_csv_resumen_sin_datos_deja_celdas_vacias(admin_client, test_truck):
    fila = _filas_csv(_get(admin_client, "summary", format="csv"))[1]
    assert fila[1] == "0" and fila[2] == "" and fila[3] == ""


def test_csv_de_registros_en_espanol(platform_client, db_session, test_truck, test_org):
    device, assignment = _equipo(db_session, test_org.id, test_truck.id)
    db_session.add(
        RejectedIngestPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            batch_id="b",
            sequence=1,
            reason="no_assignment",
            raw_payload="{}",
            rejected_at=NOW - timedelta(minutes=2),
        )
    )
    db_session.add(
        IngestedPoint(
            device_id=device.id,
            assignment_id=assignment.id,
            truck_id=test_truck.id,
            batch_id="b1",
            sequence=1,
            lat=-31.4,
            long=-64.18,
            speed=30,
            heading=10,
            recorded_at=NOW - timedelta(minutes=10),
            received_at=NOW - timedelta(minutes=9),
        )
    )
    db_session.commit()

    filas = _filas_csv(_get(platform_client, "logs", format="csv"))
    assert filas[0][3:5] == ["Resultado", "Motivo"]
    assert filas[1][3:5] == ["Rechazado", "Sin camión asignado"]
    assert filas[2][3:5] == ["Aceptado", ""]
    # El JSON conserva los códigos.
    assert _get(platform_client, "logs").json()["items"][0]["reason"] == "no_assignment"


@pytest.mark.parametrize(
    ("codigo", "texto"),
    [
        ("invalid_point", "Punto inválido"),
        ("no_assignment", "Sin camión asignado"),
        ("inactive_truck", "Camión inactivo"),
        ("no_truck", "Camión inexistente"),
        ("otro_motivo", "otro_motivo"),
    ],
)
def test_csv_traduce_cada_motivo(codigo, texto):
    assert reports._format_cell(codigo, "reason", reports._report_tz()) == texto


def test_csv_truncado_agrega_nota_y_cabecera(admin_client, db_session, test_truck, monkeypatch):
    for minutes in (30, 20, 10):
        _point(db_session, 1, NOW - timedelta(minutes=minutes), -31.4, 10)
    db_session.commit()
    monkeypatch.setattr(reports, "CSV_MAX_ROWS", 2)

    respuesta = _get(admin_client, "positions", format="csv")
    assert respuesta.headers["x-truncated"] == "true"
    filas = _filas_csv(respuesta)
    assert len(filas) == 1 + 2 + 1
    assert filas[-1][0] == "Se muestran las primeras 2 filas; acotá el período o el camión"
    assert set(filas[-1][1:]) == {""} and len(filas[-1]) == len(filas[0])
    # La pantalla sigue con su propio tope.
    assert len(_get(admin_client, "positions").json()["items"]) == 3


def test_csv_con_mas_filas_que_la_pantalla_no_se_trunca(
    admin_client, db_session, test_truck, monkeypatch
):
    for minutes in (30, 20, 10):
        _point(db_session, 1, NOW - timedelta(minutes=minutes), -31.4, 10)
    db_session.commit()
    monkeypatch.setattr(reports, "MAX_ROWS", 2)

    json_ = _get(admin_client, "positions").json()
    assert json_["truncated"] is True and len(json_["items"]) == 2
    respuesta = _get(admin_client, "positions", format="csv")
    assert "x-truncated" not in respuesta.headers
    assert len(_filas_csv(respuesta)) == 4


@pytest.mark.parametrize("path", ["drives", "stops", "summary"])
def test_csv_truncado_de_tramos_y_resumen(admin_client, db_session, test_org, monkeypatch, path):
    for i in range(1, 4):
        db_session.add(Truck(id=10 + i, plate=f"TR{i}", organization_id=test_org.id))
        fin = _drive(db_session, 10 + i, T0)
        _park(db_session, 10 + i, fin, 300)
    db_session.commit()
    monkeypatch.setattr(reports, "CSV_MAX_ROWS", 2)

    respuesta = _get(admin_client, path, format="csv")
    assert respuesta.headers["x-truncated"] == "true"
    assert _filas_csv(respuesta)[-1][0].startswith("Se muestran las primeras 2 filas")


def test_csv_de_registros_truncado(platform_client, db_session, test_truck, test_org, monkeypatch):
    device, assignment = _equipo(db_session, test_org.id, test_truck.id)
    for n in range(3):
        db_session.add(
            RejectedIngestPoint(
                device_id=device.id,
                assignment_id=assignment.id,
                batch_id=f"b{n}",
                sequence=n,
                reason="invalid_point",
                raw_payload="{}",
                rejected_at=NOW - timedelta(minutes=n + 1),
            )
        )
    db_session.commit()
    monkeypatch.setattr(reports, "CSV_MAX_ROWS", 2)

    respuesta = _get(platform_client, "logs", format="csv")
    assert respuesta.headers["x-truncated"] == "true"
    assert len(_filas_csv(respuesta)) == 4


def test_formato_desconocido_es_422(admin_client, test_truck):
    assert _get(admin_client, "positions", format="xml").status_code == 422


# --- fechas extremas --------------------------------------------------------

REPORTES = ["positions", "drives", "stops", "speeding", "summary", "logs"]


@pytest.mark.parametrize("path", REPORTES)
@pytest.mark.parametrize(
    "params",
    [
        # No se pueden llevar a UTC.
        {"from": "0001-01-01T00:00:00+14:00"},
        {"to": "0001-01-01T00:00:00+14:00"},
        {"from": "9999-12-31T23:59:59-14:00"},
        {"to": "9999-12-31T23:59:59-14:00"},
        {"from": "0001-01-01T00:00:00+14:00", "to": "9999-12-31T23:59:59-14:00"},
        # Entran en UTC, pero 24 h antes ya no existe.
        {"to": "0001-01-01T00:00:00"},
        {"to": "0001-01-01T12:00:00Z"},
    ],
    ids=lambda p: "&".join(f"{k}={v}" for k, v in p.items()),
)
def test_una_fecha_fuera_de_rango_es_422(admin_client, test_truck, path, params):
    respuesta = _get(admin_client, path, **params)

    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "Fecha fuera de rango"


@pytest.mark.parametrize("path", REPORTES)
@pytest.mark.parametrize("zona", ["", "Z"])
def test_los_demas_errores_de_rango_no_cambian(admin_client, test_truck, path, zona):
    """Fechas extremas que sí entran en UTC: siguen los mensajes de siempre."""
    largo = _get(admin_client, path, **{"from": f"0001-01-01T00:00:00{zona}"})
    futuro = _get(admin_client, path, **{"from": f"9999-12-31T23:59:59{zona}"})

    assert (largo.status_code, futuro.status_code) == (422, 422)
    assert largo.json()["detail"] == "El rango no puede superar 31 días"
    assert futuro.json()["detail"] == "`from` debe ser anterior a `to`"


def test_el_csv_con_una_fecha_fuera_de_rango_tambien_es_422(admin_client, test_truck):
    respuesta = _get(
        admin_client, "positions", format="csv", to="9999-12-31T23:59:59-14:00"
    )
    assert respuesta.status_code == 422
    assert respuesta.json()["detail"] == "Fecha fuera de rango"
