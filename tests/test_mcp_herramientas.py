"""Las ocho herramientas por HTTP, con token MCP real y contra la API real."""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from source.database.config import settings
from source.models.alert import Alert
from source.models.destination import Charger, Trip, TripStop
from source.models.device import Device, DeviceAssignment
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
        "en_curso": False,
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


# --- viajes por fecha y horarios de cada parada -----------------------------

MINIMO = timedelta(microseconds=1)
# El 5 de marzo de 2026 completo en hora de Córdoba (UTC-3).
DIA = "2026-03-05"
DIA_DESDE = datetime(2026, 3, 5, 3, 0, tzinfo=UTC)
DIA_HASTA = datetime(2026, 3, 6, 3, 0, tzinfo=UTC) - MINIMO
SOBRE = {"total", "mostrados", "recortado", "items"}
CAMPOS_VIAJE = {"viaje_id", "estado", "dador", "patente", "salida"}
CAMPOS_LISTADO = CAMPOS_VIAJE | {"paradas_entregadas", "paradas_total", "proxima_parada"}
CAMPOS_PARADA = {
    "orden", "direccion", "estado", "necesita_ubicacion", "llegada", "salida", "minutos_en_parada",
}  # fmt: skip


def agregar_viaje(sesiones, base_id, salida_utc, *, estado="planned", camion_id=None, paradas=()):
    """Otro viaje de la misma empresa y el mismo dador que `base_id`. Devuelve su id."""
    with sesiones() as db:
        base = db.get(Trip, base_id)
        viaje = Trip(
            organization_id=base.organization_id,
            charger_id=base.charger_id,
            truck_id=camion_id,
            departure_at=salida_utc,
            status=estado,
            stops=list(paradas),
        )
        db.add(viaje)
        db.commit()
        return viaje.id


def listar(mcp, **args):
    return [v["viaje_id"] for v in salida(mcp, "listar_viajes", args)["items"]]


def sin_trazas(mensaje):
    for rastro in ("Traceback", "OverflowError", "ValueError", "error interno", "inesperada"):
        assert rastro not in mensaje, mensaje


@pytest.fixture()
def dia(datos, sesiones):
    """Un viaje a cada lado de los dos bordes del día en Córdoba."""
    momentos = {
        "antes": DIA_DESDE - MINIMO,
        "primero": DIA_DESDE,
        "ultimo": DIA_HASTA,
        "despues": DIA_HASTA + MINIMO,
        "futuro": datetime(2099, 1, 1, 12, tzinfo=UTC),
    }
    ids = {n: agregar_viaje(sesiones, datos["viaje"], m) for n, m in momentos.items()}
    return {**ids, "base": datos["viaje"]}


def test_viajes_de_un_dia_completo_en_hora_de_cordoba(mcp, dia):
    assert listar(mcp, desde=DIA, hasta=DIA) == [dia["ultimo"], dia["primero"]]
    assert salida(mcp, "listar_viajes", {"desde": DIA, "hasta": DIA})["periodo"] == {
        "desde": "2026-03-05T00:00:00-03:00",
        "hasta": "2026-03-05T23:59:59-03:00",
    }


def test_viajes_con_una_sola_fecha_dejan_el_otro_lado_abierto(mcp, dia):
    """Ni «24 h antes» ni «ahora»: entran los muy viejos y los que todavía no salieron."""
    desde = salida(mcp, "listar_viajes", {"desde": DIA})
    assert [v["viaje_id"] for v in desde["items"]] == [
        dia["futuro"], dia["base"], dia["despues"], dia["ultimo"], dia["primero"],
    ]  # fmt: skip
    assert desde["periodo"] == {"desde": "2026-03-05T00:00:00-03:00", "hasta": None}

    hasta = salida(mcp, "listar_viajes", {"hasta": "2026-12-31"})
    assert [v["viaje_id"] for v in hasta["items"]] == [
        dia["base"], dia["despues"], dia["ultimo"], dia["primero"], dia["antes"],
    ]  # fmt: skip
    assert hasta["periodo"] == {"desde": None, "hasta": "2026-12-31T23:59:59-03:00"}


