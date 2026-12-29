"""Las ocho herramientas por HTTP, con token MCP real y contra la API real."""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from source.database.config import settings
from source.models.alert import Alert
from source.models.destination import Charger, Trip, TripStop
from source.models.device import Device
from source.models.organization import Organization
from source.models.truck import TrackingPoint, Truck
from tests.mcp_apoyo import conectar, crear_usuario, llamar, rpc

HERRAMIENTAS = {
    "flota_en_vivo",
    "listar_viajes",
    "detalle_viaje",
    "resumen_flota",
    "recorridos",
    "detenciones",
    "excesos_velocidad",
    "alertas_equipos",
}
# Datos que ninguna herramienta puede devolver, se pidan o no los nombres.
RESERVADOS = ("NOTA-SECRETA", "CONTACTO-SECRETO", "REF-SECRETA", "@example.com", "NOMBRE-CUENTA")
AJENOS = (
    "ZZZ999",
    "DADOR-AJENO",
    "CALLE-AJENA",
    "CHOFER-AJENO",
    "RECEPTOR-AJENO",
    "EQUIPO-AJENO",
    "PROBLEMA-AJENO",
    "45.987654",
    "133.0",
)


def punto(camion, minutos_atras, speed, lat, lng=-64.18):
    momento = datetime.now(UTC) - timedelta(minutes=minutos_atras)
    return TrackingPoint(
        truck_id=camion.id, lat=lat, long=lng, speed=speed, heading=90, recorded_at=momento
    )


def cargar(db, organizacion, *, patente, dador, calle, chofer, receptor, equipo, problema, lat, maxima):
    """Una empresa con camión, recorrido, detención, viaje y alerta."""
    camion = Truck(plate=patente, organization_id=organizacion.id)
    db.add(camion)
    db.flush()
    # Cinco minutos andando, cinco detenido y un exceso de 30 segundos, casi sin
    # moverse (menos de 100 m) para que no sea otro recorrido.
    for i in range(11):
        db.add(punto(camion, 20 - i * 0.5, 40, lat + i * 0.003))
    for i in range(11):
        db.add(punto(camion, 14 - i * 0.5, 0, lat + 0.03))
    for minutos_atras, speed, avance in ((1.5, 95, 0), (1.25, 97, 0.0001), (1, maxima, 0.0002)):
        db.add(punto(camion, minutos_atras, speed, lat + 0.031 + avance))
    cargador = Charger(
        organization_id=organizacion.id, name=dador, contact="CONTACTO-SECRETO"
    )
    db.add(cargador)
    db.flush()
    viaje = Trip(
        organization_id=organizacion.id,
        charger_id=cargador.id,
        truck_id=camion.id,
        driver_name=chofer,
        departure_at=datetime(2026, 12, 20, 10, 30, tzinfo=UTC),
        status="in_progress",
        external_ref="REF-SECRETA",
        notes="NOTA-SECRETA",
        stops=[
            TripStop(seq=2, address=f"{calle} 200", needs_review=True),
            TripStop(seq=1, address=f"{calle} 100", lat=lat, lng=-64.1, status="delivered"),
            TripStop(seq=3, address=f"{calle} 300", lat=lat, lng=-64.2, receiver=receptor),
        ],
    )
    dispositivo = Device(identifier=equipo, token_hash=equipo, organization_id=organizacion.id)
    db.add_all([viaje, dispositivo])
    db.flush()
    db.add(
        Alert(organization_id=organizacion.id, device_id=dispositivo.id, problem_type=problema)
    )
    db.commit()
    return camion, viaje


@pytest.fixture()
def datos(sesiones):
    with sesiones() as db:
        propia = Organization(name="Empresa Propia", invitation_code="CODIGO-1")
        ajena = Organization(name="Empresa Ajena", invitation_code="CODIGO-2")
        db.add_all([propia, ajena])
        db.commit()
        crear_usuario(db, propia, "lector")
        crear_usuario(db, propia, "jefa", "org_admin")
        crear_usuario(db, ajena, "lector2")
        camion, viaje = cargar(
            db, propia, patente="AB 123 CD", dador="Colchones Uno", calle="Calle Propia",
            chofer="Chofer Propio", receptor="Receptor Propio", equipo="EQUIPO-1",
            problema="no_assignment", lat=-31.4, maxima=100,
        )
        _, viaje_ajeno = cargar(
            db, ajena, patente="ZZZ999", dador="DADOR-AJENO", calle="CALLE-AJENA",
            chofer="CHOFER-AJENO", receptor="RECEPTOR-AJENO", equipo="EQUIPO-AJENO",
            problema="PROBLEMA-AJENO", lat=-45.987654, maxima=133,
        )
        db.add(Truck(plate="SIN000", organization_id=propia.id))
        db.commit()
        return {"viaje": viaje.id, "viaje_ajeno": viaje_ajeno.id, "camion": camion.id}


