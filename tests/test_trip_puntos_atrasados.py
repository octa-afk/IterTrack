"""El viaje avanza por la hora en que se midió cada punto, no por el orden en que llega.

Un equipo que recupera la señal puede mandar lo viejo después de lo nuevo. Todo entra
por la ingesta real y con horas fijas de un día pasado: nada depende del reloj. Cada
aserción compara el viaje entero, así un cambio de estado de más también falla.
"""

import asyncio
from datetime import UTC, datetime, timedelta, timezone
from itertools import count, permutations
from typing import NamedTuple
from uuid import uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker

from source.gateway.codec import IMEI_ACCEPT, encode_avl_packet
from source.gateway.server import GatewayLimits
from source.models.destination import Trip, TripStop
from source.models.device import Device, DeviceAssignment
from source.models.geofence import Geofence, GeofenceEvent, GeofenceState
from source.models.ingestion import IngestedPoint, RejectedIngestPoint
from source.models.truck import TrackingPoint, Truck
from source.services import devices
from source.services.devices import ingest_points, provision_device
from tests.test_gateway_server import IMEI, _greeting, _record, _run
from tests.test_trip_progress import _depot, _trip

M_POR_GRADO = 111_194.93
PARADA_1 = (-31.4200, -64.1800)
PARADA_2 = (-31.4000, -64.1800)
DEPOSITO = (-31.4600, -64.1800)
# En camino: a más de 1 km de las dos paradas y del depósito.
CAMINO = (-31.4100, -64.2000)
LEJOS = (-31.5000, -64.2500)
MICRO = timedelta(microseconds=1)


def hora(texto: str) -> datetime:
    return datetime.fromisoformat(f"2026-03-05T{texto}").replace(tzinfo=UTC)


CREADO = hora("08:00")


def a_metros(metros: float, centro=PARADA_1) -> tuple[float, float]:
    return centro[0] + metros / M_POR_GRADO, centro[1]


class Parada(NamedTuple):
    estado: str = "pending"
    llegada: datetime | None = None
    salida: datetime | None = None


PENDIENTE = Parada()


def alcanzada(llegada: str) -> Parada:
    return Parada("arrived", hora(llegada))


def entregada(llegada: str, salida: str) -> Parada:
    return Parada("delivered", hora(llegada), hora(salida))


def _utc(momento: datetime | None) -> datetime | None:
    return momento.replace(tzinfo=UTC) if momento and momento.tzinfo is None else momento


@pytest.fixture()
def foto(db_session):
    """El viaje tal como quedó en la base: su estado y todas las paradas, con sus horas."""

    def _foto(trip_id: int) -> tuple[str, list[Parada]]:
        db_session.expire_all()
        paradas = db_session.query(TripStop).filter_by(trip_id=trip_id).order_by(TripStop.seq)
        return db_session.get(Trip, trip_id).status, [
            Parada(p.status, _utc(p.arrived_at), _utc(p.departed_at)) for p in paradas
        ]

    return _foto


@pytest.fixture()
def nuevo_viaje(db_session, test_org, test_truck):
    def _nuevo(*lugares, camion=test_truck, paradas=(), creado=CREADO, **datos) -> int:
        """`paradas` fija el estado inicial de cada una; el resto queda pendiente."""
        trip = _trip(db_session, test_org, camion, stops=lugares or (PARADA_1,), **datos)
        trip.created_at = creado
        for parada, inicial in zip(trip.stops, paradas, strict=False):
            parada.status, parada.arrived_at, parada.departed_at = inicial
        db_session.commit()
        return trip.id

    return _nuevo


def punto(cuando, lugar, secuencia: int, **cambios) -> dict:
    momento = hora(cuando) if isinstance(cuando, str) else cuando
    return {
        "sequence": secuencia,
        "lat": lugar[0],
        "long": lugar[1],
        "speed": 20,
        "heading": 90,
        "recorded_at": momento.isoformat(),
        **cambios,
    }


def _instalar(db_session, identificador, camion_id, protocolo="http") -> str:
    """Un equipo que ya estaba en el camión desde el día anterior al viaje."""
    token = provision_device(db_session, identificador, camion_id, protocolo)
    asignacion = db_session.query(DeviceAssignment).filter_by(truck_id=camion_id).one()
    asignacion.valid_from = CREADO - timedelta(days=1)
    db_session.commit()
    return token


