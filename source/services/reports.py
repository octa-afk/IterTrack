"""Reportes de flota: posiciones, recorridos, detenciones, excesos, resumen y registros.

Todo se deriva de lo que la ingesta ya guarda (`tracking_points`,
`ingested_points` y `rejected_ingest_points`); no hay tablas nuevas. Los
recorridos, las detenciones y los excesos se calculan al pedirlos, a partir de la
velocidad que informó el equipo.

Alcance igual al del resto de las lecturas: cada organización ve sus camiones y
`platform_admin` ve todos. Un camión ajeno responde `404`, como en `/trucks`.
"""

import csv
import io
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from itertools import chain, pairwise
from typing import Any, Literal, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Query as Query_
from sqlalchemy.orm import Session

from source import models
from source.database.config import settings
from source.database.database import get_db
from source.models.organization import DEFAULT_SPEED_LIMIT_KMH
from source.models.user import ROLE_PLATFORM_ADMIN
from source.schemas.report import (
    DriveRow,
    LogRow,
    LogsReport,
    PositionRow,
    PositionsReport,
    SpeedingRow,
    StopRow,
    SummaryRow,
)
from source.services.auth import get_current_user
from source.services.tracking import IDLE_BELOW_KMH, STALE_AFTER, since_transfer

router = APIRouter(prefix="/reports", tags=["reports"])

DEFAULT_RANGE = timedelta(hours=24)
MAX_RANGE = timedelta(days=31)
# Filas que devuelve un listado.
MAX_ROWS = 5000
# El CSV es para descargar y abrir en Excel: admite muchas más filas que la pantalla.
CSV_MAX_ROWS = 50_000
# Puntos para calcular tramos. Por camión entra un mes entero a un punto cada 10 s
# (267.840); el total acota cuánto trabaja un solo pedido de flota.
MAX_POINTS = 300_000
MAX_POINTS_TOTAL = 1_000_000
# Un alto más corto que esto es un semáforo, no una detención: se absorbe en el
# recorrido. Un tramo en movimiento de menos de `MIN_DRIVE_M` es ruido de GPS.
MIN_STOP = timedelta(minutes=2)
MIN_DRIVE_M = 100.0
# Un exceso necesita duración y varios puntos: uno solo puede ser un salto del GPS.
# Sin puntos durante más de `MAX_SPEEDING_GAP` no se sabe si el camión siguió excedido.
MIN_SPEEDING = timedelta(seconds=20)
MIN_SPEEDING_POINTS = 3
MAX_SPEEDING_GAP = timedelta(seconds=60)
# Un período que terminó hace más que esto no dice nada de lo que pasa ahora.
ONGOING_MARGIN = timedelta(seconds=60)
MAX_DATA_CHARS = 2000

Format = Literal["json", "csv"]


class Period(NamedTuple):
    start: datetime
    end: datetime