class Mcp:
    """Una persona conectada."""

    def __init__(self, http, usuario):
        self.http = http
        self.token = conectar(http, usuario).acceso


@pytest.fixture()
def mcp(mcp_api, datos):
    return Mcp(mcp_api, "lector")


def salida(mcp, nombre, args=None):
    resultado = llamar(mcp.http, mcp.token, nombre, args)
    assert not resultado["isError"], resultado["content"][0]["text"]
    return resultado["structuredContent"]


def error(mcp, nombre, args=None):
    resultado = llamar(mcp.http, mcp.token, nombre, args)
    assert resultado["isError"]
    return resultado["content"][0]["text"]


def todas(mcp, viaje_id):
    return {
        n: salida(mcp, n, {"viaje_id": viaje_id} if n == "detalle_viaje" else {})
        for n in sorted(HERRAMIENTAS)
    }


def serializar(resultados):
    return json.dumps(resultados, ensure_ascii=False)


def test_herramientas_declaradas_como_solo_lectura(mcp):
    herramientas = rpc(mcp.http, mcp.token, "tools/list")["tools"]

    assert {h["name"] for h in herramientas} == HERRAMIENTAS
    assert all(h["annotations"]["readOnlyHint"] for h in herramientas)
    assert all(h["description"] for h in herramientas)


def test_flota_en_vivo(mcp, datos):
    flota = salida(mcp, "flota_en_vivo")

    assert flota["total"] == 2 and not flota["recortado"]
    assert flota["limites"]["velocidad_maxima_kmh"] == 90
    andando, mudo = flota["items"]
    assert andando["patente"] == "AB 123 CD"
    assert andando["estado"] == "exceso de velocidad"
    assert andando["velocidad_kmh"] == 100
    assert 0.9 <= andando["minutos_desde_ultimo_reporte"] <= 3
    assert andando["ultimo_reporte"].endswith("-03:00")
    assert mudo["estado"] == "sin señal"
    assert mudo["minutos_desde_ultimo_reporte"] is None
    assert "nunca reportó" in mudo["aclaracion"]


def test_flota_filtrada_por_estado_y_patente(mcp, datos):
    assert [c["patente"] for c in salida(mcp, "flota_en_vivo", {"estado": "sin señal"})["items"]] == ["SIN000"]
    assert salida(mcp, "flota_en_vivo", {"patente": "ab-123-cd"})["total"] == 1
    assert "XXX000" in error(mcp, "flota_en_vivo", {"patente": "XXX000"})


def test_viajes(mcp, datos):
    viaje = salida(mcp, "listar_viajes")["items"][0]
    assert viaje["estado"] == "en curso"
    assert viaje["dador"] == "Colchones Uno"
    assert viaje["patente"] == "AB 123 CD"
    assert viaje["salida"] == "2026-12-20T07:30:00-03:00"
    assert (viaje["paradas_entregadas"], viaje["paradas_total"]) == (1, 3)
    assert viaje["proxima_parada"] == {
        "orden": 2, "direccion": "Calle Propia 200", "estado": "pendiente",
    }
    assert salida(mcp, "listar_viajes", {"estado": "terminado"})["total"] == 0
    assert salida(mcp, "listar_viajes", {"patente": "SIN000"})["total"] == 0

    detalle = salida(mcp, "detalle_viaje", {"viaje_id": datos["viaje"]})
    assert [p["orden"] for p in detalle["paradas"]] == [1, 2, 3]
    assert [p["necesita_ubicacion"] for p in detalle["paradas"]] == [False, True, False]
    assert "No existe un viaje" in error(mcp, "detalle_viaje", {"viaje_id": 9999})


