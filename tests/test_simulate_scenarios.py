"""Escenarios en vivo del simulador (`--scenario`), sin red ni esperas reales."""

import asyncio
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from itertools import groupby, pairwise
from pathlib import Path
from threading import Event, Timer
from time import monotonic
from urllib.parse import urlsplit

import pytest
from sqlalchemy.orm import sessionmaker

import scripts.simulate_trucks as sim
import scripts.simulation_scenarios as esc
from source.gateway.server import GatewayLimits, serve
from source.main import app
from source.models.alert import Alert
from source.models.destination import Charger, Depot, Trip, TripStop
from source.models.geofence import Geofence, GeofenceEvent
from source.models.ingestion import IngestedPoint, RejectedIngestPoint
from source.models.truck import TrackingPoint
from source.services.devices import provision_device
from source.services.reports import MIN_STOP
from source.services.routing import RouteResult, get_router

ROOT = Path(__file__).resolve().parent.parent
AHORA = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
# Recta de ~11 km al norte con un punto cada ~45 m, como un circuito real.
CIRCUITO = [[-31.50 + 0.0004 * k, -64.20] for k in range(250)]


class Reloj:
    """Reloj y `StopSignal` a la vez: esperar adelanta el tiempo sin dormir."""

    def __init__(self, hasta: float = 10_000.0):
        self.ahora = 0.0
        self.hasta = hasta
        self.parado = False

    def __call__(self) -> float:
        return self.ahora

    def is_set(self) -> bool:
        return self.parado or self.ahora >= self.hasta

    def wait(self, timeout: float | None = None) -> bool:
        self.ahora += timeout or 0.0
        return self.is_set()

    def set(self) -> None:
        self.parado = True


class Anotador:
    """Sender de prueba: anota lo que sale en vivo y los lotes."""

    def __init__(self, reloj: Reloj | None = None, fallas_de_lote: int = 0):
        self.reloj = reloj or Reloj()
        self.vivos: list[tuple] = []
        self.lotes: list[tuple[str, list[esc.Punto]]] = []
        self.fallas_de_lote = fallas_de_lote

    def __call__(self, lat, lon, velocidad, rumbo, medido_en) -> bool:
        self.vivos.append((self.reloj.ahora, lat, lon, velocidad))
        return True

    def enviar_lote(self, puntos, batch_id) -> bool:
        self.lotes.append((batch_id, list(puntos)))
        if self.fallas_de_lote:
            self.fallas_de_lote -= 1
            return False
        return True


def _punto(n: int) -> esc.Punto:
    return (-31.4, -64.2, 40.0, 0.0, AHORA + timedelta(seconds=n))


def _conducir(monkeypatch, sender, reloj, circuito=CIRCUITO):
    """Circuito sin viaje ni credenciales: sólo el ritmo y las pausas."""
    monkeypatch.setattr("scripts.simulate_trucks.cargar_ruta", lambda *_: circuito)
    sim.simular_ruta(1, "ABC123", 2.0, stop_event=reloj, sender=sender)


# ---- reparto y fases ----


def test_mixto_reparte_los_escenarios_sin_dejar_ninguno_afuera():
    assert esc.tipos_por_camion("normal", 0, 3) == ()
    assert esc.tipos_por_camion("exceso", 2, 3) == ("exceso",)
    assert esc.tipos_por_camion("mixto", 0, 1) == esc.ROTACION
    for total in (1, 2, 3, 4, 6):
        repartidos = [t for i in range(total) for t in esc.tipos_por_camion("mixto", i, total)]
        assert set(repartidos) == set(esc.ROTACION)
    assert [esc.tipos_por_camion("mixto", i, 3) for i in range(3)] == [
        ("exceso", "datos-invalidos"),
        ("detencion",),
        ("sin-senal",),
    ]


def test_las_fases_alternan_normal_y_eventos_con_la_escala():
    reloj = Reloj()
    escenario = esc.Escenario(Anotador(), ("exceso", "detencion"), escala=0.5, reloj=reloj)

    vistas: list[tuple[str | None, int]] = []
    for segundo in range(0, 400, 5):
        reloj.ahora = float(segundo)
        fase = escenario.actual()
        if not vistas or vistas[-1][0] != fase:
            vistas.append((fase, segundo))

    assert vistas[:6] == [
        (None, 0),
        ("exceso", 15),
        (None, 60),
        ("detencion", 120),
        (None, 210),
        ("exceso", 270),  # el tramo inicial no se repite
    ]


