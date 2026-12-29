"""Geocercas: administración de las zonas y consulta de entradas y salidas.

La detección vive en `geofence_detection.py` y corre con cada punto de la ingesta.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from source import models, schemas
from source.database.database import get_db
from source.services.auth import get_current_user, require_org_admin
from source.services.reports import Period, _utc, get_period

router = APIRouter(prefix="/geofences", tags=["geofences"])

DUPLICATED_NAME = "Ya existe una geocerca con ese nombre"


def _get_or_404(db: Session, geofence_id: int, user: models.User) -> models.Geofence:
    geofence = (
        db.query(models.Geofence)
        .filter(
            models.Geofence.id == geofence_id,
            models.Geofence.organization_id == user.organization_id,
        )
        .first()
    )
    if geofence is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Geocerca no encontrada"
        )
    return geofence


def _check_trucks(db: Session, truck_ids: list[int], user: models.User) -> None:
    own = (
        db.query(models.Truck.id)
        .filter(
            models.Truck.id.in_(truck_ids),
            models.Truck.organization_id == user.organization_id,
        )
        .count()
    )
    if own != len(truck_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="camión no encontrado"
        )


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=DUPLICATED_NAME
        ) from None


@router.get("", response_model=list[schemas.GeofenceResponse])
def list_geofences(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    return (
        db.query(models.Geofence)
        .filter(models.Geofence.organization_id == current_user.organization_id)
        .order_by(models.Geofence.name)
        .all()
    )


@router.post(
    "", response_model=schemas.GeofenceResponse, status_code=status.HTTP_201_CREATED
)
def create_geofence(
    payload: schemas.GeofenceCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    truck_ids = payload.truck_ids
    if truck_ids is not None:
        _check_trucks(db, truck_ids, current_user)
    geofence = models.Geofence(
        organization_id=current_user.organization_id,
        all_trucks=truck_ids is None,
        selected=[models.GeofenceTruck(truck_id=truck_id) for truck_id in truck_ids or []],
        **payload.model_dump(exclude={"truck_ids"}),
    )
    db.add(geofence)
    _commit(db)
    db.refresh(geofence)
    return geofence


@router.patch("/{geofence_id}", response_model=schemas.GeofenceResponse)
def update_geofence(
    geofence_id: int,
    changes: schemas.GeofenceUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    geofence = _get_or_404(db, geofence_id, current_user)
    values = changes.model_dump(exclude_unset=True)
    selection_sent = "truck_ids" in values
    truck_ids: list[int] | None = values.pop("truck_ids", None)
    if truck_ids is not None:
        _check_trucks(db, truck_ids, current_user)

    # Los estados se borran antes de tocar la zona, en el mismo orden en que los
    # bloquea la ingesta: al revés, las dos transacciones se esperarían entre sí.
    states = db.query(models.GeofenceState).filter_by(geofence_id=geofence.id)
    moved = any(
        field in values and values[field] != getattr(geofence, field)
        for field in ("lat", "lng", "radius_m", "enabled")
    )
    if moved:
        states.delete(synchronize_session=False)
    elif truck_ids is not None:
        # Si después se vuelve a incluir un camión, tiene que arrancar de cero.
        states.filter(models.GeofenceState.truck_id.not_in(truck_ids)).delete(
            synchronize_session=False
        )

    for field, value in values.items():
        setattr(geofence, field, value)
    if selection_sent:
        geofence.all_trucks = truck_ids is None
        kept = {row.truck_id: row for row in geofence.selected}
        geofence.selected = [
            kept.get(truck_id) or models.GeofenceTruck(truck_id=truck_id)
            for truck_id in truck_ids or []
        ]
    _commit(db)
    db.refresh(geofence)
    return geofence


@router.delete("/{geofence_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_geofence(
    geofence_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    """Borra la zona. Sus eventos quedan, con los datos que tenía."""
    geofence = _get_or_404(db, geofence_id, current_user)
    db.query(models.GeofenceState).filter_by(geofence_id=geofence.id).delete(
        synchronize_session=False
    )
    db.delete(geofence)
    db.commit()


@router.get("/events", response_model=schemas.GeofenceEventPage)
def list_geofence_events(
    geofence_id: int | None = Query(None),
    truck_id: int | None = Query(None),
    only_alerts: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    period: Period = Depends(get_period),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Entradas y salidas del período según la hora medida, la más nueva primero."""
    event = models.GeofenceEvent
    query = db.query(event).filter(
        event.organization_id == current_user.organization_id,
        event.occurred_at >= period.start,
        event.occurred_at <= period.end,
    )
    if geofence_id is not None:
        query = query.filter(event.geofence_id == geofence_id)
    if truck_id is not None:
        query = query.filter(event.truck_id == truck_id)
    if only_alerts:
        query = query.filter(event.is_alert.is_(True))
    rows = (
        query.options(joinedload(event.truck))
        .order_by(event.occurred_at.desc(), event.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    items = [schemas.GeofenceEventResponse.model_validate(row) for row in rows]
    for item in items:
        # SQLite pierde la zona horaria; sin ella el navegador la lee como local.
        item.occurred_at = _utc(item.occurred_at)
        item.detected_at = _utc(item.detected_at)
    return schemas.GeofenceEventPage(total=query.count(), items=items)