def test_reportes(mcp, datos):
    resumen = salida(mcp, "resumen_flota", {"patente": "AB123CD"})
    fila = resumen["items"][0]
    assert fila["supero_velocidad_maxima"] is True
    assert fila["excesos"] == 1
    assert fila["velocidad_maxima_kmh"] == 100
    assert fila["distancia_km"] > 1
    assert fila["minutos_en_movimiento"] == 5.0
    assert resumen["velocidad_maxima_permitida_kmh"] == 90
    assert resumen["periodo"]["desde"].endswith("-03:00")

    tramo = salida(mcp, "recorridos")["items"][0]
    assert tramo["patente"] == "AB 123 CD" and tramo["duracion_min"] == 5.0
    parado = salida(mcp, "detenciones")["items"][0]
    assert parado["duracion_min"] == 5.0


def test_resumen_informa_los_minutos_sin_datos(mcp, datos, sesiones):
    """Un período pasado y fijo; la organización usa el umbral por defecto, 10 minutos."""
    inicio = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
    with sesiones() as db:
        # Un corte de 620 s y después reporta hasta el final.
        for segundo in (0, 300, 920, 1200):
            momento = inicio + timedelta(seconds=segundo)
            db.add(
                TrackingPoint(
                    truck_id=datos["camion"], lat=-31.4, long=-64.18, speed=0, heading=90,
                    recorded_at=momento,
                )
            )
        db.commit()

    periodo = {"desde": "2026-03-05T12:00:00Z", "hasta": "2026-03-05T12:20:00Z"}
    items = {i["patente"]: i for i in salida(mcp, "resumen_flota", periodo)["items"]}
    assert items["AB 123 CD"]["minutos_sin_datos"] == 10.3
    assert items["AB 123 CD"]["minutos_detenido"] == 9.7  # 300 + 280 s: el corte no es detención
    assert items["SIN000"]["minutos_sin_datos"] == 20.0  # nunca reportó


def test_la_descripcion_del_resumen_aclara_que_es_sin_datos(mcp):
    herramientas = rpc(mcp.http, mcp.token, "tools/list")["tools"]
    descripcion = next(h["description"] for h in herramientas if h["name"] == "resumen_flota")
    texto = " ".join(descripcion.lower().split())  # sin los saltos de línea del docstring

    assert "sin datos" in texto
    # Aclara que no es detención, sin atarse a una redacción exacta.
    aclaracion = texto[texto.index("sin datos") :]
    assert "no" in aclaracion.split() and "deten" in aclaracion
    assert "report" in aclaracion and "sabe" in aclaracion


# Un período pasado y fijo, lejos de los puntos de `cargar`.
INICIO = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
PERIODO = {"desde": "2026-03-05T09:00", "hasta": "2026-03-05T10:00"}


def sembrar(sesiones, camion_id, puntos):
    """`(segundo, velocidad)` desde `INICIO`, cada uno en otra posición."""
    with sesiones() as db:
        for i, (segundo, speed) in enumerate(puntos):
            db.add(
                TrackingPoint(
                    truck_id=camion_id, lat=-31.5 - i * 0.001, long=-64.2 - i * 0.001,
                    speed=speed, heading=90, recorded_at=INICIO + timedelta(seconds=segundo),
                )
            )
        db.commit()


DOS_EXCESOS = [
    (0, 95), (15, 120.5), (35, 110), (45, 60), (100, 100), (110, 100), (125, 101), (130, 60),
]  # fmt: skip


def test_excesos_velocidad(mcp, datos, sesiones):
    sembrar(sesiones, datos["camion"], DOS_EXCESOS)

    excesos = salida(mcp, "excesos_velocidad", PERIODO)
    assert (excesos["total"], excesos["mostrados"], excesos["recortado"]) == (2, 2, False)
    assert excesos["periodo"] == {
        "desde": "2026-03-05T09:00:00-03:00",
        "hasta": "2026-03-05T10:00:00-03:00",
    }
    reciente, viejo = excesos["items"]
    assert reciente["inicio"] == "2026-03-05T09:01:40-03:00"
    assert viejo == {
        "patente": "AB 123 CD",
        "inicio": "2026-03-05T09:00:00-03:00",
        "fin": "2026-03-05T09:00:35-03:00",
        "duracion_s": 35,
        "velocidad_maxima_kmh": 120.5,
        "limite_kmh": 90,
        "hora_pico": "2026-03-05T09:00:15-03:00",
        "latitud": pytest.approx(-31.501),
        "longitud": pytest.approx(-64.201),
    }
    assert type(viejo["duracion_s"]) is int