@pytest.fixture()
def publicar(client, db_session, test_truck):
    """`POST /devices/ingest` con los puntos ya armados; devuelve los resultados."""
    token = _instalar(db_session, "ATRASADOS-01", test_truck.id)

    def _publicar(puntos: list, lote=None) -> list[dict]:
        respuesta = client.post(
            "/devices/ingest",
            json={"batch_id": str(lote or uuid4()), "points": puntos},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert respuesta.status_code == 200, respuesta.text
        return respuesta.json()["results"]

    return _publicar


@pytest.fixture()
def enviar(publicar):
    """Un envío HTTP de puntos `(hora, lugar)`, todos aceptados."""
    secuencias = count(1)

    def _enviar(*puntos) -> None:
        armados = [punto(cuando, lugar, next(secuencias)) for cuando, lugar in puntos]
        assert publicar(armados) == [
            {"sequence": p["sequence"], "status": "accepted", "replayed": False} for p in armados
        ]

    return _enviar


def _registro(cuando, lugar, **cambios):
    momento = hora(cuando) if isinstance(cuando, str) else cuando
    return _record(
        timestamp_ms=round(momento.timestamp() * 1000),
        latitude=lugar[0],
        longitude=lugar[1],
        **cambios,
    )


@pytest.fixture()
def paquete(db_session, test_truck):
    """Un paquete Teltonika por un socket real contra el gateway."""
    _instalar(db_session, IMEI, test_truck.id, "teltonika")
    sesiones = sessionmaker(bind=db_session.get_bind())

    def _paquete(*registros) -> None:
        async def escenario(puerto):
            lector, escritor = await asyncio.open_connection("127.0.0.1", puerto)
            escritor.write(_greeting())
            assert await lector.readexactly(1) == IMEI_ACCEPT
            escritor.write(encode_avl_packet(list(registros)))
            ack = await asyncio.wait_for(lector.readexactly(4), 10)
            escritor.close()
            return int.from_bytes(ack, "big")

        db_session.commit()
        assert asyncio.run(_run(GatewayLimits(), escenario, sesiones)) == len(registros)

    return _paquete


@pytest.fixture(params=["http", "teltonika"])
def reportar(request):
    """El mismo envío por los dos caminos."""
    if request.param == "http":
        return request.getfixturevalue("enviar")
    paquete = request.getfixturevalue("paquete")
    return lambda *puntos: paquete(*(_registro(*p) for p in puntos))


# --- los resultados de ejemplo, por HTTP y por el gateway ---------------------

# Llegada real 10:20 y salida real 10:35; la señal vuelve a las 11:00, lejos.
VIEJOS = [
    ("10:10", CAMINO),
    ("10:20", PARADA_1),
    ("10:28", a_metros(40)),
    ("10:35", CAMINO),
    ("10:45", LEJOS),
]
ACTUAL = ("11:00", LEJOS)
VISITADA = ("done", [entregada("10:20", "10:35")])


def test_del_mas_viejo_al_mas_nuevo(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje()
    pasos = [
        ("planned", [PENDIENTE]),
        ("in_progress", [alcanzada("10:20")]),
        ("in_progress", [alcanzada("10:20")]),
        VISITADA,
        VISITADA,
        VISITADA,
    ]
    for enviado, esperado in zip([*VIEJOS, ACTUAL], pasos, strict=True):
        reportar(enviado)
        assert foto(viaje) == esperado, enviado


def test_primero_el_actual_y_despues_los_viejos_en_orden(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje()
    pasos = [
        ("planned", [PENDIENTE]),
        ("planned", [PENDIENTE]),
        ("in_progress", [alcanzada("10:20")]),
        ("in_progress", [alcanzada("10:20")]),
        VISITADA,
        VISITADA,
    ]
    for enviado, esperado in zip([ACTUAL, *VIEJOS], pasos, strict=True):
        reportar(enviado)
        assert foto(viaje) == esperado, enviado


@pytest.mark.parametrize(
    "orden",
    [
        pytest.param([0, 1, 2, 3, 4, 5], id="del-mas-viejo"),
        pytest.param([5, 4, 3, 2, 1, 0], id="del-mas-nuevo"),
        pytest.param([5, 0, 1, 2, 3, 4], id="primero-el-actual"),
        pytest.param([3, 5, 1, 0, 4, 2], id="mezclados"),
        pytest.param([2, 3, 1, 5, 4, 0], id="la-llegada-despues-de-la-salida"),
    ],
)
def test_todos_en_un_envio(reportar, nuevo_viaje, foto, orden):
    viaje = nuevo_viaje()
    puntos = [*VIEJOS, ACTUAL]
    reportar(*(puntos[i] for i in orden))
    assert foto(viaje) == VISITADA


def test_un_punto_viejo_en_camino_no_entrega_la_parada_ya_alcanzada(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje()
    reportar(("11:00", PARADA_1))
    reportar(("10:30", CAMINO))
    assert foto(viaje) == ("in_progress", [alcanzada("11:00")])
    # Y no la dejó trabada: la salida verdadera la entrega.
    reportar(("11:10", CAMINO))
    assert foto(viaje) == ("done", [entregada("11:00", "11:10")])


CORTE = [
    ("10:10", CAMINO),
    ("10:20", PARADA_1),
    ("10:35", CAMINO),
    ("10:45", PARADA_2),
    ("10:55", CAMINO),
]
DOS_VISITADAS = ("done", [entregada("10:20", "10:35"), entregada("10:45", "10:55")])


def test_dos_paradas_en_un_corte_en_envios_separados(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    pasos = [
        ("planned", [PENDIENTE, PENDIENTE]),
        ("planned", [PENDIENTE, PENDIENTE]),
        ("in_progress", [alcanzada("10:20"), PENDIENTE]),
        ("in_progress", [entregada("10:20", "10:35"), PENDIENTE]),
        ("in_progress", [entregada("10:20", "10:35"), alcanzada("10:45")]),
        DOS_VISITADAS,
    ]
    for enviado, esperado in zip([ACTUAL, *CORTE], pasos, strict=True):
        reportar(enviado)
        assert foto(viaje) == esperado, enviado


def test_dos_paradas_en_un_corte_en_un_solo_envio(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    reportar(ACTUAL, *reversed(CORTE))
    assert foto(viaje) == DOS_VISITADAS


def test_dos_envios_atrasados_uno_por_parada(reportar, nuevo_viaje, foto):
    """Cada envío viene desordenado, pero los envíos van del más viejo al más nuevo."""
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    reportar(ACTUAL)
    reportar(*reversed(CORTE[:3]))
    assert foto(viaje) == ("in_progress", [entregada("10:20", "10:35"), PENDIENTE])
    reportar(*reversed(CORTE[3:]))
    assert foto(viaje) == DOS_VISITADAS


def test_limite_aceptado_envios_separados_del_mas_nuevo_al_mas_viejo(enviar, nuevo_viaje, foto):
    """La llegada se corrige; la salida queda en el primer punto posterior que entre."""
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    for enviado in (ACTUAL, *reversed(CORTE)):
        enviar(enviado)
    assert foto(viaje) == ("in_progress", [alcanzada("10:20"), PENDIENTE])
    enviar(("11:05", LEJOS))
    assert foto(viaje) == ("in_progress", [entregada("10:20", "11:05"), PENDIENTE])
    enviar(("10:35", CAMINO))  # ya entregada: una salida más vieja no la corrige
    assert foto(viaje) == ("in_progress", [entregada("10:20", "11:05"), PENDIENTE])


# --- a: nada anterior a la creación del viaje --------------------------------

BORDE_DE_CREACION = pytest.mark.parametrize(
    ("diferencia", "cuenta"),
    [
        pytest.param(-timedelta(hours=1), False, id="una-hora-antes"),
        pytest.param(-MICRO, False, id="un-microsegundo-antes"),
        pytest.param(timedelta(), True, id="justo-al-crearlo"),
        pytest.param(MICRO, True, id="un-microsegundo-despues"),
    ],
)


@BORDE_DE_CREACION
def test_creacion_y_deposito(enviar, nuevo_viaje, foto, db_session, test_org, diferencia, cuenta):
    viaje = nuevo_viaje(depot=_depot(db_session, test_org, *DEPOSITO))
    enviar((CREADO + diferencia, DEPOSITO))
    assert foto(viaje) == ("in_progress" if cuenta else "planned", [PENDIENTE])


@BORDE_DE_CREACION
def test_creacion_y_llegada(enviar, nuevo_viaje, foto, diferencia, cuenta):
    viaje = nuevo_viaje()
    enviar((CREADO + diferencia, PARADA_1))
    esperado = ("in_progress", [Parada("arrived", CREADO + diferencia)])
    assert foto(viaje) == (esperado if cuenta else ("planned", [PENDIENTE]))


@BORDE_DE_CREACION
def test_creacion_y_adelanto_de_la_llegada(enviar, nuevo_viaje, foto, diferencia, cuenta):
    viaje = nuevo_viaje(status="in_progress", paradas=[alcanzada("10:20")])
    enviar((CREADO + diferencia, PARADA_1))
    llegada = CREADO + diferencia if cuenta else hora("10:20")
    assert foto(viaje) == ("in_progress", [Parada("arrived", llegada)])


@BORDE_DE_CREACION
def test_creacion_y_entrega(enviar, nuevo_viaje, foto, diferencia, cuenta):
    """Sin `arrived_at` nada más frena la entrega: sólo la hora de creación."""
    viaje = nuevo_viaje(status="in_progress", paradas=[Parada("arrived")])
    enviar((CREADO + diferencia, CAMINO))
    if cuenta:
        assert foto(viaje) == ("done", [Parada("delivered", None, CREADO + diferencia)])
    else:
        assert foto(viaje) == ("in_progress", [Parada("arrived")])


def test_un_envio_que_cruza_la_creacion(reportar, nuevo_viaje, foto):
    """La visita de antes no es de este viaje aunque venga en el mismo envío."""
    viaje = nuevo_viaje()
    reportar(("08:30", CAMINO), ("07:30", CAMINO), ("07:00", PARADA_1))
    assert foto(viaje) == ("planned", [PENDIENTE])
    reportar(("09:00", PARADA_1), ("07:40", PARADA_1))
    assert foto(viaje) == ("in_progress", [alcanzada("09:00")])


# --- b: la llegada, desde la última salida ------------------------------------

BORDE_DE_SALIDA = pytest.mark.parametrize(
    ("diferencia", "cuenta"),
    [
        pytest.param(-timedelta(minutes=5), False, id="cinco-minutos-antes"),
        pytest.param(-MICRO, False, id="un-microsegundo-antes"),
        pytest.param(timedelta(), True, id="justo-al-salir"),
        pytest.param(MICRO, True, id="un-microsegundo-despues"),
    ],
)


@BORDE_DE_SALIDA
def test_la_segunda_llegada_no_es_anterior_a_la_salida(
    enviar, nuevo_viaje, foto, diferencia, cuenta
):
    primera = entregada("10:20", "10:35")
    viaje = nuevo_viaje(PARADA_1, PARADA_2, status="in_progress", paradas=[primera])
    momento = hora("10:35") + diferencia
    enviar((momento, PARADA_2))
    segunda = Parada("arrived", momento) if cuenta else PENDIENTE
    assert foto(viaje) == ("in_progress", [primera, segunda])


@pytest.mark.parametrize(
    "salidas", [("10:35", "10:50"), ("10:50", "10:35")], ids=["en-orden", "reordenadas"]
)
def test_manda_la_salida_mas_reciente_y_no_la_de_la_ultima_parada(
    enviar, nuevo_viaje, foto, salidas
):
    previas = [entregada("09:00", salida) for salida in salidas]
    viaje = nuevo_viaje(CAMINO, LEJOS, PARADA_1, status="in_progress", paradas=previas)
    enviar(("10:40", PARADA_1))
    assert foto(viaje) == ("in_progress", [*previas, PENDIENTE])
    enviar(("10:50", PARADA_1))
    assert foto(viaje) == ("in_progress", [*previas, alcanzada("10:50")])


def test_cuenta_tambien_una_entregada_que_quedo_despues_en_el_orden(enviar, nuevo_viaje, foto):
    hecha = entregada("10:20", "10:35")
    viaje = nuevo_viaje(PARADA_1, PARADA_2, status="in_progress", paradas=[PENDIENTE, hecha])
    enviar(("10:30", PARADA_1))
    assert foto(viaje) == ("in_progress", [PENDIENTE, hecha])
    enviar(("10:36", PARADA_1))
    assert foto(viaje) == ("in_progress", [alcanzada("10:36"), hecha])


@pytest.mark.parametrize(
    "previa",
    [
        pytest.param(Parada("delivered", hora("10:20"), None), id="entregada-sin-hora"),
        pytest.param(Parada("failed", None, hora("10:35")), id="fallida-con-hora"),
    ],
)
def test_sin_una_entregada_con_hora_no_hay_restriccion(enviar, nuevo_viaje, foto, previa):
    viaje = nuevo_viaje(PARADA_1, PARADA_2, status="in_progress", paradas=[previa])
    enviar(("09:00", PARADA_2))
    assert foto(viaje) == ("in_progress", [previa, alcanzada("09:00")])


def test_una_entregada_sin_hora_no_tapa_a_la_que_la_tiene(enviar, nuevo_viaje, foto):
    previas = [Parada("delivered"), entregada("10:20", "10:35")]
    viaje = nuevo_viaje(CAMINO, LEJOS, PARADA_1, status="in_progress", paradas=previas)
    enviar(("10:30", PARADA_1))
    assert foto(viaje) == ("in_progress", [*previas, PENDIENTE])


@pytest.mark.parametrize(("metros", "adentro"), [(119.5, True), (120.5, False)])
def test_el_radio_no_cambia(enviar, nuevo_viaje, foto, metros, adentro):
    viaje = nuevo_viaje()
    enviar(("10:20", a_metros(metros)))
    llego = ("in_progress", [alcanzada("10:20")])
    assert foto(viaje) == (llego if adentro else ("planned", [PENDIENTE]))

    enviar(("10:21", PARADA_1), ("10:30", a_metros(metros)))
    llegada = "10:20" if adentro else "10:21"
    esperado = (
        ("in_progress", [alcanzada(llegada)])
        if adentro
        else ("done", [entregada(llegada, "10:30")])
    )
    assert foto(viaje) == esperado


# --- c: adelantar la llegada --------------------------------------------------


@pytest.mark.parametrize(
    ("diferencia", "adelanta"),
    [
        pytest.param(-timedelta(minutes=10), True, id="diez-minutos-antes"),
        pytest.param(-MICRO, True, id="un-microsegundo-antes"),
        pytest.param(timedelta(), False, id="misma-hora"),
        pytest.param(MICRO, False, id="un-microsegundo-despues"),
        pytest.param(timedelta(minutes=10), False, id="diez-minutos-despues"),
    ],
)
def test_solo_un_punto_mas_viejo_adelanta_la_llegada(
    enviar, nuevo_viaje, foto, diferencia, adelanta
):
    viaje = nuevo_viaje(status="in_progress", paradas=[alcanzada("10:20")])
    momento = hora("10:20") + diferencia
    enviar((momento, a_metros(100)))
    llegada = momento if adelanta else hora("10:20")
    assert foto(viaje) == ("in_progress", [Parada("arrived", llegada)])


def test_la_llegada_se_adelanta_y_nunca_retrocede(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje()
    pasos = [("10:50", "10:50"), ("10:30", "10:30"), ("10:40", "10:30"), ("10:20", "10:20")]
    for medido, llegada in pasos:
        reportar((medido, PARADA_1))
        assert foto(viaje) == ("in_progress", [alcanzada(llegada)]), medido
    # La entrega se compara con la hora ya adelantada.
    reportar(("10:25", CAMINO))
    assert foto(viaje) == ("done", [entregada("10:20", "10:25")])


@BORDE_DE_SALIDA
def test_la_llegada_no_se_adelanta_antes_de_la_ultima_salida(
    enviar, nuevo_viaje, foto, diferencia, cuenta
):
    primera = entregada("10:20", "10:35")
    viaje = nuevo_viaje(
        PARADA_1, PARADA_2, status="in_progress", paradas=[primera, alcanzada("11:00")]
    )
    momento = hora("10:35") + diferencia
    enviar((momento, PARADA_2))
    segunda = Parada("arrived", momento) if cuenta else alcanzada("11:00")
    assert foto(viaje) == ("in_progress", [primera, segunda])


def test_un_punto_en_el_radio_no_completa_una_llegada_sin_hora(enviar, nuevo_viaje, foto):
    viaje = nuevo_viaje(status="in_progress", paradas=[Parada("arrived")])
    enviar(("10:20", PARADA_1))
    assert foto(viaje) == ("in_progress", [Parada("arrived")])


def test_una_parada_entregada_no_cambia_mas(enviar, nuevo_viaje, foto):
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    enviar(("10:20", PARADA_1), ("10:35", CAMINO))
    enviar(("10:10", PARADA_1), ("10:30", CAMINO), ("10:50", PARADA_1), ("10:55", CAMINO))
    assert foto(viaje) == ("in_progress", [entregada("10:20", "10:35"), PENDIENTE])


# --- d: la entrega ------------------------------------------------------------


@pytest.mark.parametrize(
    ("diferencia", "entrega"),
    [
        pytest.param(-timedelta(minutes=10), False, id="diez-minutos-antes"),
        pytest.param(-MICRO, False, id="un-microsegundo-antes"),
        pytest.param(timedelta(), False, id="misma-hora"),
        pytest.param(MICRO, True, id="un-microsegundo-despues"),
        pytest.param(timedelta(minutes=10), True, id="diez-minutos-despues"),
    ],
)
def test_solo_un_punto_posterior_a_la_llegada_entrega(
    enviar, nuevo_viaje, foto, diferencia, entrega
):
    viaje = nuevo_viaje(status="in_progress", paradas=[alcanzada("10:20")])
    momento = hora("10:20") + diferencia
    enviar((momento, CAMINO))
    if entrega:
        assert foto(viaje) == ("done", [Parada("delivered", hora("10:20"), momento)])
    else:
        assert foto(viaje) == ("in_progress", [alcanzada("10:20")])


def test_una_llegada_sin_hora_se_entrega_como_antes(reportar, nuevo_viaje, foto):
    """Dato viejo: no hay con qué comparar. La última salida no restringe la entrega."""
    primera = entregada("10:20", "10:35")
    viaje = nuevo_viaje(
        PARADA_1, PARADA_2, status="in_progress", paradas=[primera, Parada("arrived")]
    )
    reportar(("10:00", CAMINO))
    assert foto(viaje) == ("done", [primera, Parada("delivered", None, hora("10:00"))])


# --- e: el orden dentro de un envío -------------------------------------------


@pytest.fixture()
def de_cero(db_session):
    """Devuelve el viaje a su estado inicial, para probar muchos órdenes en un test."""

    def _de_cero(trip_id: int) -> None:
        db_session.get(Trip, trip_id).status = "planned"
        db_session.query(TripStop).filter_by(trip_id=trip_id).update(
            {"status": "pending", "arrived_at": None, "departed_at": None}
        )
        db_session.commit()

    return _de_cero


@pytest.mark.parametrize(
    ("lugares", "puntos", "esperado"),
    [
        pytest.param(
            (PARADA_1,),
            [("10:10", CAMINO), ("10:20", PARADA_1), ("10:35", CAMINO), ("11:00", LEJOS)],
            VISITADA,
            id="una-parada",
        ),
        pytest.param((PARADA_1, PARADA_2), CORTE, DOS_VISITADAS, id="dos-paradas"),
        pytest.param(
            (PARADA_1, PARADA_2),
            [("10:05", PARADA_2), ("10:20", PARADA_1), ("10:28", PARADA_1), ("10:35", LEJOS)],
            ("in_progress", [entregada("10:20", "10:35"), PENDIENTE]),
            id="la-segunda-antes-que-la-primera",
        ),
        pytest.param(
            (PARADA_1,),
            [("07:00", PARADA_1), ("07:30", CAMINO), ("09:00", CAMINO), ("10:20", PARADA_1)],
            ("in_progress", [alcanzada("10:20")]),
            id="con-puntos-anteriores-al-viaje",
        ),
    ],
)
def test_todas_las_permutaciones_de_un_envio(
    enviar, nuevo_viaje, foto, de_cero, lugares, puntos, esperado
):
    viaje = nuevo_viaje(*lugares)
    distintos = {}
    for orden in permutations(puntos):
        enviar(*orden)
        if (resultado := foto(viaje)) != esperado:
            distintos[tuple(cuando for cuando, _ in orden)] = resultado
        de_cero(viaje)
    assert distintos == {}


@pytest.mark.parametrize("secuencias", [(1, 2, 3), (3, 2, 1)], ids=["crecientes", "decrecientes"])
@pytest.mark.parametrize(
    ("empatados", "segunda"),
    [
        pytest.param((CAMINO, PARADA_2), alcanzada("10:35"), id="sale-y-llega"),
        pytest.param((PARADA_2, CAMINO), PENDIENTE, id="al-reves"),
    ],
)
def test_a_igual_hora_vale_el_orden_recibido(
    publicar, nuevo_viaje, foto, empatados, segunda, secuencias
):
    """El primero de los empatados entrega la 1; sólo el siguiente puede llegar a la 2."""
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    recibidos = [("10:35", empatados[0]), ("10:35", empatados[1]), ("10:20", PARADA_1)]
    publicar([punto(*p, s) for p, s in zip(recibidos, secuencias, strict=True)])
    assert foto(viaje) == ("in_progress", [entregada("10:20", "10:35"), segunda])


def test_se_ordena_por_instante_y_no_por_el_texto_de_la_hora(publicar, nuevo_viaje, foto):
    """07:20 en Córdoba es después de las 10:10 UTC."""
    viaje = nuevo_viaje()
    cordoba = timezone(timedelta(hours=-3))
    publicar(
        [
            punto("10:35", CAMINO, 1),
            punto(hora("10:20").astimezone(cordoba), PARADA_1, 2),
            punto("10:10", CAMINO, 3),
        ]
    )
    assert foto(viaje) == VISITADA


def test_los_resultados_conservan_el_orden_recibido(publicar, nuevo_viaje, foto, db_session):
    """Aceptados, repetidos y rechazados mezclados: cada uno en su lugar y sin mover de más."""
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    lote = uuid4()
    salida = punto("10:35", CAMINO, 7)
    assert publicar([salida], lote) == [{"sequence": 7, "status": "accepted", "replayed": False}]
    sin_asignar = (CREADO - timedelta(days=2), PARADA_1)

    recibidos = [
        punto("10:50", CAMINO, 9),
        punto("10:15", PARADA_1, 4, speed=-1),
        salida,
        punto("10:40", CAMINO, 2),
        ["roto"],
        punto("10:20", PARADA_1, 5),
        punto("10:12", PARADA_1, 9),  # la secuencia 9 ya vino en este envío
        punto(*sin_asignar, 3),
        punto("10:45", PARADA_2, 1),
    ]
    aceptado = {"status": "accepted", "replayed": False}
    repetido = {"status": "accepted", "replayed": True}
    invalido = {"status": "rejected", "reason": "invalid_point"}
    assert publicar(recibidos, lote) == [
        {"sequence": 9, **aceptado},
        {"sequence": 4, **invalido},
        {"sequence": 7, **repetido},
        {"sequence": 2, **aceptado},
        {"sequence": None, **invalido},
        {"sequence": 5, **aceptado},
        {"sequence": 9, **repetido},
        {"sequence": 3, "status": "rejected", "reason": "no_assignment", "replayed": False},
        {"sequence": 1, **aceptado},
    ]
    # La salida de las 10:35 vino repetida: la primera que cuenta es la de las 10:40.
    assert foto(viaje) == ("done", [entregada("10:20", "10:40"), entregada("10:45", "10:50")])
    # Lo guardado tampoco cambia de orden.
    guardados = db_session.query(IngestedPoint).order_by(IngestedPoint.id)
    assert [p.sequence for p in guardados] == [7, 9, 2, 5, 1]
    assert db_session.query(TrackingPoint).count() == 5
    assert db_session.query(RejectedIngestPoint).count() == 3


@pytest.mark.parametrize(
    "cambios",
    [
        pytest.param({"speed": -1}, id="punto-invalido"),
        pytest.param({"recorded_at": "2026-03-05T10:20:00"}, id="hora-sin-zona"),
        pytest.param({"recorded_at": "2026-03-01T10:20:00+00:00"}, id="sin-asignacion"),
    ],
)
def test_un_rechazado_no_mueve_el_viaje(publicar, nuevo_viaje, foto, cambios):
    viaje = nuevo_viaje(creado=datetime(2026, 2, 1, tzinfo=UTC))
    buenos = [punto("10:35", CAMINO, 1), punto("10:10", CAMINO, 2)]
    (resultado,) = publicar([punto("10:20", PARADA_1, 3, **cambios)])
    assert resultado["status"] == "rejected"
    assert foto(viaje) == ("planned", [PENDIENTE])
    resultados = publicar([buenos[0], punto("10:20", PARADA_1, 3, **cambios), buenos[1]])
    assert [r["status"] for r in resultados] == ["accepted", "rejected", "accepted"]
    assert foto(viaje) == ("planned", [PENDIENTE])


def test_un_camion_inactivo_no_mueve_su_viaje(publicar, nuevo_viaje, foto, db_session, test_truck):
    viaje = nuevo_viaje()
    test_truck.active = False
    db_session.commit()
    resultados = publicar([punto("10:35", CAMINO, 1), punto("10:20", PARADA_1, 2)])
    assert [r["reason"] for r in resultados] == ["inactive_truck"] * 2
    assert foto(viaje) == ("planned", [PENDIENTE])


def test_un_envio_repetido_no_vuelve_a_mover_el_viaje(publicar, nuevo_viaje, foto, de_cero):
    viaje = nuevo_viaje()
    lote = uuid4()
    puntos = [punto("10:35", CAMINO, 1), punto("10:20", PARADA_1, 2)]
    publicar(puntos, lote)
    assert foto(viaje) == VISITADA
    de_cero(viaje)
    assert [r["replayed"] for r in publicar(puntos, lote)] == [True, True]
    assert foto(viaje) == ("planned", [PENDIENTE])


def test_de_dos_con_la_misma_secuencia_vale_el_primero_recibido(publicar, nuevo_viaje, foto):
    viaje = nuevo_viaje()
    resultados = publicar([punto("10:35", CAMINO, 1), punto("10:20", PARADA_1, 1)])
    assert [r["replayed"] for r in resultados] == [False, True]
    assert foto(viaje) == ("planned", [PENDIENTE])


def test_un_envio_de_un_equipo_que_cambio_de_camion(
    publicar, nuevo_viaje, foto, db_session, test_org, test_truck
):
    """Cada punto mueve el viaje del camión donde estaba el equipo cuando se midió."""
    otro = Truck(id=2, plate="OTRO22", organization_id=test_org.id)
    db_session.add(otro)
    db_session.commit()
    viejo, nuevo = nuevo_viaje(), nuevo_viaje(camion=otro)
    asignacion = db_session.query(DeviceAssignment).one()
    asignacion.valid_to = hora("12:00")
    db_session.add(
        DeviceAssignment(
            device_id=asignacion.device_id, truck_id=otro.id, valid_from=hora("12:00")
        )
    )
    db_session.commit()

    publicar(
        [
            punto("12:40", CAMINO, 1),
            punto("10:35", CAMINO, 2),
            punto("12:20", PARADA_1, 3),
            punto("10:20", PARADA_1, 4),
        ]
    )
    assert foto(viejo) == VISITADA
    assert foto(nuevo) == ("done", [entregada("12:20", "12:40")])


def test_gateway_rechazados_y_repetidos_en_un_paquete_desordenado(paquete, nuevo_viaje, foto):
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    paquete(_registro("10:35", CAMINO))
    paquete(
        _registro("10:50", CAMINO),
        _registro("10:12", PARADA_1, satellites=0),  # sin fix: no cuenta como llegada
        _registro("10:35", CAMINO),  # repetido
        _registro("10:45", PARADA_2),
        _registro("10:40", CAMINO),
        _registro("10:20", PARADA_1),
    )
    esperado = ("done", [entregada("10:20", "10:40"), entregada("10:45", "10:50")])
    assert foto(viaje) == esperado


# --- f: lo que no cambia -------------------------------------------------------


def test_sigue_siendo_secuencial_con_puntos_atrasados(reportar, nuevo_viaje, foto):
    viaje = nuevo_viaje(PARADA_1, PARADA_2)
    reportar(ACTUAL)
    reportar(("10:20", PARADA_2))
    reportar(("10:30", CAMINO))
    assert foto(viaje) == ("planned", [PENDIENTE, PENDIENTE])


def test_una_parada_sin_coordenada_se_saltea_y_deja_abierto_el_viaje(
    reportar, nuevo_viaje, foto
):
    viaje = nuevo_viaje(PARADA_1, (None, None), PARADA_2)
    reportar(ACTUAL, *reversed(CORTE))
    primera, segunda = DOS_VISITADAS[1]
    assert foto(viaje) == ("in_progress", [primera, PENDIENTE, segunda])


def test_un_punto_atrasado_en_el_deposito_arranca_el_viaje(
    reportar, nuevo_viaje, foto, db_session, test_org
):
    viaje = nuevo_viaje(depot=_depot(db_session, test_org, *DEPOSITO))
    reportar(ACTUAL)
    assert foto(viaje) == ("planned", [PENDIENTE])
    reportar(("09:00", DEPOSITO))
    assert foto(viaje) == ("in_progress", [PENDIENTE])


def _falla_al_escribir(db_session, condicion):
    """La base rechaza un `flush` que cumpla la condición. Devuelve cuántas veces pasó."""
    fallas = []

    @event.listens_for(db_session, "before_flush")
    def _rechazar(sesion, *_):
        if any(condicion(o) for o in [*sesion.new, *sesion.dirty]):
            fallas.append(1)
            raise IntegrityError("falla a propósito", {}, Exception())

    return fallas


def test_un_punto_que_pierde_la_carrera_queda_repetido_y_no_mueve_nada(
    publicar, nuevo_viaje, foto, db_session
):
    """Otro envío simultáneo guardó la llegada: los demás puntos siguen su curso."""
    viaje = nuevo_viaje()
    fallas = _falla_al_escribir(
        db_session, lambda o: isinstance(o, IngestedPoint) and o.sequence == 3
    )
    resultados = publicar(
        [
            punto("10:35", CAMINO, 1),
            punto("10:25", PARADA_1, 2),
            punto("10:20", PARADA_1, 3),
            punto("10:10", CAMINO, 4),
        ]
    )
    assert fallas == [1]
    assert [(r["status"], r["replayed"]) for r in resultados] == [
        ("accepted", False),
        ("accepted", False),
        ("accepted", True),
        ("accepted", False),
    ]
    assert foto(viaje) == ("done", [entregada("10:25", "10:35")])


def test_un_error_al_mover_el_viaje_no_deshace_los_otros_puntos(
    publicar, nuevo_viaje, foto, db_session
):
    viaje = nuevo_viaje()
    fallas = _falla_al_escribir(
        db_session,
        lambda o: isinstance(o, TripStop) and _utc(o.arrived_at) == hora("10:20"),
    )
    puntos = [("10:20", PARADA_1), ("10:25", PARADA_1), ("10:35", CAMINO)]
    resultados = publicar([punto(*p, s) for s, p in enumerate(puntos)])
    assert fallas == [1]
    assert [r["sequence"] for r in resultados] == [0, 1, 2]
    db_session.expire_all()
    assert {2, 1} <= {p.sequence for p in db_session.query(IngestedPoint)}
    assert foto(viaje) == ("done", [entregada("10:25", "10:35")])


def test_la_transaccion_sigue_siendo_del_llamador(
    publicar, nuevo_viaje, foto, db_session, monkeypatch
):
    viaje = nuevo_viaje()
    equipo = db_session.query(Device).one()
    with monkeypatch.context() as parche:

        def prohibido():
            raise AssertionError("ingest_points no hace commit ni rollback")

        parche.setattr(db_session, "commit", prohibido)
        parche.setattr(db_session, "rollback", prohibido)
        ingest_points(
            db_session, equipo, uuid4(), [punto("10:35", CAMINO, 1), punto("10:20", PARADA_1, 2)]
        )
    db_session.commit()
    assert foto(viaje) == VISITADA


# --- geocercas: sin cambios -----------------------------------------------------


@pytest.mark.parametrize(
    ("recibidos", "adentro", "eventos"),
    [
        # Ordenados darían afuera, afuera, adentro: estado «afuera» y otra última hora.
        pytest.param(
            [("10:35", PARADA_1), ("10:10", CAMINO), ("10:20", CAMINO)],
            True,
            [],
            id="los-viejos-no-mueven-el-estado",
        ),
        # Ordenados confirmarían la salida con los dos puntos de afuera.
        pytest.param(
            [("10:10", PARADA_1), ("10:35", CAMINO), ("10:20", CAMINO)],
            True,
            [],
            id="el-segundo-de-afuera-es-viejo",
        ),
        pytest.param(
            [("10:20", CAMINO), ("10:10", PARADA_1), ("10:30", PARADA_1), ("10:35", PARADA_1)],
            True,
            [("enter", "10:30")],
            id="entra-segun-lo-recibido",
        ),
    ],
)
def test_las_geocercas_siguen_el_orden_recibido(
    enviar, nuevo_viaje, foto, db_session, test_org, recibidos, adentro, eventos
):
    nuevo_viaje()
    db_session.add(
        Geofence(
            organization_id=test_org.id, name="Zona", lat=PARADA_1[0], lng=PARADA_1[1],
            radius_m=200,
        )
    )  # fmt: skip
    db_session.commit()
    enviar(*recibidos)

    db_session.expire_all()
    estado = db_session.query(GeofenceState).one()
    assert (estado.inside, _utc(estado.last_recorded_at)) == (adentro, hora("10:35"))
    vistos = db_session.query(GeofenceEvent).order_by(GeofenceEvent.id)
    assert [(e.kind, _utc(e.occurred_at)) for e in vistos] == [(k, hora(h)) for k, h in eventos]


def test_un_mismo_envio_ordena_el_viaje_y_no_la_geocerca(
    enviar, nuevo_viaje, foto, db_session, test_org
):
    viaje = nuevo_viaje()
    db_session.add(
        Geofence(
            organization_id=test_org.id, name="Zona", lat=PARADA_1[0], lng=PARADA_1[1],
            radius_m=200,
        )
    )  # fmt: skip
    db_session.commit()
    enviar(("10:40", CAMINO), ("10:35", CAMINO), ("10:28", PARADA_1), ("10:20", PARADA_1))
    assert foto(viaje) == VISITADA
    assert db_session.query(GeofenceState).one().inside is False
    assert db_session.query(GeofenceEvent).count() == 0


def test_un_error_de_la_base_rechaza_el_envio_y_el_reintento_no_pierde_la_llegada(
    nuevo_viaje, foto, db_session, test_truck, monkeypatch
):
    """Si se confirmara, el reintento vendría como repetido y no movería el viaje."""
    viaje = nuevo_viaje()
    _instalar(db_session, "equipo-reintento", test_truck.id)
    equipo = db_session.query(Device).filter_by(identifier="equipo-reintento").one()
    db_session.commit()
    envio = [punto("10:20", PARADA_1, 1), punto("10:35", CAMINO, 2)]
    original = devices.advance_trip_progress
    llamadas = []

    def _falla_la_primera(*args, **kwargs):
        llamadas.append(1)
        if len(llamadas) == 1:
            raise OperationalError("falla a propósito", {}, Exception())
        return original(*args, **kwargs)

    monkeypatch.setattr(devices, "advance_trip_progress", _falla_la_primera)
    # El driver de SQLite no abre la transacción antes de un savepoint: sin esto, el
    # primero que se libera se confirma solo. PostgreSQL siempre la abre.
    db_session.execute(text("BEGIN"))
    with pytest.raises(OperationalError):
        ingest_points(db_session, equipo, "envio", envio)
    db_session.rollback()
    assert db_session.query(IngestedPoint).count() == 0

    resultados = ingest_points(db_session, equipo, "envio", envio)
    db_session.commit()
    assert [r["replayed"] for r in resultados] == [False, False]
    assert foto(viaje)[1] == [entregada("10:20", "10:35")]