def test_viajes_con_hora_incluyen_los_dos_bordes(mcp, datos, sesiones):
    agregar_viaje(sesiones, datos["viaje"], INICIO - MINIMO)
    primero = agregar_viaje(sesiones, datos["viaje"], INICIO)
    ultimo = agregar_viaje(sesiones, datos["viaje"], INICIO + timedelta(hours=1))
    agregar_viaje(sesiones, datos["viaje"], INICIO + timedelta(hours=1) + MINIMO)

    listado = salida(mcp, "listar_viajes", PERIODO)
    assert [v["viaje_id"] for v in listado["items"]] == [ultimo, primero]
    assert listado["periodo"] == {
        "desde": "2026-03-05T09:00:00-03:00",
        "hasta": "2026-03-05T10:00:00-03:00",
    }
    # Iguales es válido: lo que sale en ese instante.
    assert listar(mcp, desde=PERIODO["desde"], hasta=PERIODO["desde"]) == [primero]


def test_viajes_sin_fechas_no_cambian(mcp, dia):
    listado = salida(mcp, "listar_viajes")

    assert set(listado) == SOBRE  # sin `periodo`
    assert [v["viaje_id"] for v in listado["items"]] == [
        dia["futuro"], dia["base"], dia["despues"], dia["ultimo"], dia["primero"], dia["antes"],
    ]  # fmt: skip
    assert all(set(v) == CAMPOS_LISTADO for v in listado["items"])


def test_filtrar_por_fecha_no_cambia_lo_que_trae_cada_viaje(mcp, dia):
    todos = {v["viaje_id"]: v for v in salida(mcp, "listar_viajes")["items"]}
    filtrado = salida(mcp, "listar_viajes", {"desde": "2026-12-20", "hasta": "2026-12-20"})

    assert set(filtrado) == SOBRE | {"periodo"}
    assert filtrado["items"] == [todos[dia["base"]]]


def test_las_fechas_se_combinan_con_estado_patente_y_limite(mcp, datos, sesiones):
    base, camion = datos["viaje"], datos["camion"]
    propio = agregar_viaje(sesiones, base, INICIO, estado="done", camion_id=camion)
    sin_camion = agregar_viaje(sesiones, base, INICIO + timedelta(hours=1), estado="done")
    planificado = agregar_viaje(sesiones, base, INICIO + timedelta(hours=2), camion_id=camion)
    agregar_viaje(sesiones, base, INICIO - timedelta(days=1), estado="done", camion_id=camion)
    dia_pedido = {"desde": DIA, "hasta": DIA}

    assert listar(mcp, **dia_pedido, estado="terminado") == [sin_camion, propio]
    assert listar(mcp, **dia_pedido, patente="ab-123-cd") == [planificado, propio]
    assert listar(mcp, **dia_pedido, patente="AB123CD", estado="terminado") == [propio]
    recorte = salida(mcp, "listar_viajes", {**dia_pedido, "limite": 1})
    assert (recorte["total"], recorte["mostrados"], recorte["recortado"]) == (3, 1, True)
    assert recorte["items"][0]["viaje_id"] == planificado


def test_viajes_sin_resultados_en_el_periodo(mcp, datos):
    listado = salida(mcp, "listar_viajes", PERIODO)
    assert (listado["total"], listado["items"], listado["recortado"]) == (0, [], False)
    assert set(listado["periodo"]) == {"desde", "hasta"}


@pytest.mark.parametrize("lado", ["desde", "hasta"])
@pytest.mark.parametrize("fecha", ["ayer", "05/12/2026", "2026-13-01"])
def test_viajes_con_fecha_invalida_dan_el_mensaje_de_recorridos(mcp, datos, lado, fecha):
    mensaje = error(mcp, "listar_viajes", {lado: fecha})

    assert "Fecha inválida" in mensaje
    # Desde ahí: el SDK podría anteponer el nombre de la herramienta.
    de_recorridos = error(mcp, "recorridos", {lado: fecha})
    assert mensaje[mensaje.index("Fecha") :] == de_recorridos[de_recorridos.index("Fecha") :]


@pytest.mark.parametrize(
    ("desde", "hasta"),
    [("2026-03-06", "2026-03-05"), (PERIODO["hasta"], PERIODO["desde"])],
)
def test_viajes_con_el_periodo_invertido_dan_un_error_claro(mcp, datos, desde, hasta):
    mensaje = error(mcp, "listar_viajes", {"desde": desde, "hasta": hasta})

    assert re.search(r"posterior|anterior", mensaje), mensaje
    sin_trazas(mensaje)