def _utc(moment: datetime) -> datetime:
    """SQLite devuelve fechas sin zona; todo lo que sale de la base es UTC."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def get_period(
    from_: datetime | None = Query(None, alias="from", description="Inicio (ISO 8601)"),
    to: datetime | None = Query(None, description="Fin (ISO 8601)"),
) -> Period:
    try:
        end = _utc(to) if to else datetime.now(UTC)
        start = _utc(from_) if from_ else end - DEFAULT_RANGE
    except OverflowError:
        # Cerca del año 1 o del 9999, pasar a UTC o restar 24 h se sale del calendario.
        raise HTTPException(status_code=422, detail="Fecha fuera de rango") from None
    if start >= end:
        raise HTTPException(
            status_code=422,
            detail="`from` debe ser anterior a `to`",
        )
    if end - start > MAX_RANGE:
        raise HTTPException(
            status_code=422,
            detail=f"El rango no puede superar {MAX_RANGE.days} días",
        )
    return Period(start, end)


def _scoped_trucks(db: Session, user: models.User, truck_id: int | None) -> list[models.Truck]:
    query = db.query(models.Truck)
    if user.role != ROLE_PLATFORM_ADMIN:
        query = query.filter(models.Truck.organization_id == user.organization_id)
    if truck_id is not None:
        query = query.filter(models.Truck.id == truck_id)
    trucks = query.order_by(models.Truck.plate).all()
    if truck_id is not None and not trucks:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="camión no encontrado")
    return trucks


def _visible_points(db: Session, user: models.User) -> Query_[models.TrackingPoint]:
    """Una organización no ve lo que un camión hizo antes de ser suyo."""
    query = db.query(models.TrackingPoint)
    if user.role != ROLE_PLATFORM_ADMIN:
        query = query.join(models.Truck).filter(since_transfer())
    return query


# --- CSV --------------------------------------------------------------------
#
# Pensado para Excel en configuración es-AR: separador `;`, coma decimal, fechas
# `dd/mm/yyyy HH:MM:SS` en hora local y unidades legibles. El JSON no cambia.

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
CSV_DELIMITER = ";"
# Argentina no tiene horario de verano: si el entorno no trae tzdata, UTC-3 es exacto.
_FALLBACK_TZ = timezone(timedelta(hours=-3))

# Textos de la pantalla (`frontend/src/lib/reportes.ts`).
RESULT_LABELS = {"accepted": "Aceptado", "rejected": "Rechazado"}
REASON_LABELS = {
    "invalid_point": "Punto inválido",
    "no_assignment": "Sin camión asignado",
    "inactive_truck": "Camión inactivo",
    "no_truck": "Camión inexistente",
}

# (encabezado, clave, tipo). `{tz}` en el encabezado se reemplaza por la zona.
Column = tuple[str, str, str]


def _report_tz() -> tzinfo:
    try:
        return ZoneInfo(settings.report_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return _FALLBACK_TZ


def _tz_label() -> str:
    key = settings.report_timezone
    if key == "America/Argentina/Cordoba":
        return "hora de Córdoba"
    return f"hora {key}"


def _safe_cell(value: object) -> object:
    """Una celda de texto que empieza con `=`, `+`, `-` o `@` la ejecuta Excel."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _decimal(value: float, places: int) -> str:
    text = f"{value:.{places}f}"
    if text.startswith("-") and not text.strip("-0."):
        text = text[1:]  # un -0,000000 no es un número que se quiera ver
    return text.replace(".", ",")


def _duration(seconds: int) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def _format_cell(value: Any, kind: str, tz: tzinfo) -> object:
    """Los números van como número (sin comilla aunque sean negativos); sólo el texto se protege."""
    if value is None:
        return ""
    if kind == "dt":
        return _utc(value).astimezone(tz).strftime("%d/%m/%Y %H:%M:%S")
    if kind == "speed":
        return _decimal(value, 1)
    if kind == "heading":
        return _decimal(value, 0)
    if kind == "coord":
        return _decimal(value, 6)
    if kind == "km":
        return _decimal(value / 1000, 2)
    if kind == "dur":
        return _duration(value)
    if kind == "int":
        return str(int(value))
    if kind == "result":
        return RESULT_LABELS.get(value, value)
    if kind == "reason":
        return REASON_LABELS.get(value, value)
    return _safe_cell(value)


def _csv_response(
    name: str,
    columns: Sequence[Column],
    rows: Sequence[dict[str, Any]],
    truncated: bool = False,
) -> Response:
    tz = _report_tz()
    label = _tz_label()
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=CSV_DELIMITER, lineterminator="\r\n")
    writer.writerow([header.replace("{tz}", label) for header, _, _ in columns])
    for row in rows:
        writer.writerow([_format_cell(row[key], kind, tz) for _, key, kind in columns])
    headers = {}
    if truncated:
        writer.writerow(
            [
                f"Se muestran las primeras {len(rows)} filas; "
                "acotá el período o el camión",
                *[""] * (len(columns) - 1),
            ]
        )
        headers["X-Truncated"] = "true"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    headers["Content-Disposition"] = f'attachment; filename="{name}-{stamp}.csv"'
    return Response(
        content="\ufeff" + buffer.getvalue(),  # BOM: Excel abre bien los acentos
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )


# --- Posiciones -------------------------------------------------------------

POSITION_COLUMNS: list[Column] = [
    ("Fecha ({tz})", "recorded_at", "dt"),
    ("Patente", "plate", "text"),
    ("Latitud", "lat", "coord"),
    ("Longitud", "long", "coord"),
    ("Velocidad (km/h)", "speed", "speed"),
    ("Rumbo (°)", "heading", "heading"),
]