def test_una_fase_dura_entera_aunque_se_la_observe_tarde():
    reloj = Reloj()
    escenario = esc.Escenario(Anotador(), ("detencion",), reloj=reloj)
    escenario.actual()

    reloj.ahora = 500.0
    assert escenario.detenido()
    reloj.ahora = 500.0 + esc.DETENCION_S - 1
    assert escenario.detenido()


def test_las_duraciones_superan_los_umbrales_de_la_app():
    assert esc.MINIMO_DETENCION_S == MIN_STOP.total_seconds()
    assert esc.DETENCION_S > MIN_STOP.total_seconds()
    ajustes = esc.Ajustes(stale_after_min=10)
    assert esc.avisos_de_escala(esc.ROTACION, ajustes, 1.0) == []
    assert len(esc.avisos_de_escala(esc.ROTACION, ajustes, 0.3)) == 2
    assert esc.avisos_de_escala(("exceso",), ajustes, 0.01) == []


# ---- normal ----


def test_sin_evento_el_recorrido_es_identico_al_de_siempre(monkeypatch):
    def trazas(envolver: bool):
        reloj = Reloj(hasta=25.0)  # dentro del tramo normal inicial
        anotador = Anotador(reloj)
        sender = esc.Escenario(anotador, ("exceso",), reloj=reloj) if envolver else anotador
        _conducir(monkeypatch, sender, reloj)
        return anotador.vivos

    assert trazas(True) == trazas(False)


def test_normal_no_envuelve_el_sender_ni_lee_ajustes(monkeypatch):
    enchufados: list = []
    _preparar_flota(monkeypatch, enchufados)
    monkeypatch.setattr(
        "scripts.simulate_trucks.leer_ajustes",
        lambda *_: pytest.fail("normal no tiene que leer los ajustes"),
    )

    assert sim.ejecutar_simulaciones(1, "ABC123", 2.0, count=3)

    assert len(enchufados) == 3
    assert not any(isinstance(sender, esc.Escenario) for sender in enchufados)


def _preparar_flota(monkeypatch, enchufados):
    monkeypatch.setattr(
        "scripts.simulate_trucks.autenticar_admin", lambda: {"Authorization": "Bearer t"}
    )
    for nombre in ("registrar_camion", "limpiar_recorrido", "reiniciar_viaje"):
        monkeypatch.setattr(f"scripts.simulate_trucks.{nombre}", lambda *a, **k: None)
    monkeypatch.setattr("scripts.simulate_trucks.preparar_dispositivo", lambda *a, **k: "tok")
    monkeypatch.setattr(
        "scripts.simulate_trucks.simular_ruta", lambda *a, **k: enchufados.append(k["sender"])
    )


def test_mixto_envuelve_cada_camion_con_lo_suyo(monkeypatch):
    enchufados: list = []
    _preparar_flota(monkeypatch, enchufados)
    monkeypatch.setattr(
        "scripts.simulate_trucks.leer_ajustes", lambda *_: esc.Ajustes(100, 5)
    )

    assert sim.ejecutar_simulaciones(1, "ABC123", 2.0, count=3, scenario="mixto")

    assert sorted(sender.tipos for sender in enchufados) == sorted(
        esc.tipos_por_camion("mixto", i, 3) for i in range(3)
    )
    assert all(sender.ajustes == esc.Ajustes(100, 5) for sender in enchufados)


@pytest.mark.parametrize("opciones", [{"scenario": "nada"}, {"scenario_scale": 0.0}])
def test_opciones_invalidas_se_rechazan_antes_de_tocar_la_api(monkeypatch, opciones):
    monkeypatch.setattr(
        "scripts.simulate_trucks.autenticar_admin", lambda: pytest.fail("no debe loguearse")
    )

    with pytest.raises(ValueError):
        sim.ejecutar_simulaciones(1, "ABC123", 2.0, count=1, **opciones)


@pytest.mark.parametrize(
    "comando", [[str(ROOT / "scripts" / "simulate_trucks.py")], ["-m", "scripts.simulate_trucks"]]
)
def test_el_simulador_importa_como_archivo_y_como_modulo(comando, tmp_path):
    cwd = ROOT if comando[0] == "-m" else tmp_path
    resultado = subprocess.run(
        [sys.executable, *comando, "--help"], cwd=cwd, capture_output=True, text=True, timeout=60
    )

    assert resultado.returncode == 0, resultado.stderr
    assert "--scenario-scale" in resultado.stdout


# ---- exceso y detención ----