def test_viajes_con_una_fecha_extrema_no_muestran_trazas(mcp, datos):
    """El fin del 31/12/9999 en Córdoba ya no entra en UTC."""
    sin_trazas(error(mcp, "listar_viajes", {"hasta": "9999-12-31"}))


def viaje_con_horarios(sesiones, base_id):
    """Una parada por cada combinación de llegada y salida; `INICIO` son las 9 en Córdoba."""

    def parada(seq, llegada, partida):
        return TripStop(
            seq=seq, address=f"Parada {seq}", lat=-31.4, lng=-64.1,
            receiver="Receptor Propio",
            arrived_at=None if llegada is None else INICIO + timedelta(seconds=llegada),
            departed_at=None if partida is None else INICIO + timedelta(seconds=partida),
        )  # fmt: skip

    return agregar_viaje(
        sesiones, base_id, INICIO,
        paradas=[
            parada(1, 0, 740),  # 12 min 20 s
            parada(2, 1800, 1800),
            parada(3, 3600, None),
            parada(4, None, 3600),
            parada(5, None, None),
            parada(6, 3600, 1800),  # la salida es anterior a la llegada
        ],
    )  # fmt: skip


def test_detalle_con_los_horarios_de_cada_parada(mcp, datos, sesiones):
    viaje_id = viaje_con_horarios(sesiones, datos["viaje"])

    paradas = salida(mcp, "detalle_viaje", {"viaje_id": viaje_id})["paradas"]
    hora = "2026-03-05T{}-03:00".format
    assert [(p["llegada"], p["salida"], p["minutos_en_parada"]) for p in paradas] == [
        (hora("09:00:00"), hora("09:12:20"), 12.3),
        (hora("09:30:00"), hora("09:30:00"), 0.0),
        (hora("10:00:00"), None, None),
        (None, hora("10:00:00"), None),
        (None, None, None),
        (hora("10:00:00"), hora("09:30:00"), None),
    ]


def _revisar_campos(mcp, datos, sesiones, *, nombres):
    """Lista cerrada de campos: un dato nuevo que nadie decidió mostrar hace fallar el test."""
    extra_viaje = {"chofer"} if nombres else set()
    extra_parada = {"destinatario"} if nombres else set()
    ids = [datos["viaje"], viaje_con_horarios(sesiones, datos["viaje"])]
    detalles = [salida(mcp, "detalle_viaje", {"viaje_id": i}) for i in ids]
    listado = salida(mcp, "listar_viajes", {"desde": DIA})

    assert listado["total"] == 2
    for viaje in listado["items"]:
        assert set(viaje) == CAMPOS_LISTADO | extra_viaje
    for detalle in detalles:
        assert set(detalle) == CAMPOS_VIAJE | {"paradas"} | extra_viaje
        for parada in detalle["paradas"]:
            assert set(parada) == CAMPOS_PARADA | extra_parada
    texto = serializar([listado, detalles])
    for marcador in RESERVADOS:
        assert marcador not in texto, marcador
    for marcador in ("Chofer Propio", "Receptor Propio"):
        assert (marcador in texto) is nombres, marcador


def test_viajes_por_fecha_y_horarios_no_suman_datos_reservados(mcp, datos, sesiones):
    _revisar_campos(mcp, datos, sesiones, nombres=False)


def test_viajes_por_fecha_y_horarios_con_nombres(con_nombres, mcp_api, datos, sesiones):
    _revisar_campos(Mcp(mcp_api, "jefa"), datos, sesiones, nombres=True)


def test_viajes_por_fecha_no_muestran_los_de_otra_empresa(con_nombres, mcp_api, datos):
    """Las dos empresas tienen un viaje que sale en el mismo instante."""
    mismo_dia = {"desde": "2026-12-20", "hasta": "2026-12-20"}
    propios = salida(Mcp(mcp_api, "lector"), "listar_viajes", mismo_dia)
    ajenos = salida(Mcp(mcp_api, "lector2"), "listar_viajes", mismo_dia)

    assert [v["viaje_id"] for v in propios["items"]] == [datos["viaje"]]
    assert [v["viaje_id"] for v in ajenos["items"]] == [datos["viaje_ajeno"]]
    assert "periodo" in propios
    for marcador in AJENOS:
        assert marcador not in serializar(propios), marcador