def test_excesos_por_defecto_son_los_de_las_ultimas_24_horas(mcp, datos, sesiones):
    sembrar(sesiones, datos["camion"], DOS_EXCESOS)
    (exceso,) = salida(mcp, "excesos_velocidad")["items"]
    assert exceso["patente"] == "AB 123 CD" and exceso["velocidad_maxima_kmh"] == 100


def test_excesos_filtrados_por_patente_y_recortados(mcp, datos, sesiones):
    sembrar(sesiones, datos["camion"], DOS_EXCESOS)

    recorte = salida(mcp, "excesos_velocidad", {**PERIODO, "limite": 1})
    assert (recorte["total"], recorte["mostrados"], recorte["recortado"]) == (2, 1, True)
    assert recorte["items"][0]["inicio"] == "2026-03-05T09:01:40-03:00"  # queda el más nuevo
    assert salida(mcp, "excesos_velocidad", {**PERIODO, "patente": "ab-123-cd"})["total"] == 2
    assert salida(mcp, "excesos_velocidad", {**PERIODO, "patente": "SIN000"})["items"] == []


def test_excesos_valida_como_recorridos(mcp, datos):
    herramientas = {h["name"]: h for h in rpc(mcp.http, mcp.token, "tools/list")["tools"]}
    parametros = herramientas["excesos_velocidad"]["inputSchema"]["properties"]
    assert list(parametros) == ["desde", "hasta", "patente", "limite"]
    assert parametros == herramientas["recorridos"]["inputSchema"]["properties"]

    largo = {"desde": "2026-01-01", "hasta": "2026-12-01"}
    invertido = {"desde": PERIODO["hasta"], "hasta": PERIODO["desde"]}
    for args, esperado in (
        ({"patente": "XXX000"}, "XXX000"),
        ({"desde": "ayer"}, "Fecha inválida"),
        (largo, "31 días"),
        (invertido, "anterior"),
        ({"limite": 0}, "limite"),
        ({"limite": 201}, "limite"),
    ):
        assert esperado in error(mcp, "excesos_velocidad", args), args


def test_un_salto_aislado_no_es_haber_superado_la_maxima(mcp, datos, sesiones):
    sembrar(sesiones, datos["camion"], [(0, 60), (10, 150), (20, 60)])

    items = {i["patente"]: i for i in salida(mcp, "resumen_flota", PERIODO)["items"]}
    fila = items["AB 123 CD"]
    assert fila["velocidad_maxima_kmh"] == 150  # la máxima sigue siendo la de cualquier punto
    assert fila["supero_velocidad_maxima"] is False
    assert fila["excesos"] == 0
    assert (items["SIN000"]["supero_velocidad_maxima"], items["SIN000"]["excesos"]) == (False, 0)
    assert salida(mcp, "excesos_velocidad", PERIODO)["items"] == []


def test_el_resumen_cuenta_los_excesos(mcp, datos, sesiones):
    sembrar(sesiones, datos["camion"], DOS_EXCESOS)

    fila = salida(mcp, "resumen_flota", {**PERIODO, "patente": "AB123CD"})["items"][0]
    assert fila["supero_velocidad_maxima"] is True
    assert fila["excesos"] == 2 and type(fila["excesos"]) is int


def test_las_descripciones_explican_los_excesos(mcp):
    """Lo que el modelo tiene que saber, sin atarse a una redacción exacta."""
    textos = {
        h["name"]: " ".join(h["description"].lower().split())
        for h in rpc(mcp.http, mcp.token, "tools/list")["tools"]
    }
    excesos = textos["excesos_velocidad"]
    assert "aislado" in excesos and "gps" in excesos
    assert re.search(r"\b20 s(egundos)?\b", excesos)
    assert re.search(r"límite[^.]*\bactual\b|\bactual\b[^.]*límite", excesos)
    resumen = textos["resumen_flota"]
    assert "velocidad_maxima_kmh" in resumen and "aislado" in resumen
    assert "excesos_velocidad" in resumen
    assert "excesos_velocidad" in textos["alertas_equipos"]
    assert "flota_en_vivo" in textos["alertas_equipos"]