def test_exceso_informa_sobre_el_limite_y_avanza_en_consecuencia(monkeypatch):
    reloj = Reloj(hasta=100.0)
    anotador = Anotador(reloj)
    escenario = esc.Escenario(anotador, ("exceso",), esc.Ajustes(80, 10), reloj=reloj)

    _conducir(monkeypatch, escenario, reloj)

    antes = [v for t, _, _, v in anotador.vivos if t < esc.PRIMER_TRAMO_NORMAL_S]
    assert max(antes) <= 55.0 + 1e-6
    rapidos = [(a, b) for a, b in pairwise(anotador.vivos) if b[0] > 40]
    assert rapidos
    for a, b in rapidos:
        metros = sim.calcular_distancia_metros(a[1], a[2], b[1], b[2])
        assert b[3] == pytest.approx(80 * esc.FACTOR_EXCESO)
        assert metros / (b[0] - a[0]) * 3.6 == pytest.approx(b[3], rel=0.01)


def test_detencion_para_en_el_lugar_mas_de_dos_minutos_y_sigue(monkeypatch):
    reloj = Reloj(hasta=400.0)
    anotador = Anotador(reloj)
    escenario = esc.Escenario(anotador, ("detencion",), reloj=reloj)

    _conducir(monkeypatch, escenario, reloj)

    quietos = [i for i, v in enumerate(anotador.vivos) if v[3] == 0 and i > 0]
    primera = [i for i in quietos if anotador.vivos[i][0] < 260]
    tramo = [anotador.vivos[i] for i in primera]
    assert primera == list(range(primera[0], primera[-1] + 1))
    assert tramo[-1][0] - tramo[0][0] > MIN_STOP.total_seconds()
    assert len({(lat, lon) for _, lat, lon, _ in tramo}) == 1
    despues = anotador.vivos[primera[-1] + 1]
    assert despues[3] > 0
    assert (despues[1], despues[2]) != (tramo[0][1], tramo[0][2])


def test_ctrl_c_corta_durante_una_detencion(monkeypatch):
    """Con un `Event` real: la pausa no espera a terminar."""
    monkeypatch.setattr("scripts.simulate_trucks.cargar_ruta", lambda *_: CIRCUITO)
    reloj = Reloj()
    anotador = Anotador(reloj)
    escenario = esc.Escenario(anotador, ("detencion",), reloj=reloj)
    escenario.actual()
    reloj.ahora = esc.PRIMER_TRAMO_NORMAL_S  # el próximo punto cae en la detención
    stop = Event()
    Timer(0.3, stop.set).start()

    empezo = monotonic()
    sim.simular_ruta(1, "ABC123", 0.01, stop_event=stop, sender=escenario, objetivo_kmh=1e6)

    assert monotonic() - empezo < 3
    assert escenario.detenido()


# ---- sin señal ----


def test_el_corte_guarda_y_despues_manda_en_lotes_ordenados():
    reloj = Reloj()
    anotador = Anotador(reloj)
    escenario = esc.Escenario(anotador, ("sin-senal",), esc.Ajustes(90, 10), reloj=reloj)
    escenario.actual()
    reloj.ahora = esc.PRIMER_TRAMO_NORMAL_S

    for n in range(250):
        assert escenario(*_punto(n))
    assert anotador.vivos == [] and anotador.lotes == []
    assert escenario.sin_entregar() and escenario.pendientes == 250

    # Más que `stale_after_min`: en el mapa queda como `stop`.
    reloj.ahora += 10 * 60 + 1
    assert escenario.sin_senal()
    reloj.ahora += esc.MARGEN_SIN_SENAL_S
    assert escenario(*_punto(250))

    assert [len(lote) for _, lote in anotador.lotes] == [100, 100, 51]
    assert len({batch_id for batch_id, _ in anotador.lotes}) == 3
    enviados = [punto for _, lote in anotador.lotes for punto in lote]
    assert enviados == [_punto(n) for n in range(251)]
    assert not escenario.sin_entregar()


def test_un_lote_que_no_llega_se_reintenta_con_el_mismo_batch_id():
    reloj = Reloj()
    anotador = Anotador(reloj, fallas_de_lote=1)
    escenario = esc.Escenario(anotador, ("sin-senal",), reloj=reloj)
    escenario.actual()
    reloj.ahora = esc.PRIMER_TRAMO_NORMAL_S
    for n in range(3):
        escenario(*_punto(n))
    reloj.ahora += 1000

    assert not escenario.vaciar()
    assert escenario.pendientes == 3
    assert escenario.vaciar()

    assert anotador.lotes[0] == anotador.lotes[1]


# ---- contra la API real ----


DEPOSITO = (-31.4060, -64.1950)
PARADAS = [(-31.4100, -64.1900), (-31.4140, -64.1850)]


class RouterRecto:
    name = "fake"

    def route(self, points):
        desde, hasta = points
        return RouteResult(
            points=[(lat, lng) for lat, lng in sim.interpolar(desde, hasta, 25)],
            distance_m=1.0,
            duration_s=1.0,
            provider=self.name,
        )