def test_la_descripcion_de_las_fechas_de_viajes(mcp):
    """Lo que el modelo tiene que saber, sin atarse a una redacción exacta."""
    herramientas = {h["name"]: h for h in rpc(mcp.http, mcp.token, "tools/list")["tools"]}
    esquema = herramientas["listar_viajes"]["inputSchema"]
    assert list(esquema["properties"]) == ["desde", "hasta", "estado", "patente", "limite"]
    assert not esquema.get("required")

    de_reportes = herramientas["recorridos"]["inputSchema"]["properties"]
    textos = {}
    for lado in ("desde", "hasta"):
        descripcion = esquema["properties"][lado]["description"]
        assert descripcion != de_reportes[lado]["description"], lado
        textos[lado] = " ".join(descripcion.lower().split())
        # El valor por defecto de los reportes acá no corre.
        assert not re.search(r"por defecto,? (son |es )?(las )?(24|ahora)", textos[lado]), lado
        assert re.search(r"abiert|sin (límite|tope|fecha)|todos|vac[ií]|omit|no se", textos[lado])
    juntos = " ".join(textos.values())
    assert "yyyy-mm-dd" in juntos and "córdoba" in juntos
    assert re.search(r"\bsalidas?\b|\bsalen?\b", juntos)
    assert re.search(r"complet|enter[oa]|23:59|fin(al)? del día", textos["hasta"])


def test_la_descripcion_del_detalle_aclara_de_donde_salen_las_horas(mcp):
    herramientas = {h["name"]: h for h in rpc(mcp.http, mcp.token, "tools/list")["tools"]}
    texto = " ".join(herramientas["detalle_viaje"]["description"].lower().split())

    assert "gps" in texto
    assert re.search(r"\b120 ?m(etros)?\b", texto)
    assert re.search(r"\b(no|ni|tampoco)\b[^.]*(comprobante|constancia|prueba)", texto)
    assert "entrega" in texto


# --- en curso ----------------------------------------------------------------


def agregar_camion(sesiones, base_id, patente):
    """Un camión nuevo en la organización de `base_id`."""
    with sesiones() as db:
        camion = Truck(plate=patente, organization_id=db.get(Truck, base_id).organization_id)
        db.add(camion)
        db.commit()
        return camion.id


def reportar_hace(sesiones, camion_id, speed, *segundos):
    """Un punto por cada antigüedad, contada desde ahora."""
    ahora = datetime.now(UTC)
    with sesiones() as db:
        for s in segundos:
            db.add(
                TrackingPoint(
                    truck_id=camion_id, lat=-31.6, long=-64.3, speed=speed, heading=90,
                    recorded_at=ahora - timedelta(seconds=s),
                )
            )
        db.commit()
    return ahora - timedelta(seconds=min(segundos))


def descripciones(mcp):
    return {
        h["name"]: " ".join(h["description"].lower().split())
        for h in rpc(mcp.http, mcp.token, "tools/list")["tools"]
    }


def test_detenciones_en_curso(mcp, datos, sesiones):
    """Umbral de 10 min y último reporte hace 2: sobra margen para un equipo lento."""
    camion = agregar_camion(sesiones, datos["camion"], "QUIETO1")
    ultimo = reportar_hace(sesiones, camion, 0, 420, 300, 120)

    items = {i["patente"]: i for i in salida(mcp, "detenciones")["items"]}
    parado = items["QUIETO1"]
    assert set(parado) == {
        "patente", "inicio", "fin", "duracion_min", "latitud", "longitud", "en_curso",
    }  # fmt: skip
    assert parado["en_curso"] is True
    # El fin y la duración llegan hasta el último reporte, no hasta ahora.
    assert datetime.fromisoformat(parado["fin"]) == ultimo.replace(microsecond=0)
    assert parado["duracion_min"] == 5.0
    assert items["AB 123 CD"]["en_curso"] is False  # después siguió andando


def test_detenciones_en_curso_sigue_al_periodo(mcp, datos, sesiones):
    camion = agregar_camion(sesiones, datos["camion"], "QUIETO1")
    reportar_hace(sesiones, camion, 0, *range(60, 1200, 60))

    ahora = datetime.now(UTC)
    for hasta, esperado in (
        (ahora - timedelta(minutes=5), False),
        (ahora + timedelta(minutes=5), True),
    ):
        args = {
            "patente": "QUIETO1",
            "desde": (ahora - timedelta(hours=2)).isoformat(),
            "hasta": hasta.isoformat(),
        }
        (parado,) = salida(mcp, "detenciones", args)["items"]
        assert parado["en_curso"] is esperado