def test_alertas(mcp, datos):
    alerta = salida(mcp, "alertas_equipos")["items"][0]

    assert alerta["equipo"] == "EQUIPO-1"
    assert alerta["problema"] == "Sin camión asignado"
    assert alerta["datos_rechazados"] == 0


def test_recorte_y_limite(mcp, datos):
    flota = salida(mcp, "flota_en_vivo", {"limite": 1})
    assert (flota["total"], flota["mostrados"], flota["recortado"]) == (2, 1, True)
    for limite in (0, 201):
        assert "limite" in error(mcp, "flota_en_vivo", {"limite": limite})


def test_fechas_sin_zona_son_de_cordoba(mcp, datos):
    consultado = salida(mcp, "resumen_flota", {"desde": "2026-12-01", "hasta": "2026-12-05"})
    assert consultado["periodo"] == {
        "desde": "2026-12-01T00:00:00-03:00",
        "hasta": "2026-12-05T23:59:59-03:00",
    }
    assert consultado["items"][0]["puntos_reportados"] == 0
    assert "Fecha inválida" in error(mcp, "recorridos", {"desde": "ayer"})
    assert "31 días" in error(mcp, "recorridos", {"desde": "2026-01-01", "hasta": "2026-12-01"})


def test_sin_datos(mcp_api, sesiones):
    with sesiones() as db:
        vacia = Organization(name="Vacía", invitation_code="CODIGO-3")
        db.add(vacia)
        db.commit()
        crear_usuario(db, vacia, "nueva")
    mcp = Mcp(mcp_api, "nueva")

    for nombre in sorted(HERRAMIENTAS - {"detalle_viaje"}):
        vacio = salida(mcp, nombre)
        assert (vacio["total"], vacio["items"], vacio["recortado"]) == (0, [], False), nombre
    assert "No existe un viaje" in error(mcp, "detalle_viaje", {"viaje_id": 1})


PROPIOS = (
    "AB 123 CD", "Colchones Uno", "Calle Propia", "Chofer Propio", "Receptor Propio",
    "EQUIPO-1", "-31.4",
)  # fmt: skip


@pytest.fixture()
def con_nombres(monkeypatch):
    """Antes de `mcp_api`: el valor se lee al arrancar."""
    monkeypatch.setattr(settings, "mcp_include_names", True)


@pytest.mark.parametrize("usuario", ["lector", "jefa"])
def test_una_empresa_no_ve_nada_de_otra(con_nombres, mcp_api, datos, usuario):
    propia, ajena = Mcp(mcp_api, usuario), Mcp(mcp_api, "lector2")
    # El test no vale si la salida viene vacía: cada una ve todos sus marcadores.
    vista = serializar(todas(propia, datos["viaje"]))
    vista_ajena = serializar(todas(ajena, datos["viaje_ajeno"]))
    for marcador in PROPIOS:
        assert marcador in vista and marcador not in vista_ajena, marcador
    for marcador in AJENOS:
        assert marcador in vista_ajena and marcador not in vista, marcador

    viaje_ajeno = {"viaje_id": datos["viaje_ajeno"]}
    assert "No existe un viaje" in error(propia, "detalle_viaje", viaje_ajeno)
    for nombre in sorted(HERRAMIENTAS - {"detalle_viaje", "alertas_equipos"}):
        assert "No hay un camión" in error(propia, nombre, {"patente": "ZZZ999"}), nombre


def _revisar_nombres(mcp, viaje_id, visibles):
    texto = serializar(todas(mcp, viaje_id))
    for marcador in ("Chofer Propio", "Receptor Propio", '"chofer"', '"destinatario"'):
        assert (marcador in texto) is visibles, marcador
    for marcador in RESERVADOS:
        assert marcador not in texto, marcador


def test_nombres_ocultos_por_defecto(mcp, datos):
    _revisar_nombres(mcp, datos["viaje"], visibles=False)


def test_nombres_visibles_si_se_piden_y_notas_nunca(con_nombres, mcp_api, datos):
    _revisar_nombres(Mcp(mcp_api, "jefa"), datos["viaje"], visibles=True)


def test_un_error_interno_no_muestra_trazas(mcp, monkeypatch):
    def romper(*_args, **_kwargs):
        raise RuntimeError("detalle-interno")

    monkeypatch.setattr("httpx.ASGITransport.handle_async_request", romper)
    mensaje = error(mcp, "flota_en_vivo")
    assert "error interno" in mensaje and "detalle-interno" not in mensaje
