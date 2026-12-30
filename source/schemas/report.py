from datetime import datetime

from pydantic import BaseModel


class PositionRow(BaseModel):
    id: int
    truck_id: int
    plate: str
    recorded_at: datetime
    lat: float
    long: float
    speed: float
    heading: float


class PositionsReport(BaseModel):
    items: list[PositionRow]
    # Hay más filas que el tope: se muestran las más recientes.
    truncated: bool


class DriveRow(BaseModel):
    """Un tramo en movimiento de un camión."""

    truck_id: int
    plate: str
    start_at: datetime
    end_at: datetime
    duration_s: int
    distance_m: float
    avg_speed_kmh: float
    max_speed_kmh: float
    start_lat: float
    start_long: float
    end_lat: float
    end_long: float
    # Después el equipo dejó de reportar: no se sabe si el camión paró o siguió.
    ended_no_data: bool


class StopRow(BaseModel):
    """Un tramo detenido de un camión."""

    truck_id: int
    plate: str
    start_at: datetime
    end_at: datetime
    duration_s: int
    lat: float
    long: float
    # No terminó: `end_at` y `duration_s` llegan hasta el último reporte.
    ongoing: bool


class SpeedingRow(BaseModel):
    """Un exceso de velocidad de un camión."""

    truck_id: int
    plate: str
    start_at: datetime
    end_at: datetime
    duration_s: int
    max_speed_kmh: float
    limit_kmh: int
    # Dónde y cuándo se midió la velocidad máxima del exceso.
    lat: float
    long: float
    peak_at: datetime
    # Igual que en `StopRow`.
    ongoing: bool


class SummaryRow(BaseModel):
    truck_id: int
    plate: str
    points: int
    first_at: datetime | None
    last_at: datetime | None
    distance_m: float
    avg_speed_kmh: float
    max_speed_kmh: float
    moving_s: int
    stopped_s: int
    # Sin reportes: no se sabe si el camión andaba o estaba detenido.
    no_data_s: int
    drives: int
    stops: int
    speeding: int


class LogRow(BaseModel):
    """Un punto que llegó por la ingesta, aceptado o rechazado."""

    at: datetime
    device: str
    plate: str | None
    result: str  # "accepted" | "rejected"
    reason: str | None
    # Mensaje crudo del equipo: sólo para `platform_admin`. Para el resto no se
    # completa y la clave no viaja en la respuesta.
    data: str | None = None


class LogsReport(BaseModel):
    items: list[LogRow]
    truncated: bool