@router.get("/positions", response_model=PositionsReport)
def positions_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    trucks = _scoped_trucks(db, current_user, truck_id)
    plates = {t.id: t.plate for t in trucks}
    cap = CSV_MAX_ROWS if format == "csv" else MAX_ROWS
    rows = (
        _visible_points(db, current_user)
        .filter(
            models.TrackingPoint.truck_id.in_(plates),
            models.TrackingPoint.recorded_at >= period.start,
            models.TrackingPoint.recorded_at <= period.end,
        )
        .order_by(models.TrackingPoint.recorded_at.desc(), models.TrackingPoint.id.desc())
        .limit(cap + 1)
        .all()
    )
    items = [
        PositionRow(
            id=p.id,
            truck_id=p.truck_id,
            plate=plates[p.truck_id],
            recorded_at=_utc(p.recorded_at),
            lat=p.lat,
            long=p.long,
            speed=p.speed,
            heading=p.heading,
        )
        for p in rows[:cap]
    ]
    truncated = len(rows) > cap
    if format == "csv":
        return _csv_response(
            "posiciones", POSITION_COLUMNS, [i.model_dump() for i in items], truncated
        )
    return PositionsReport(items=items, truncated=truncated)


# --- Recorridos y detenciones ----------------------------------------------


@dataclass(slots=True)  # hay cientos de miles a la vez: sin `__dict__` ocupan menos
class _Point:
    at: datetime
    lat: float
    long: float
    speed: float


@dataclass
class _Run:
    moving: bool
    points: list[_Point]
    # Hubo un corte de señal entre este tramo y el anterior: no se unen.
    gap_before: bool = False
    # Lo mismo con el tramo siguiente; `None` si no hay otro.
    gap_after: bool | None = None
    distance_m: float = field(default=0.0)

    @property
    def duration(self) -> timedelta:
        return self.points[-1].at - self.points[0].at


def _haversine_m(a: _Point, b: _Point) -> float:
    radius = 6_371_000.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dphi = p2 - p1
    dlmb = math.radians(b.long - a.long)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(h))


def _path_length_m(points: list[_Point]) -> float:
    return sum(_haversine_m(a, b) for a, b in pairwise(points))


@dataclass(frozen=True)
class Thresholds:
    """Umbrales de la organización dueña del camión."""

    stale_after: timedelta = STALE_AFTER
    idle_below_kmh: int = IDLE_BELOW_KMH
    speed_limit_kmh: int = DEFAULT_SPEED_LIMIT_KMH


def _thresholds(db: Session, trucks: list[models.Truck]) -> dict[int, Thresholds]:
    """Umbrales por camión con una sola consulta: cada uno usa los de su organización."""
    org_ids = {t.organization_id for t in trucks}
    if not org_ids:
        return {}
    by_org = {
        org.id: Thresholds(
            timedelta(minutes=org.stale_after_min), org.idle_below_kmh, org.speed_limit_kmh
        )
        for org in db.query(models.Organization).filter(models.Organization.id.in_(org_ids))
    }
    return {t.id: by_org.get(t.organization_id, Thresholds()) for t in trucks}


def _split_runs(points: list[_Point], th: Thresholds = Thresholds()) -> list[_Run]:
    """Agrupa puntos consecutivos con el mismo estado (movimiento o detenido)."""
    runs: list[_Run] = []
    for point in points:
        moving = point.speed >= th.idle_below_kmh
        last = runs[-1] if runs else None
        gap = last is not None and point.at - last.points[-1].at > th.stale_after
        if last is None or gap or last.moving != moving:
            runs.append(_Run(moving=moving, points=[point], gap_before=gap))
        else:
            last.points.append(point)
    return runs


def _absorb_short_stops(runs: list[_Run]) -> list[_Run]:
    """Un alto corto entre dos tramos en movimiento (semáforo) no parte el recorrido."""
    out: list[_Run] = []
    for run in runs:
        if (
            run.moving
            and not run.gap_before
            and len(out) >= 2
            and out[-1].duration < MIN_STOP
            and not out[-1].moving
            and not out[-1].gap_before
            and out[-2].moving
        ):
            stop = out.pop()
            out[-1].points += stop.points + run.points
            continue
        out.append(run)
    return out


def _segments(
    points: list[_Point], th: Thresholds = Thresholds()
) -> tuple[list[_Run], list[_Run]]:
    runs = _absorb_short_stops(_split_runs(points, th))
    for run, following in pairwise(runs):
        run.gap_after = following.gap_before
    drives: list[_Run] = []
    stops: list[_Run] = []
    for run in runs:
        if run.moving:
            run.distance_m = _path_length_m(run.points)
            if len(run.points) >= 2 and run.distance_m >= MIN_DRIVE_M:
                drives.append(run)
        elif run.duration >= MIN_STOP:
            stops.append(run)
    return drives, stops


