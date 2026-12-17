"""Reportes de flota: posiciones, recorridos, detenciones, resumen y registros.

Todo se deriva de lo que la ingesta ya guarda (`tracking_points`,
`ingested_points` y `rejected_ingest_points`); no hay tablas nuevas. Los
recorridos y las detenciones se calculan al pedirlos, a partir de la velocidad
que informó el equipo.

Alcance igual al del resto de las lecturas: cada organización ve sus camiones y
`platform_admin` ve todos. Un camión ajeno responde `404`, como en `/trucks`.
"""

import csv
import io
import json
import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any, Literal, NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from source import models
from source.database.database import get_db
from source.models.user import ROLE_PLATFORM_ADMIN
from source.schemas.report import (
    DriveRow,
    LogRow,
    LogsReport,
    PositionRow,
    PositionsReport,
    StopRow,
    SummaryRow,
)
from source.services.auth import get_current_user
from source.services.tracking import IDLE_BELOW_KMH, STALE_AFTER

router = APIRouter(prefix="/reports", tags=["reports"])

DEFAULT_RANGE = timedelta(hours=24)
MAX_RANGE = timedelta(days=31)
# Filas que devuelve un listado, y puntos que se cargan para calcular tramos.
MAX_ROWS = 5000
MAX_POINTS = 50_000
# Un alto más corto que esto es un semáforo, no una detención: se absorbe en el
# recorrido. Un tramo en movimiento de menos de `MIN_DRIVE_M` es ruido de GPS.
MIN_STOP = timedelta(minutes=2)
MIN_DRIVE_M = 100.0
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
    end = _utc(to) if to else datetime.now(UTC)
    start = _utc(from_) if from_ else end - DEFAULT_RANGE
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