@pytest.fixture()
def api(db_session, test_org, test_truck, admin_client, monkeypatch):
    """El simulador hablando con la API de prueba, con un viaje de dos paradas."""
    depot = Depot(
        organization_id=test_org.id, name="D", lat=DEPOSITO[0], lng=DEPOSITO[1], radius_m=150
    )
    charger = Charger(organization_id=test_org.id, name="Dador")
    db_session.add_all([depot, charger])
    db_session.flush()
    trip = Trip(
        organization_id=test_org.id,
        charger_id=charger.id,
        truck_id=test_truck.id,
        depot_id=depot.id,
        departure_at=datetime.now(UTC),
        status="planned",
    )
    db_session.add(trip)
    db_session.flush()
    for seq, (lat, lng) in enumerate(PARADAS, start=1):
        db_session.add(
            TripStop(trip_id=trip.id, seq=seq, address=f"P{seq}", lat=lat, lng=lng)
        )
    db_session.commit()
    token = provision_device(db_session, "SIM-001", test_truck.id)

    llamadas: list[str] = []

    def get(url, params=None, headers=None, timeout=None):
        llamadas.append(f"GET {urlsplit(url).path}")
        return admin_client.get(urlsplit(url).path, params=params, headers=headers)

    def post(url, json=None, data=None, headers=None, timeout=None):
        llamadas.append(f"POST {urlsplit(url).path}")
        return admin_client.post(urlsplit(url).path, json=json, data=data, headers=headers)

    monkeypatch.setattr("scripts.simulate_trucks.requests.get", get)
    monkeypatch.setattr("scripts.simulate_trucks.requests.post", post)
    monkeypatch.setattr("scripts.simulate_trucks.cargar_ruta", lambda *_: CIRCUITO)
    app.dependency_overrides[get_router] = lambda: RouterRecto()
    yield trip, token, llamadas
    app.dependency_overrides.pop(get_router, None)


def test_sin_senal_no_salta_hacia_atras_y_el_viaje_avanza_al_reconectar(db_session, api):
    trip, token, llamadas = api
    # Corte de 144 s simulados: más largo que el tramo hasta la primera parada.
    reloj = Reloj(hasta=330.0)
    enviados: list[tuple[float, float]] = []
    real = sim.constructor_de_sender(token)

    class Espia(sim.SenderDeDispositivo):
        def __call__(self, lat, lon, velocidad, rumbo, medido_en):
            enviados.append((lat, lon))
            return super().__call__(lat, lon, velocidad, rumbo, medido_en)

    escenario = esc.Escenario(
        Espia(real.punto, real.lote), ("sin-senal",), esc.Ajustes(90, 10), 0.2, reloj
    )
    emitidos: list[tuple[float, float]] = []
    estado: list[tuple[bool, int]] = []  # (¿guardando?, rutas pedidas hasta ahí)

    class Registro(esc.Escenario):
        def __call__(self, lat, lon, *resto):
            emitidos.append((lat, lon))
            antes = sum("route" in llamada for llamada in llamadas)
            ok = super().__call__(lat, lon, *resto)
            estado.append((bool(self.pendientes), antes))
            return ok

    escenario.__class__ = Registro

    sim.simular_ruta(1, "TEST123", 2.0, stop_event=reloj, sender=escenario, admin_headers={"x": "y"})

    cortes = [
        [rutas for _, rutas in grupo]
        for guardando, grupo in groupby(estado, key=lambda e: e[0])
        if guardando
    ]
    assert cortes
    assert all(len(set(corte)) == 1 for corte in cortes), "no se pide ruta sin entregar"
    db_session.expire_all()
    assert db_session.query(IngestedPoint).count() == len(emitidos) - escenario.pendientes
    assert db_session.query(RejectedIngestPoint).count() == 0
    assert db_session.get(Trip, trip.id).stops[0].status == "delivered"
    medidos = [p.recorded_at for p in db_session.query(TrackingPoint).order_by(TrackingPoint.id)]
    assert medidos == sorted(medidos)
    saltos = [sim.calcular_distancia_metros(*a, *b) for a, b in pairwise(emitidos)]
    assert max(saltos) < 100