def test_excesos_en_curso(mcp, datos, sesiones):
    """El último punto es de hace 5 s y el tope son 60: quedan 55 de margen."""
    for patente, atras in (("RAPIDO1", 5), ("RAPIDO2", 600)):
        camion = agregar_camion(sesiones, datos["camion"], patente)
        reportar_hace(sesiones, camion, 110, atras + 30, atras + 15, atras)

    items = {i["patente"]: i for i in salida(mcp, "excesos_velocidad")["items"]}
    assert items["RAPIDO1"]["en_curso"] is True
    assert items["RAPIDO1"]["duracion_s"] == 30
    assert items["RAPIDO2"]["en_curso"] is False


def test_las_descripciones_explican_en_curso(mcp):
    """Lo que el modelo tiene que saber, sin atarse a una redacción exacta."""
    textos = descripciones(mcp)
    for nombre in ("detenciones", "excesos_velocidad"):
        texto = textos[nombre]
        assert "en_curso" in texto, nombre
        assert re.search(r"\bfin\b", texto) and "duraci" in texto, nombre
        assert re.search(r"últim\w+ (report|dato|punto)", texto), nombre

    detenciones = textos["detenciones"]
    assert "inicio" in detenciones and "recort" in detenciones
    assert re.search(r"\bantes\b|\banterior", detenciones) and "período" in detenciones
    assert "minutos_sin_datos" in detenciones and "resumen_flota" in detenciones
    assert re.search(r"\bno\b[^.]*\bsab", detenciones)


# --- totales de la flota -----------------------------------------------------

CAMPOS_TOTALES = {
    "camiones", "camiones_sin_datos", "distancia_km", "minutos_en_movimiento",
    "minutos_detenido", "minutos_sin_datos", "excesos", "recorridos", "detenciones",
}  # fmt: skip
SUMABLES = CAMPOS_TOTALES - {"camiones", "camiones_sin_datos"}
PERIODO_FLOTA = {"desde": "2026-03-05T12:00:00Z", "hasta": "2026-03-05T12:23:36Z"}


@pytest.fixture()
def flota(datos, sesiones):
    """Tres camiones iguales y dos sin datos, en un período pasado de 1416 s.

    Cada uno anda 62 s y 104 m, queda detenido 122 s y no reporta en los últimos
    1202 s: ninguna de esas cifras es redonda en las unidades del MCP. Dos de los
    tres van en exceso. `AJENO` de otra empresa hace lo mismo y no se cuenta.
    """
    with sesiones() as db:
        ajena = db.query(Truck).filter_by(plate="ZZZ999").one().id
    ids = [
        datos["camion"],
        agregar_camion(sesiones, datos["camion"], "FLOTA2"),
        agregar_camion(sesiones, datos["camion"], "FLOTA3"),
        ajena,
    ]
    metros = 1 / 111_194.93  # un metro en grados de latitud
    with sesiones() as db:
        for camion_id, speed in zip(ids, (40, 100, 100, 100), strict=True):
            for segundo, velocidad, avance in (
                (0, speed, 0), (30, speed, 52), (62, speed, 104),
                (92, 0, 104), (150, 0, 104), (214, 0, 104),
            ):  # fmt: skip
                db.add(
                    TrackingPoint(
                        truck_id=camion_id, lat=-31.5 + avance * metros, long=-64.2,
                        speed=velocidad, heading=90,
                        recorded_at=INICIO + timedelta(seconds=segundo),
                    )
                )
        # Reportó, pero fuera del período: en la consulta es un camión sin datos.
        sin_datos = db.query(Truck).filter_by(plate="SIN000").one()
        db.add(
            TrackingPoint(
                truck_id=sin_datos.id, lat=-31.5, long=-64.2, speed=0, heading=90,
                recorded_at=INICIO - timedelta(hours=1),
            )
        )
        db.commit()
    agregar_camion(sesiones, datos["camion"], "NUNCA0")


TOTALES_FLOTA = {
    "camiones": 5,
    "camiones_sin_datos": 2,
    "distancia_km": 0.31,  # 312 m; sumar los items daría 0,30
    "minutos_en_movimiento": 3.1,  # 186 s; los items, 3,0
    "minutos_detenido": 6.1,  # 366 s; los items, 6,0
    "minutos_sin_datos": 107.3,  # 3 x 1202 + 2 x 1416 s; los items, 107,2
    "excesos": 2,
    "recorridos": 3,
    "detenciones": 3,
}