# --- CSV --------------------------------------------------------------------

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value: object) -> object:
    """Una celda de texto que empieza con `=`, `+`, `-` o `@` la ejecuta Excel."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _csv_response(
    name: str,
    columns: Sequence[tuple[str, str]],
    rows: Sequence[dict[str, Any]],
) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([header for header, _ in columns])
    for row in rows:
        writer.writerow([_safe_cell(row[key]) for _, key in columns])
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Response(
        content="﻿" + buffer.getvalue(),  # BOM: Excel abre bien los acentos
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.csv"'},
    )


# --- Posiciones -------------------------------------------------------------

POSITION_COLUMNS = [
    ("Fecha", "recorded_at"),
    ("Patente", "plate"),
    ("Latitud", "lat"),
    ("Longitud", "long"),
    ("Velocidad (km/h)", "speed"),
    ("Rumbo (°)", "heading"),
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
    rows = (
        db.query(models.TrackingPoint)
        .filter(
            models.TrackingPoint.truck_id.in_(plates),
            models.TrackingPoint.recorded_at >= period.start,
            models.TrackingPoint.recorded_at <= period.end,
        )
        .order_by(models.TrackingPoint.recorded_at.desc(), models.TrackingPoint.id.desc())
        .limit(MAX_ROWS + 1)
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
        for p in rows[:MAX_ROWS]
    ]
    report = PositionsReport(items=items, truncated=len(rows) > MAX_ROWS)
    if format == "csv":
        return _csv_response(
            "posiciones", POSITION_COLUMNS, [i.model_dump(mode="json") for i in items]
        )
    return report


# --- Recorridos y detenciones ----------------------------------------------


@dataclass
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


def _split_runs(points: list[_Point]) -> list[_Run]:
    """Agrupa puntos consecutivos con el mismo estado (movimiento o detenido)."""
    runs: list[_Run] = []
    for point in points:
        moving = point.speed >= IDLE_BELOW_KMH
        last = runs[-1] if runs else None
        gap = last is not None and point.at - last.points[-1].at > STALE_AFTER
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


def _segments(points: list[_Point]) -> tuple[list[_Run], list[_Run]]:
    runs = _absorb_short_stops(_split_runs(points))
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


def _load_points(
    db: Session, trucks: list[models.Truck], period: Period
) -> dict[int, list[_Point]]:
    rows = (
        db.query(models.TrackingPoint)
        .filter(
            models.TrackingPoint.truck_id.in_([t.id for t in trucks]),
            models.TrackingPoint.recorded_at >= period.start,
            models.TrackingPoint.recorded_at <= period.end,
        )
        .order_by(
            models.TrackingPoint.truck_id,
            models.TrackingPoint.recorded_at,
            models.TrackingPoint.id,
        )
        .limit(MAX_POINTS + 1)
        .all()
    )
    if len(rows) > MAX_POINTS:
        raise HTTPException(
            status_code=422,
            detail="El rango tiene demasiados puntos: elegí un camión o acotá las fechas",
        )
    by_truck: dict[int, list[_Point]] = defaultdict(list)
    for r in rows:
        by_truck[r.truck_id].append(_Point(_utc(r.recorded_at), r.lat, r.long, r.speed))
    return by_truck


def _seconds(delta: timedelta) -> int:
    return int(delta.total_seconds())


def _kmh(distance_m: float, duration: timedelta) -> float:
    seconds = duration.total_seconds()
    return round(distance_m / seconds * 3.6, 1) if seconds > 0 else 0.0


def _drive_row(truck: models.Truck, run: _Run) -> DriveRow:
    first, last = run.points[0], run.points[-1]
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
    )


DRIVE_COLUMNS = [
    ("Patente", "plate"),
    ("Inicio", "start_at"),
    ("Fin", "end_at"),
    ("Duración (s)", "duration_s"),
    ("Distancia (m)", "distance_m"),
    ("Velocidad media (km/h)", "avg_speed_kmh"),
    ("Velocidad máxima (km/h)", "max_speed_kmh"),
    ("Latitud inicial", "start_lat"),
    ("Longitud inicial", "start_long"),
    ("Latitud final", "end_lat"),
    ("Longitud final", "end_long"),
]

STOP_COLUMNS = [
    ("Patente", "plate"),
    ("Inicio", "start_at"),
    ("Fin", "end_at"),
    ("Duración (s)", "duration_s"),
    ("Latitud", "lat"),
    ("Longitud", "long"),
]

SUMMARY_COLUMNS = [
    ("Patente", "plate"),
    ("Puntos", "points"),
    ("Primer punto", "first_at"),
    ("Último punto", "last_at"),
    ("Distancia (m)", "distance_m"),
    ("Velocidad media (km/h)", "avg_speed_kmh"),
    ("Velocidad máxima (km/h)", "max_speed_kmh"),
    ("En movimiento (s)", "moving_s"),
    ("Detenido (s)", "stopped_s"),
    ("Recorridos", "drives"),
    ("Detenciones", "stops"),
]


def _respond(
    name: str,
    columns: Sequence[tuple[str, str]],
    rows: Sequence[Any],
    format: Format,
) -> Any:
    if format == "csv":
        return _csv_response(name, columns, [r.model_dump(mode="json") for r in rows])
    return rows


@router.get("/drives", response_model=list[DriveRow])
def drives_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    trucks = _scoped_trucks(db, current_user, truck_id)
    points = _load_points(db, trucks, period)
    rows = [
        _drive_row(truck, run)
        for truck in trucks
        for run in _segments(points.get(truck.id, []))[0]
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
    trucks = _scoped_trucks(db, current_user, truck_id)
    points = _load_points(db, trucks, period)
    rows = [
        StopRow(
            truck_id=truck.id,
            plate=truck.plate,
            start_at=run.points[0].at,
            end_at=run.points[-1].at,
            duration_s=_seconds(run.duration),
            lat=run.points[0].lat,
            long=run.points[0].long,
        )
        for truck in trucks
        for run in _segments(points.get(truck.id, []))[1]
    ]
    rows.sort(key=lambda r: r.start_at, reverse=True)
    return _respond("detenciones", STOP_COLUMNS, rows, format)


@router.get("/summary", response_model=list[SummaryRow])
def summary_report(
    truck_id: int | None = Query(None),
    format: Format = "json",
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> Any:
    trucks = _scoped_trucks(db, current_user, truck_id)
    points = _load_points(db, trucks, period)
    rows: list[SummaryRow] = []
    for truck in trucks:
        pts = points.get(truck.id, [])
        drives, stops = _segments(pts)
        distance = sum(d.distance_m for d in drives)
        moving = sum((d.duration for d in drives), timedelta())
        rows.append(
            SummaryRow(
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
                drives=len(drives),
                stops=len(stops),
            )
        )
    return _respond("resumen", SUMMARY_COLUMNS, rows, format)


# --- Registros de ingesta ---------------------------------------------------

LOG_COLUMNS = [
    ("Fecha", "at"),
    ("Equipo", "device"),
    ("Patente", "plate"),
    ("Resultado", "result"),
    ("Motivo", "reason"),
]
# El mensaje crudo del equipo es diagnóstico de IterTrack, no del cliente.
RAW_LOG_COLUMN = ("Datos", "data")


def _sees_raw_data(user: models.User) -> bool:
    return bool(user.role == ROLE_PLATFORM_ADMIN)


def _clip(text: str) -> str:
    return text if len(text) <= MAX_DATA_CHARS else text[:MAX_DATA_CHARS] + "…"


def _log_rows(
    db: Session, user: models.User, truck_id: int | None, period: Period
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
    if truck_id is not None:
        accepted_q = accepted_q.filter(models.IngestedPoint.truck_id == truck_id)
        rejected_q = rejected_q.filter(models.DeviceAssignment.truck_id == truck_id)

    raw = _sees_raw_data(user)
    rows: list[LogRow] = []
    for point, device, truck in (
        accepted_q.order_by(models.IngestedPoint.received_at.desc())
        .limit(MAX_ROWS + 1)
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
        .limit(MAX_ROWS + 1)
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
    rows = _log_rows(db, current_user, truck_id, period)
    items = rows[:MAX_ROWS]
    if format == "csv":
        columns = [*LOG_COLUMNS, RAW_LOG_COLUMN] if _sees_raw_data(current_user) else LOG_COLUMNS
        return _csv_response("registros", columns, [i.model_dump(mode="json") for i in items])
    return LogsReport(items=items, truncated=len(rows) > MAX_ROWS)