def _speeding(points: list[_Point], limit_kmh: int) -> list[list[_Point]]:
    """Rachas de puntos consecutivos sobre el límite que cuentan como exceso."""
    runs: list[list[_Point]] = []
    previous: _Point | None = None  # el punto anterior, sólo si excedía
    for point in points:
        if point.speed <= limit_kmh:
            previous = None
            continue
        if previous is None or point.at - previous.at > MAX_SPEEDING_GAP:
            runs.append([])
        runs[-1].append(point)
        previous = point
    return [
        run
        for run in runs
        if len(run) >= MIN_SPEEDING_POINTS and run[-1].at - run[0].at >= MIN_SPEEDING
    ]


def _period_points(
    db: Session, user: models.User, truck_ids: list[int], period: Period
) -> Query_[models.TrackingPoint]:
    return _visible_points(db, user).filter(
        models.TrackingPoint.truck_id.in_(truck_ids),
        models.TrackingPoint.recorded_at >= period.start,
        models.TrackingPoint.recorded_at <= period.end,
    )


def _check_point_limits(
    db: Session, user: models.User, trucks: list[models.Truck], period: Period
) -> None:
    """Rechaza un pedido demasiado grande contando en la base, antes de cargar nada.

    No se trunca: un recorrido cortado daría distancias y tiempos falsos.
    """
    counts = {
        truck_id: total
        for truck_id, total in _period_points(db, user, [t.id for t in trucks], period)
        .with_entities(models.TrackingPoint.truck_id, func.count())
        .group_by(models.TrackingPoint.truck_id)
    }
    for truck in trucks:
        if counts.get(truck.id, 0) > MAX_POINTS:
            raise HTTPException(
                status_code=422,
                detail=f"El camión {truck.plate} tiene demasiados puntos en el período: "
                "acotá las fechas",
            )
    if sum(counts.values()) > MAX_POINTS_TOTAL:
        raise HTTPException(
            status_code=422,
            detail="La flota tiene demasiados puntos en el período: "
            "elegí un camión o acotá las fechas",
        )


def _load_points(
    db: Session, user: models.User, truck: models.Truck, period: Period
) -> list[_Point]:
    """Los puntos de un solo camión, para no tener la flota entera en memoria.

    Quien llama no debe guardarlos en una variable de su bucle: seguirían vivos
    mientras se cargan los del camión siguiente.
    """
    rows = (
        _period_points(db, user, [truck.id], period)
        # Columnas sueltas y por lotes: ni objetos ORM ni el resultado crudo entero.
        .with_entities(
            models.TrackingPoint.recorded_at,
            models.TrackingPoint.lat,
            models.TrackingPoint.long,
            models.TrackingPoint.speed,
        )
        .order_by(models.TrackingPoint.recorded_at, models.TrackingPoint.id)
        .yield_per(10_000)
    )
    return [_Point(_utc(at), lat, long, speed) for at, lat, long, speed in rows]


def _no_data(points: list[_Point], period: Period, now: datetime, th: Thresholds) -> timedelta:
    """Tiempo sin reportes: los huecos mayores al umbral de «sin señal», enteros.

    Cuentan también los bordes del período. Un equipo con el reloj adelantado
    puede dejar puntos en el futuro: se llevan a `end`, porque el futuro no cuenta.
    """
    end = min(period.end, now)
    if end <= period.start:
        return timedelta()
    if not points:
        return end - period.start
    moments = chain([period.start], (min(p.at, end) for p in points), [end])
    gaps = (b - a for a, b in pairwise(moments))
    return sum((gap for gap in gaps if gap > th.stale_after), timedelta())


def _ongoing(
    run: list[_Point], points: list[_Point], period: Period, now: datetime, max_age: timedelta
) -> bool:
    """El tramo llega al último punto del camión, que es reciente, y el período, hasta ahora."""
    return (
        run[-1] is points[-1]
        and now - run[-1].at <= max_age
        and period.end >= now - ONGOING_MARGIN
    )


def _seconds(delta: timedelta) -> int:
    return int(delta.total_seconds())


