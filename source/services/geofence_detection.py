"""Entradas y salidas de geocercas a partir de la telemetría.

Cada punto aceptado por la ingesta se compara con las zonas del camión. Un cambio
de lado se confirma recién con dos puntos seguidos, y para salir hay que superar
el radio más un margen: así ni un salto del GPS ni un camión estacionado cerca del
borde generan avisos falsos.
"""

import logging
from datetime import UTC, datetime, time

from sqlalchemy import or_, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from source.models.geofence import Geofence, GeofenceEvent, GeofenceState, GeofenceTruck
from source.models.truck import Truck
from source.services.reports import _report_tz, _utc
from source.services.trip_progress import distance_m

logger = logging.getLogger(__name__)

EXIT_MARGIN_M = 50


def in_schedule(moment: datetime, start: time | None, end: time | None) -> bool:
    """Si la hora local de `moment` cae en [start, end). Sin horario, siempre."""
    if start is None or end is None:
        return True
    local = _utc(moment).astimezone(_report_tz()).time()
    if start < end:
        return start <= local < end
    return local >= start or local < end  # cruza la medianoche


def _geofences_for(db: Session, truck: Truck) -> list[Geofence]:
    selected = select(GeofenceTruck.geofence_id).where(GeofenceTruck.truck_id == truck.id)
    return (
        db.query(Geofence)
        .filter(
            Geofence.organization_id == truck.organization_id,
            Geofence.enabled.is_(True),
            or_(Geofence.all_trucks.is_(True), Geofence.id.in_(selected)),
        )
        .order_by(Geofence.id)
        .all()
    )


def _locked_state(db: Session, geofence_id: int, truck_id: int) -> GeofenceState | None:
    """El estado del camión en la zona, bloqueado hasta el commit del llamador.

    Sin el bloqueo, dos lotes simultáneos confirmarían la misma salida. El alta usa
    `ON CONFLICT DO NOTHING` por lo mismo: los dos pueden ser los primeros.
    """

    def read() -> GeofenceState | None:
        return (
            db.query(GeofenceState)
            .filter_by(geofence_id=geofence_id, truck_id=truck_id)
            .with_for_update()
            .populate_existing()
            .first()
        )

    state = read()
    if state is None:
        dialect = postgresql if db.get_bind().dialect.name == "postgresql" else sqlite
        db.execute(
            dialect.insert(GeofenceState)
            .values(geofence_id=geofence_id, truck_id=truck_id)
            .on_conflict_do_nothing()
        )
        state = read()
    return state


def _evaluate(
    db: Session, geofence: Geofence, truck: Truck, lat: float, lng: float, measured_at: datetime
) -> None:
    state = _locked_state(db, geofence.id, truck.id)
    if state is None:
        return  # la zona cambió justo ahora: el próximo punto arranca de cero
    # Un punto atrasado queda en el historial, pero no puede mover el estado hacia atrás.
    if state.last_recorded_at is not None and measured_at <= _utc(state.last_recorded_at):
        return
    state.last_recorded_at = measured_at

    distance = distance_m(lat, lng, geofence.lat, geofence.lng)
    if state.inside is None:
        state.inside = distance <= geofence.radius_m
        return
    if distance <= geofence.radius_m:
        inside = True
    elif distance > geofence.radius_m + EXIT_MARGIN_M:
        inside = False
    else:
        inside = state.inside

    if inside == state.inside:
        state.pending_since = state.pending_lat = state.pending_lng = None
        return
    if state.pending_since is None or state.pending_lat is None or state.pending_lng is None:
        state.pending_since, state.pending_lat, state.pending_lng = measured_at, lat, lng
        return

    occurred_at = _utc(state.pending_since)
    wanted = geofence.alert_on_enter if inside else geofence.alert_on_exit
    event = GeofenceEvent(
        organization_id=geofence.organization_id,
        geofence_id=geofence.id,
        truck_id=truck.id,
        kind="enter" if inside else "exit",
        occurred_at=occurred_at,
        detected_at=datetime.now(UTC),
        lat=state.pending_lat,
        lng=state.pending_lng,
        is_alert=wanted and in_schedule(occurred_at, geofence.alert_from, geofence.alert_to),
        geofence_name=geofence.name,
        geofence_lat=geofence.lat,
        geofence_lng=geofence.lng,
        geofence_radius_m=geofence.radius_m,
        geofence_alert_from=geofence.alert_from,
        geofence_alert_to=geofence.alert_to,
    )
    db.add(event)
    state.inside = inside
    state.pending_since = state.pending_lat = state.pending_lng = None


def track_geofences(
    db: Session, *, truck: Truck, lat: float, lng: float, measured_at: datetime
) -> None:
    """Evalúa un punto ya aceptado. No hace commit: la transacción es del llamador.

    Corre en su propio savepoint: un error acá no puede hacer perder el punto GPS.
    """
    try:
        with db.begin_nested():
            # Lo medido antes de una transferencia es de la empresa anterior.
            since = truck.organization_since
            if since is not None and measured_at < _utc(since):
                return
            for geofence in _geofences_for(db, truck):
                _evaluate(db, geofence, truck, lat, lng, measured_at)
    except Exception:
        logger.exception("No se pudieron evaluar las geocercas de un punto")
