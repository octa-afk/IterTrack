"""Historial de la demo: recorridos pasados para que los reportes tengan datos.

Lo usa `seed_demo --history-days N`. Escribe directo en la base y no por la
ingesta: la ingesta movería los viajes abiertos, y la asignación de los equipos
no cubre fechas anteriores a su alta. Deja las mismas filas que
`devices.ingest_points` (`tracking_points`, `ingested_points` y alguna de
`rejected_ingest_points`), así los cinco reportes tienen qué mostrar.

Son días completos anteriores a hoy, en horario laboral, sobre los circuitos del
repo y con semilla fija. No sale a la red.
"""

import json
import random
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from itertools import accumulate, pairwise
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import insert
from sqlalchemy.orm import Session

from scripts.simulate_trucks import (
    TruckConfig,
    calcular_distancia_metros,
    calcular_rumbo,
    cargar_ruta,
    identificador_simulado,
)
from source.models.device import Device, DeviceAssignment
from source.models.ingestion import IngestedPoint, RejectedIngestPoint
from source.models.organization import Organization
from source.models.truck import TrackingPoint, Truck

# Con 31 días tiene que entrar holgado en `reports.MAX_POINTS` (300 000 por camión).
MAX_HISTORY_DAYS = 31
SEMILLA = "itertrack-demo"
# Argentina no tiene horario de verano.
HORA_LOCAL = timezone(timedelta(hours=-3))
PASO_ANDANDO_S = 10
# Por debajo del `stale_after_min` más chico (2 min): si no, la detención se parte.
PASO_DETENIDO_S = 60


@dataclass(frozen=True)
class Muestra:
    """Una medición del historial."""

    at: datetime
    lat: float
    long: float
    speed: float
    heading: float


@dataclass(frozen=True)
class HistoryResult:
    points: int
    rejected: int
    truck_days: int
    skipped_trucks: list[int]


class _Circuito:
    """Un circuito del repo recorrido por distancia, en bucle."""

    def __init__(self, puntos: Sequence[Sequence[float]], indice_inicial: int) -> None:
        self.puntos = [*puntos, puntos[0]]
        tramos = [
            calcular_distancia_metros(a[0], a[1], b[0], b[1]) for a, b in pairwise(self.puntos)
        ]
        self.acumulado = list(accumulate(tramos, initial=0.0))
        self.inicio = self.acumulado[indice_inicial % len(puntos)]

    def en(self, metros: float) -> tuple[float, float, float]:
        """`(lat, lon, rumbo)` a `metros` del punto de partida del camión."""
        posicion = (self.inicio + metros) % self.acumulado[-1]
        i = bisect_right(self.acumulado, posicion) - 1
        a, b = self.puntos[i], self.puntos[i + 1]
        fraccion = (posicion - self.acumulado[i]) / (self.acumulado[i + 1] - self.acumulado[i])
        return (
            a[0] + (b[0] - a[0]) * fraccion,
            a[1] + (b[1] - a[1]) * fraccion,
            calcular_rumbo(a[0], a[1], b[0], b[1]),
        )