def _kmh(distance_m: float, duration: timedelta) -> float:
    seconds = duration.total_seconds()
    return round(distance_m / seconds * 3.6, 1) if seconds > 0 else 0.0


def _drive_row(
    truck: models.Truck, run: _Run, th: Thresholds, period: Period, now: datetime
) -> DriveRow:
    first, last = run.points[0], run.points[-1]
    ended_no_data = run.gap_after
    if ended_no_data is None:
        ended_no_data = min(period.end, now) - last.at > th.stale_after
    return DriveRow(
        truck_id=truck.id,
        plate=truck.plate,
        start_at=first.at,
        end_at=last.at,
        duration_s=_seconds(run.duration),
        distance_m=round(run.distance_m, 1),
        avg_speed_kmh=_kmh(run.distance_m, run.duration),
        max_speed_kmh=max(p.speed for p in run.points),
        start_lat=first.lat,
        start_long=first.long,
        end_lat=last.lat,
        end_long=last.long,
        ended_no_data=ended_no_data,
    )


def _stop_rows(
    truck: models.Truck, points: list[_Point], th: Thresholds, period: Period, now: datetime
) -> list[StopRow]:
    return [
        StopRow(
            truck_id=truck.id,
            plate=truck.plate,
            start_at=run.points[0].at,
            end_at=run.points[-1].at,
            duration_s=_seconds(run.duration),
            lat=run.points[0].lat,
            long=run.points[0].long,
            ongoing=_ongoing(run.points, points, period, now, th.stale_after),
        )
        for run in _segments(points, th)[1]
    ]


def _speeding_rows(
    truck: models.Truck, points: list[_Point], limit_kmh: int, period: Period, now: datetime
) -> list[SpeedingRow]:
    rows: list[SpeedingRow] = []
    for run in _speeding(points, limit_kmh):
        peak = max(run, key=lambda p: p.speed)  # si empatan, el primero
        rows.append(
            SpeedingRow(
                truck_id=truck.id,
                plate=truck.plate,
                start_at=run[0].at,
                end_at=run[-1].at,
                duration_s=_seconds(run[-1].at - run[0].at),
                max_speed_kmh=peak.speed,
                limit_kmh=limit_kmh,
                lat=peak.lat,
                long=peak.long,
                peak_at=peak.at,
                ongoing=_ongoing(run, points, period, now, MAX_SPEEDING_GAP),
            )
        )
    return rows


DRIVE_COLUMNS: list[Column] = [
    ("Patente", "plate", "text"),
    ("Inicio ({tz})", "start_at", "dt"),
    ("Fin ({tz})", "end_at", "dt"),
    ("Duración (h:mm:ss)", "duration_s", "dur"),
    ("Distancia (km)", "distance_m", "km"),
    ("Velocidad media (km/h)", "avg_speed_kmh", "speed"),
    ("Velocidad máxima (km/h)", "max_speed_kmh", "speed"),
    ("Latitud inicial", "start_lat", "coord"),
    ("Longitud inicial", "start_long", "coord"),
    ("Latitud final", "end_lat", "coord"),
    ("Longitud final", "end_long", "coord"),
]

STOP_COLUMNS: list[Column] = [
    ("Patente", "plate", "text"),
    ("Inicio ({tz})", "start_at", "dt"),
    ("Fin ({tz})", "end_at", "dt"),
    ("Duración (h:mm:ss)", "duration_s", "dur"),
    ("Latitud", "lat", "coord"),
    ("Longitud", "long", "coord"),
]

SPEEDING_COLUMNS: list[Column] = [
    ("Patente", "plate", "text"),
    ("Inicio ({tz})", "start_at", "dt"),
    ("Fin ({tz})", "end_at", "dt"),
    ("Duración (h:mm:ss)", "duration_s", "dur"),
    ("Velocidad máxima (km/h)", "max_speed_kmh", "speed"),
    ("Límite (km/h)", "limit_kmh", "int"),
    ("Hora del pico ({tz})", "peak_at", "dt"),
    ("Latitud", "lat", "coord"),
    ("Longitud", "long", "coord"),
]