def test_totales_de_la_flota_sobre_los_valores_crudos(mcp, flota):
    resumen = salida(mcp, "resumen_flota", PERIODO_FLOTA)

    totales = resumen["totales"]
    assert totales == TOTALES_FLOTA
    enteros = CAMPOS_TOTALES - {
        "distancia_km", "minutos_en_movimiento", "minutos_detenido", "minutos_sin_datos",
    }  # fmt: skip
    assert all(type(totales[campo]) is int for campo in enteros)
    # Control: con estos datos, sumar lo ya redondeado daría otra cosa.
    for campo in ("distancia_km", "minutos_en_movimiento", "minutos_detenido", "minutos_sin_datos"):
        redondeados = round(sum(i[campo] for i in resumen["items"]), 2)
        assert redondeados != totales[campo], campo


@pytest.mark.parametrize("limite", [1, 3])
def test_el_limite_no_recorta_los_totales(mcp, flota, limite):
    resumen = salida(mcp, "resumen_flota", {**PERIODO_FLOTA, "limite": limite})
    assert (resumen["total"], resumen["mostrados"], resumen["recortado"]) == (5, limite, True)
    assert len(resumen["items"]) == limite
    assert resumen["totales"] == TOTALES_FLOTA


def test_el_limite_por_defecto_tampoco(mcp, datos, flota, sesiones):
    for i in range(50):
        agregar_camion(sesiones, datos["camion"], f"AAA{i:03}")
    resumen = salida(mcp, "resumen_flota", PERIODO_FLOTA)
    assert (resumen["total"], resumen["mostrados"]) == (55, 50)
    totales = resumen["totales"]
    assert (totales["camiones"], totales["camiones_sin_datos"]) == (55, 52)
    assert (totales["recorridos"], totales["distancia_km"]) == (3, 0.31)


def test_totales_de_una_sola_patente(mcp, flota):
    resumen = salida(mcp, "resumen_flota", {**PERIODO_FLOTA, "patente": "flota-2"})
    (fila,) = resumen["items"]
    totales = resumen["totales"]
    assert set(totales) == CAMPOS_TOTALES
    assert (totales["camiones"], totales["camiones_sin_datos"]) == (1, 0)
    assert {c: totales[c] for c in SUMABLES} == {c: fila[c] for c in SUMABLES}
    assert (totales["excesos"], totales["distancia_km"]) == (1, 0.1)


def test_totales_de_una_patente_sin_datos(mcp, flota):
    totales = salida(mcp, "resumen_flota", {**PERIODO_FLOTA, "patente": "SIN000"})["totales"]
    assert totales == {
        **dict.fromkeys(CAMPOS_TOTALES, 0),
        "camiones": 1,
        "camiones_sin_datos": 1,
        "minutos_sin_datos": 23.6,
    }


def test_totales_sin_camiones(mcp_api, sesiones):
    with sesiones() as db:
        vacia = Organization(name="Vacía", invitation_code="CODIGO-3")
        db.add(vacia)
        db.commit()
        crear_usuario(db, vacia, "nueva")
    resumen = salida(Mcp(mcp_api, "nueva"), "resumen_flota")
    assert resumen["totales"] == dict.fromkeys(CAMPOS_TOTALES, 0)


def test_la_descripcion_del_resumen_menciona_los_totales(mcp):
    texto = descripciones(mcp)["resumen_flota"]
    assert re.search(r"\btotales\b", texto)
    assert re.search(r"limite|límite|recort|tod[ao]s?\b", texto)


# --- patente en las alertas ---------------------------------------------------


def instalar(sesiones, equipo, patente, *, cerrada=False):
    """El equipo queda (o estuvo, si `cerrada`) en el camión de esa patente."""
    ahora = datetime.now(UTC)
    with sesiones() as db:
        db.add(
            DeviceAssignment(
                device_id=db.query(Device).filter_by(identifier=equipo).one().id,
                truck_id=db.query(Truck).filter_by(plate=patente).one().id,
                valid_from=ahora - timedelta(days=2),
                valid_to=ahora - timedelta(days=1) if cerrada else None,
            )
        )
        db.commit()