def _jornada(
    rng: random.Random, circuito: _Circuito, dia: date, speed_limit_kmh: int
) -> list[Muestra]:
    """La actividad de un camión en un día: detenido, recorridos y detenciones."""
    sabado, domingo = dia.weekday() == 5, dia.weekday() == 6
    if domingo:
        recorridos = 1 if rng.random() < 0.3 else 0
    else:
        recorridos = 1 if sabado else rng.choice((2, 3, 3, 4))
    if not recorridos:
        return []

    reloj = datetime.combine(dia, time(7, 30), HORA_LOCAL) + timedelta(seconds=rng.randrange(2700))
    metros = 0.0
    rumbo = circuito.en(metros)[2]
    muestras: list[Muestra] = []

    def anotar(velocidad: float) -> None:
        lat, lon, _ = circuito.en(metros)
        muestras.append(
            Muestra(reloj.astimezone(UTC), round(lat, 6), round(lon, 6), velocidad, rumbo)
        )

    def detenido(segundos: int) -> None:
        nonlocal reloj
        for _ in range(segundos // PASO_DETENIDO_S + 1):
            anotar(0.0)
            reloj += timedelta(seconds=PASO_DETENIDO_S)

    def andar(segundos: int) -> None:
        nonlocal reloj, metros, rumbo
        ticks = segundos // PASO_ANDANDO_S
        crucero = rng.uniform(30, 52)
        # Algún tramo por encima del máximo de la organización.
        exceso = range(0)
        if rng.random() < 0.25:
            desde = rng.randrange(ticks // 2)
            exceso = range(desde, desde + rng.randrange(9, 15))
        semaforo = rng.randrange(10, ticks - 5)
        for tick in range(ticks):
            if tick in exceso:
                velocidad = speed_limit_kmh + rng.uniform(6, 18)
            elif semaforo <= tick < semaforo + 4:
                velocidad = 0.0  # menos de 2 min: no parte el recorrido
            else:
                velocidad = crucero + rng.uniform(-8, 8)
            velocidad = round(velocidad, 1)
            metros += velocidad / 3.6 * PASO_ANDANDO_S
            if velocidad:
                rumbo = round(circuito.en(metros)[2], 1) % 360
            anotar(velocidad)
            reloj += timedelta(seconds=PASO_ANDANDO_S)

    detenido(rng.randrange(180, 360))
    for numero in range(recorridos):
        andar(rng.randrange(480, 900) if sabado or domingo else rng.randrange(720, 1680))
        ultimo = numero == recorridos - 1
        detenido(rng.randrange(240, 480) if ultimo else rng.randrange(900, 4200))
    return muestras


def _asignacion_simulada(
    db: Session, truck_id: int, device_prefix: str
) -> DeviceAssignment | None:
    """La asignación del equipo simulado; `None` si el camión tiene hardware real."""
    simulados = {
        f"{device_prefix}-{truck_id:03d}",
        identificador_simulado(truck_id),
        identificador_simulado(truck_id, "teltonika"),
    }
    consulta = (
        db.query(DeviceAssignment, Device.identifier)
        .join(Device, Device.id == DeviceAssignment.device_id)
        .filter(DeviceAssignment.truck_id == truck_id)
    )
    abierta = consulta.filter(DeviceAssignment.valid_to.is_(None)).first()
    if abierta is not None:
        return abierta[0] if abierta[1] in simulados else None
    ultima = (
        consulta.filter(Device.identifier.in_(simulados))
        .order_by(DeviceAssignment.valid_from.desc())
        .first()
    )
    return ultima[0] if ultima else None


def _escribir_dia(
    db: Session,
    rng: random.Random,
    truck_id: int,
    asignacion: DeviceAssignment,
    batch_id: str,
    muestras: list[Muestra],
) -> int:
    """Inserta las filas de un día y devuelve cuántos rechazos dejó."""
    puntos: list[dict[str, Any]] = []
    ingeridos: list[dict[str, Any]] = []
    for sequence, muestra in enumerate(muestras, start=1):
        recibido = muestra.at + timedelta(seconds=1)
        medicion: dict[str, Any] = {
            "truck_id": truck_id,
            "lat": muestra.lat,
            "long": muestra.long,
            "speed": muestra.speed,
            "heading": muestra.heading,
            "recorded_at": muestra.at,
            "received_at": recibido,
        }
        puntos.append({**medicion, "timestamp": muestra.at.replace(tzinfo=None)})
        ingeridos.append(
            {
                **medicion,
                "device_id": asignacion.device_id,
                "assignment_id": asignacion.id,
                "batch_id": batch_id,
                "sequence": sequence,
            }
        )
    db.execute(insert(TrackingPoint), puntos)
    db.execute(insert(IngestedPoint), ingeridos)

    # Algún punto rechazado, para que Registros muestre motivos. Sin alerta: las
    # alertas abiertas son para problemas de ahora.
    if rng.random() >= 0.4:
        return 0
    rechazados = []
    for extra in range(1, rng.randrange(2, 4)):
        muestra = rng.choice(muestras)
        sequence = len(muestras) + extra
        rechazados.append(
            {
                "device_id": asignacion.device_id,
                "assignment_id": asignacion.id,
                "batch_id": batch_id,
                "sequence": sequence,
                "reason": "invalid_point",
                "raw_payload": json.dumps(
                    {
                        "sequence": sequence,
                        "lat": 95.0,
                        "long": muestra.long,
                        "speed": muestra.speed,
                        "heading": muestra.heading,
                        "recorded_at": muestra.at.isoformat(),
                    },
                    separators=(",", ":"),
                ),
                "rejected_at": muestra.at + timedelta(seconds=1),
            }
        )
    db.execute(insert(RejectedIngestPoint), rechazados)
    return len(rechazados)


def seed_history(
    db: Session,
    organization: Organization,
    truck_configs: list[TruckConfig],
    device_prefix: str,
    days: int,
    now: datetime | None = None,
) -> HistoryResult:
    """Genera los `days` días anteriores a hoy para los camiones de `organization`.

    Un día que ya tiene posiciones del camión (historial previo o telemetría) no
    se toca, así repetirlo no duplica. Los camiones de otra organización o con un
    equipo que no es simulado se saltean.
    """
    if not 0 <= days <= MAX_HISTORY_DAYS:
        raise ValueError(f"days debe estar entre 0 y {MAX_HISTORY_DAYS}")
    hoy = (now or datetime.now(UTC)).astimezone(HORA_LOCAL).date()
    total = rechazados = dias = 0
    salteados: list[int] = []
    for config in truck_configs:
        truck = db.get(Truck, config.truck_id)
        if truck is None or truck.organization_id != organization.id:
            salteados.append(config.truck_id)
            continue
        asignacion = _asignacion_simulada(db, truck.id, device_prefix)
        if asignacion is None:
            salteados.append(truck.id)
            continue
        circuito = _Circuito(cargar_ruta(config.route_file), config.route_offset)
        for atras in range(days, 0, -1):
            dia = hoy - timedelta(days=atras)
            desde = datetime.combine(dia, time(), HORA_LOCAL).astimezone(UTC)
            ocupado = (
                db.query(TrackingPoint.id)
                .filter(
                    TrackingPoint.truck_id == truck.id,
                    TrackingPoint.recorded_at >= desde,
                    TrackingPoint.recorded_at < desde + timedelta(days=1),
                )
                .first()
            )
            if ocupado:
                continue
            batch_id = str(uuid5(NAMESPACE_URL, f"{SEMILLA}:{truck.id}:{dia.isoformat()}"))
            # El simulador borra `tracking_points` al arrancar, pero no lo ingerido.
            db.query(IngestedPoint).filter(IngestedPoint.batch_id == batch_id).delete(
                synchronize_session=False
            )
            db.query(RejectedIngestPoint).filter(RejectedIngestPoint.batch_id == batch_id).delete(
                synchronize_session=False
            )
            rng = random.Random(f"{SEMILLA}:{truck.id}:{dia.isoformat()}")
            muestras = _jornada(rng, circuito, dia, organization.speed_limit_kmh)
            if not muestras:
                continue
            rechazados += _escribir_dia(db, rng, truck.id, asignacion, batch_id, muestras)
            total += len(muestras)
            dias += 1
    db.commit()
    return HistoryResult(
        points=total, rejected=rechazados, truck_days=dias, skipped_trucks=salteados
    )