SUMMARY_COLUMNS: list[Column] = [
    ("Patente", "plate", "text"),
    ("Puntos", "points", "int"),
    ("Primer punto ({tz})", "first_at", "dt"),
    ("Último punto ({tz})", "last_at", "dt"),
    ("Distancia (km)", "distance_m", "km"),
    ("Velocidad media (km/h)", "avg_speed_kmh", "speed"),
    ("Velocidad máxima (km/h)", "max_speed_kmh", "speed"),
    ("En movimiento (h:mm:ss)", "moving_s", "dur"),
    ("Detenido (h:mm:ss)", "stopped_s", "dur"),
    ("Recorridos", "drives", "int"),
    ("Detenciones", "stops", "int"),
]


def _respond(
    name: str,
    columns: Sequence[Column],
    rows: Sequence[Any],
    format: Format,
) -> Any:
    if format == "csv":
        return _csv_response(
            name,
            columns,
            [r.model_dump() for r in rows[:CSV_MAX_ROWS]],
            truncated=len(rows) > CSV_MAX_ROWS,
        )
    return rows


@router.get("/drives", response_model=list[DriveRow])
def drives_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    now = datetime.now(UTC)
    trucks = _scoped_trucks(db, current_user, truck_id)
    _check_point_limits(db, current_user, trucks, period)
    limits = _thresholds(db, trucks)
    rows: list[DriveRow] = []
    for truck in trucks:
        rows += [
            _drive_row(truck, run, limits[truck.id], period, now)
            for run in _segments(
                _load_points(db, current_user, truck, period), limits[truck.id]
            )[0]
        ]
    rows.sort(key=lambda r: r.start_at, reverse=True)
    return _respond("recorridos", DRIVE_COLUMNS, rows, format)


@router.get("/stops", response_model=list[StopRow])
def stops_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    now = datetime.now(UTC)
    trucks = _scoped_trucks(db, current_user, truck_id)
    _check_point_limits(db, current_user, trucks, period)
    limits = _thresholds(db, trucks)
    rows: list[StopRow] = []
    for truck in trucks:
        rows += _stop_rows(
            truck, _load_points(db, current_user, truck, period), limits[truck.id], period, now
        )
    rows.sort(key=lambda r: r.start_at, reverse=True)
    return _respond("detenciones", STOP_COLUMNS, rows, format)


@router.get("/speeding", response_model=list[SpeedingRow])
def speeding_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    now = datetime.now(UTC)
    trucks = _scoped_trucks(db, current_user, truck_id)
    _check_point_limits(db, current_user, trucks, period)
    limits = _thresholds(db, trucks)
    rows: list[SpeedingRow] = []
    for truck in trucks:
        rows += _speeding_rows(
            truck,
            _load_points(db, current_user, truck, period),
            limits[truck.id].speed_limit_kmh,
            period,
            now,
        )
    rows.sort(key=lambda r: r.start_at, reverse=True)
    return _respond("excesos", SPEEDING_COLUMNS, rows, format)


def _summary_row(
    truck: models.Truck, pts: list[_Point], th: Thresholds, period: Period, now: datetime
) -> SummaryRow:
    drives, stops = _segments(pts, th)
    distance = sum(d.distance_m for d in drives)
    moving = sum((d.duration for d in drives), timedelta())
    return SummaryRow(
        truck_id=truck.id,
        plate=truck.plate,
        points=len(pts),
        first_at=pts[0].at if pts else None,
        last_at=pts[-1].at if pts else None,
        distance_m=round(distance, 1),
        avg_speed_kmh=_kmh(distance, moving),
        max_speed_kmh=max((p.speed for p in pts), default=0.0),
        moving_s=_seconds(moving),
        stopped_s=_seconds(sum((s.duration for s in stops), timedelta())),
        no_data_s=_seconds(_no_data(pts, period, now, th)),
        drives=len(drives),
        stops=len(stops),
        speeding=len(_speeding(pts, th.speed_limit_kmh)),
    )


@router.get("/summary", response_model=list[SummaryRow])
def summary_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    trucks = _scoped_trucks(db, current_user, truck_id)
    _check_point_limits(db, current_user, trucks, period)
    limits = _thresholds(db, trucks)
    now = datetime.now(UTC)
    rows = [
        _summary_row(
            truck, _load_points(db, current_user, truck, period), limits[truck.id], period, now
        )
        for truck in trucks
    ]
    return _respond("resumen", SUMMARY_COLUMNS, rows, format)


# --- Registros de ingesta ---------------------------------------------------