def test_datos_invalidos_dejan_alertas_sin_frenar_los_buenos(db_session, api):
    _, token, _ = api
    reloj = Reloj(hasta=90.0)
    escenario = esc.Escenario(sim.constructor_de_sender(token), ("datos-invalidos",), reloj=reloj)

    sim.simular_ruta(1, "TEST123", 2.0, stop_event=reloj, sender=escenario, admin_headers={"x": "y"})

    db_session.expire_all()
    rechazados = db_session.query(RejectedIngestPoint).all()
    assert len(rechazados) == 4  # uno cada 15 s durante la ventana de 60 s
    assert {r.reason for r in rechazados} == {"invalid_point"}
    alerta = db_session.query(Alert).one()
    assert len(alerta.occurrences) == 4
    assert db_session.query(IngestedPoint).count() > 10


def test_alertas_corre_los_excesos_entre_camiones():
    assert esc.tipos_por_camion("alertas", 1, 3) == ("exceso",)
    inicios = [esc.fases_de_alertas(i)[0][1] for i in range(3)]
    assert inicios == [5.0, 20.0, 35.0]


def test_alertas_genera_excesos_y_salidas_de_geocerca(
    db_session, test_truck, admin_client, api, monkeypatch
):
    _, token, _ = api
    for metodo in ("patch", "delete"):
        monkeypatch.setattr(
            f"scripts.simulate_trucks.requests.{metodo}",
            lambda url, headers=None, timeout=None, _m=metodo, **kw: getattr(admin_client, _m)(
                urlsplit(url).path, headers=headers, **kw
            ),
        )
    reloj = Reloj(hasta=200.0)
    zona = sim.ZonaDePrueba(
        sim.constructor_de_sender(token), test_truck.id, "TEST123", {"x": "y"}, reloj=reloj
    )
    escenario = esc.Escenario(
        zona, ("exceso",), esc.Ajustes(90, 10), reloj=reloj, fases=esc.fases_de_alertas(0)
    )

    sim.simular_ruta(1, "TEST123", 2.0, stop_event=reloj, sender=escenario, admin_headers={"x": "y"})

    db_session.expire_all()
    assert db_session.query(TrackingPoint).filter(TrackingPoint.speed > 90).count() > 0
    eventos = db_session.query(GeofenceEvent).all()
    # Si el camión pega la vuelta también entra, y eso no es alerta.
    assert all(e.is_alert == (e.kind == "exit") for e in eventos)
    assert sum(e.is_alert for e in eventos) >= 2
    assert db_session.query(Geofence).one().name == "Prueba de alertas · TEST123"

    zona.borrar()
    db_session.expire_all()
    assert db_session.query(Geofence).count() == 0
    assert db_session.query(GeofenceEvent).count() == len(eventos)


def test_leer_ajustes_usa_los_de_la_organizacion(db_session, test_org, api):
    test_org.speed_limit_kmh, test_org.stale_after_min = 70, 4
    db_session.commit()

    assert sim.leer_ajustes({"x": "y"}) == esc.Ajustes(70, 4)


def test_leer_ajustes_cae_a_los_valores_por_defecto(monkeypatch):
    def caido(*_args, **_kwargs):
        raise sim.requests.ConnectionError("sin red")

    monkeypatch.setattr("scripts.simulate_trucks.requests.get", caido)

    assert sim.leer_ajustes({}) == esc.Ajustes(90, 10)


def test_teltonika_manda_el_lote_guardado_en_un_paquete(db_session, test_truck):
    imei = sim.identificador_simulado(test_truck.id, "teltonika")
    provision_device(db_session, imei, test_truck.id, "teltonika")
    factory = sessionmaker(bind=db_session.get_bind())
    # El protocolo trunca a milisegundos: sin margen, el primero cae antes de la asignación.
    ahora = datetime.now(UTC) + timedelta(seconds=1)
    puntos = [
        (-31.4, -64.2 + n * 1e-4, 40.0, 90.0, ahora + timedelta(milliseconds=10 * n))
        for n in range(100)
    ]
    invalido = (esc.LATITUD_INVALIDA, -64.2, 40.0, 90.0, ahora - timedelta(milliseconds=1))

    async def enviar(port: int) -> bool:
        # El sender vive sólo acá: al soltarlo se cierra su conexión, que el
        # gateway espera para apagarse.
        sender = sim.constructor_de_sender_teltonika(imei, "127.0.0.1", port)
        return await asyncio.to_thread(sender.enviar_lote, [*puntos, invalido], "lote")

    async def escenario() -> bool:
        server = await serve("127.0.0.1", 0, session_factory=factory, limits=GatewayLimits())
        try:
            return await enviar(server.sockets[0].getsockname()[1])
        finally:
            server.close()
            await server.wait_closed()

    assert asyncio.run(escenario())
    db_session.expire_all()
    assert db_session.query(IngestedPoint).count() == 100
    assert db_session.query(RejectedIngestPoint).one().reason == "invalid_point"