def test_alertas_con_la_patente_del_camion(mcp, datos, sesiones):
    instalar(sesiones, "EQUIPO-1", "SIN000", cerrada=True)
    instalar(sesiones, "EQUIPO-1", "AB 123 CD")

    (alerta,) = salida(mcp, "alertas_equipos")["items"]
    assert alerta["patente"] == "AB 123 CD"
    assert set(alerta) == {
        "alerta_id", "equipo", "patente", "problema", "primera_vez", "ultima_vez",
        "datos_rechazados",
    }  # fmt: skip


@pytest.mark.parametrize("cerrada", [False, True])
def test_alertas_sin_camion_traen_la_patente_vacia(mcp, datos, sesiones, cerrada):
    if cerrada:
        instalar(sesiones, "EQUIPO-1", "AB 123 CD", cerrada=True)
    (alerta,) = salida(mcp, "alertas_equipos")["items"]
    assert alerta["patente"] is None


def test_la_patente_de_la_alerta_sale_limpia(mcp, datos, sesiones):
    sucia = "AB\u202e  9\u200b9"
    agregar_camion(sesiones, datos["camion"], sucia)
    instalar(sesiones, "EQUIPO-1", sucia)
    (alerta,) = salida(mcp, "alertas_equipos")["items"]
    assert alerta["patente"] == "AB 99"


def test_la_alerta_no_muestra_la_patente_de_otra_empresa(mcp, datos, sesiones):
    instalar(sesiones, "EQUIPO-1", "ZZZ999")
    alertas = salida(mcp, "alertas_equipos")
    assert [a["patente"] for a in alertas["items"]] == [None]
    assert "ZZZ999" not in serializar(alertas)


def test_la_descripcion_de_las_alertas_explica_la_patente(mcp):
    texto = descripciones(mcp)["alertas_equipos"]
    assert "patente" in texto
    assert re.search(r"\b(ahora|hoy|actual\w*)\b", texto)
    # Un camión que dejó de reportar se busca en otra herramienta.
    assert re.search(r"\breport", texto) and "sin señal" in texto
    assert "flota_en_vivo" in texto


# --- recorridos que terminan por falta de datos ------------------------------


def test_recorridos_que_terminan_por_falta_de_datos(mcp, datos, sesiones):
    """Umbral por defecto, 10 minutos: un corte justo no cuenta y uno de un segundo más, sí."""
    # Se calla 600 s y vuelve detenido; anda y se calla 601 s; anda hasta el final.
    primero = [(s, 40) for s in range(0, 121, 30)] + [(s, 0) for s in range(720, 871, 30)]
    segundo = [(s, 40) for s in range(900, 1021, 30)]
    tercero = [(s, 40) for s in range(1621, 3600, 60)]
    sembrar(sesiones, datos["camion"], [*primero, *segundo, *tercero])

    recorridos = salida(mcp, "recorridos", PERIODO)["items"]
    assert [(r["inicio"][11:19], r["fin_por_falta_de_datos"]) for r in recorridos] == [
        ("09:27:01", False),
        ("09:15:00", True),
        ("09:00:00", False),
    ]
    assert all(type(r["fin_por_falta_de_datos"]) is bool for r in recorridos)
    assert set(recorridos[0]) == {
        "patente", "inicio", "fin", "duracion_min", "distancia_km", "velocidad_media_kmh",
        "velocidad_maxima_kmh", "desde_latitud", "desde_longitud", "hasta_latitud",
        "hasta_longitud", "fin_por_falta_de_datos",
    }  # fmt: skip


def test_solo_los_recorridos_informan_el_fin_por_falta_de_datos(mcp, datos):
    for nombre, resultado in todas(mcp, datos["viaje"]).items():
        assert ("fin_por_falta_de_datos" in serializar(resultado)) is (nombre == "recorridos")


def test_la_descripcion_de_recorridos_aclara_la_falta_de_datos(mcp):
    """Lo que el modelo tiene que saber, sin atarse a una redacción exacta."""
    texto = descripciones(mcp)["recorridos"]
    assert "fin_por_falta_de_datos" in texto
    assert "listar_viajes" in texto  # lo que ya aclaraba
    assert re.search(r"\b(dej\w+ de|sin|no) report", texto)
    assert re.search(r"\bno\b[^.]*\bsab", texto)
    assert re.search(r"\b(par[óo]|detuvo|fren[óo])\b", texto)
    assert re.search(r"\b(sigui|continu)", texto)