LOG_COLUMNS: list[Column] = [
    ("Fecha ({tz})", "at", "dt"),
    ("Equipo", "device", "text"),
    ("Patente", "plate", "text"),
    ("Resultado", "result", "result"),
    ("Motivo", "reason", "reason"),
]
# El mensaje crudo del equipo es diagnóstico de IterTrack, no del cliente.
RAW_LOG_COLUMN: Column = ("Datos", "data", "text")


def _sees_raw_data(user: models.User) -> bool:
    return bool(user.role == ROLE_PLATFORM_ADMIN)


def _clip(text: str) -> str:
    return text if len(text) <= MAX_DATA_CHARS else text[:MAX_DATA_CHARS] + "…"


def _log_rows(
    db: Session, user: models.User, truck_id: int | None, period: Period, cap: int
) -> list[LogRow]:
    accepted_q = (
        db.query(models.IngestedPoint, models.Device, models.Truck)
        .join(models.Device, models.Device.id == models.IngestedPoint.device_id)
        .join(models.Truck, models.Truck.id == models.IngestedPoint.truck_id)
        .filter(
            models.IngestedPoint.received_at >= period.start,
            models.IngestedPoint.received_at <= period.end,
        )
    )
    rejected_q = (
        db.query(models.RejectedIngestPoint, models.Device, models.Truck)
        .join(models.Device, models.Device.id == models.RejectedIngestPoint.device_id)
        .outerjoin(
            models.DeviceAssignment,
            models.DeviceAssignment.id == models.RejectedIngestPoint.assignment_id,
        )
        .outerjoin(models.Truck, models.Truck.id == models.DeviceAssignment.truck_id)
        .filter(
            models.RejectedIngestPoint.rejected_at >= period.start,
            models.RejectedIngestPoint.rejected_at <= period.end,
        )
    )
    if user.role != ROLE_PLATFORM_ADMIN:
        accepted_q = accepted_q.filter(models.Device.organization_id == user.organization_id)
        rejected_q = rejected_q.filter(models.Device.organization_id == user.organization_id)
        since = models.Device.organization_since
        accepted_q = accepted_q.filter(
            or_(since.is_(None), models.IngestedPoint.recorded_at >= since)
        )
        rejected_q = rejected_q.filter(
            or_(since.is_(None), models.RejectedIngestPoint.rejected_at >= since)
        )
    if truck_id is not None:
        accepted_q = accepted_q.filter(models.IngestedPoint.truck_id == truck_id)
        rejected_q = rejected_q.filter(models.DeviceAssignment.truck_id == truck_id)

    raw = _sees_raw_data(user)
    rows: list[LogRow] = []
    for point, device, truck in (
        accepted_q.order_by(models.IngestedPoint.received_at.desc())
        .limit(cap + 1)
        .all()
    ):
        data = json.dumps(
            {
                "batch_id": point.batch_id,
                "sequence": point.sequence,
                "lat": point.lat,
                "long": point.long,
                "speed": point.speed,
                "heading": point.heading,
                "recorded_at": _utc(point.recorded_at).isoformat(),
            },
            separators=(",", ":"),
        )
        rows.append(
            LogRow(
                at=_utc(point.received_at),
                device=device.identifier,
                plate=truck.plate,
                result="accepted",
                reason=None,
                **({"data": data} if raw else {}),
            )
        )
    for rejected, device, truck in (
        rejected_q.order_by(models.RejectedIngestPoint.rejected_at.desc())
        .limit(cap + 1)
        .all()
    ):
        rows.append(
            LogRow(
                at=_utc(rejected.rejected_at),
                device=device.identifier,
                plate=truck.plate if truck else None,
                result="rejected",
                reason=rejected.reason,
                **({"data": _clip(rejected.raw_payload)} if raw else {}),
            )
        )
    rows.sort(key=lambda r: r.at, reverse=True)
    return rows


@router.get("/logs", response_model=LogsReport, response_model_exclude_unset=True)
def logs_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    if truck_id is not None:
        _scoped_trucks(db, current_user, truck_id)  # 404 si el camión es ajeno
    cap = CSV_MAX_ROWS if format == "csv" else MAX_ROWS
    rows = _log_rows(db, current_user, truck_id, period, cap)
    items = rows[:cap]
    if format == "csv":
        columns = [*LOG_COLUMNS, RAW_LOG_COLUMN] if _sees_raw_data(current_user) else LOG_COLUMNS
        return _csv_response(
            "registros", columns, [i.model_dump() for i in items], len(rows) > cap
        )
    return LogsReport(items=items, truncated=len(rows) > cap)


