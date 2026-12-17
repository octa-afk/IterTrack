"""Administrative organization, invitation and member management.

Two administrator scopes exist and they are not interchangeable:

- ``platform_admin`` creates organizations and may read any invitation code so it
  can hand it to the customer during onboarding.
- ``org_admin`` manages only its own organization. Rotation and revocation never
  cross that boundary, and another organization's id is reported as not found so
  its existence is not leaked.
"""

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from source import models, schemas
from source.database.database import get_db
from source.models.user import ROLE_PLATFORM_ADMIN
from source.services.auth import (
    forbid_demo_account,
    get_current_user,
    require_org_admin,
    require_org_admin_or_platform,
    require_platform_admin,
)

router = APIRouter(prefix="/organizations", tags=["organizations"])


def _generate_code() -> str:
    # token_urlsafe(12) yields 16 characters, within String(20).
    return secrets.token_urlsafe(12)


def _expires_at(days: int | None) -> datetime | None:
    if days is None:
        return None
    return datetime.now(UTC) + timedelta(days=days)


def _get_organization(db: Session, organization_id: int) -> models.Organization:
    organization = db.get(models.Organization, organization_id)
    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Organización no encontrada"
        )
    return organization


def _ensure_scope(
    current_user: models.User, organization: models.Organization
) -> models.Organization:
    """Reject organizations outside the caller's scope without revealing them."""
    if current_user.role == ROLE_PLATFORM_ADMIN:
        return organization
    if organization.id != current_user.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Organización no encontrada"
        )
    return organization


@router.get("", response_model=list[schemas.OrganizationResponse])
def list_organizations(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin_or_platform),
):
    query = db.query(models.Organization).order_by(models.Organization.id)
    if current_user.role == ROLE_PLATFORM_ADMIN:
        return query.all()
    return query.filter(models.Organization.id == current_user.organization_id).all()


@router.post(
    "", response_model=schemas.OrganizationResponse, status_code=status.HTTP_201_CREATED
)
def create_organization(
    payload: schemas.OrganizationCreate,
    db: Session = Depends(get_db),
    _current_user: models.User = Depends(require_platform_admin),
):
    if db.query(models.Organization).filter(models.Organization.name == payload.name).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ya existe una organización con ese nombre",
        )
    organization = models.Organization(
        name=payload.name,
        invitation_code=_generate_code(),
        invitation_expires_at=_expires_at(payload.expires_in_days),
    )
    db.add(organization)
    db.commit()
    db.refresh(organization)
    return organization


@router.get("/{organization_id}/invitation", response_model=schemas.OrganizationResponse)
def read_invitation(
    organization_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin_or_platform),
):
    return _ensure_scope(current_user, _get_organization(db, organization_id))


@router.post(
    "/{organization_id}/invitation/rotate",
    response_model=schemas.OrganizationResponse,
)
def rotate_invitation(
    organization_id: int,
    payload: schemas.InvitationRotate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    organization = _ensure_scope(current_user, _get_organization(db, organization_id))
    organization.invitation_code = _generate_code()
    organization.invitation_revoked_at = None
    organization.invitation_expires_at = _expires_at(payload.expires_in_days)
    db.commit()
    db.refresh(organization)
    return organization


@router.delete("/{organization_id}/invitation", response_model=schemas.OrganizationResponse)
def revoke_invitation(
    organization_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    organization = _ensure_scope(current_user, _get_organization(db, organization_id))
    organization.invitation_revoked_at = datetime.now(UTC)
    db.commit()
    db.refresh(organization)
    return organization


@router.get("/{organization_id}/settings", response_model=schemas.OrganizationSettings)
def read_settings(
    organization_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Ajustes que usa toda la organización: los lee cualquiera de sus integrantes."""
    return _ensure_scope(current_user, _get_organization(db, organization_id))


@router.patch("/{organization_id}/settings", response_model=schemas.OrganizationSettings)
def update_settings(
    organization_id: int,
    changes: schemas.OrganizationSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    organization = _ensure_scope(current_user, _get_organization(db, organization_id))
    for field, value in changes.model_dump(exclude_unset=True).items():
        setattr(organization, field, value)
    db.commit()
    db.refresh(organization)
    return organization


@router.get("/{organization_id}/members", response_model=list[schemas.MemberResponse])
def list_members(
    organization_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    organization = _ensure_scope(current_user, _get_organization(db, organization_id))
    return (
        db.query(models.User)
        .filter(
            models.User.organization_id == organization.id,
            models.User.role != ROLE_PLATFORM_ADMIN,
        )
        .order_by(models.User.id)
        .all()
    )


@router.patch(
    "/{organization_id}/members/{user_id}", response_model=schemas.MemberResponse
)
def update_member(
    organization_id: int,
    user_id: int,
    changes: schemas.MemberUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_org_admin),
):
    organization = _ensure_scope(current_user, _get_organization(db, organization_id))
    member = db.get(models.User, user_id)
    # Las cuentas de plataforma no son integrantes: se informan como inexistentes.
    if (
        member is None
        or member.organization_id != organization.id
        or member.role == ROLE_PLATFORM_ADMIN
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado"
        )
    # Quien llama es un org_admin habilitado y no puede tocarse a sí mismo, así
    # que la organización nunca queda sin administrador.
    if member.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No podés modificar tu propia cuenta",
        )
    forbid_demo_account(member)
    for field, value in changes.model_dump(exclude_unset=True).items():
        setattr(member, field, value)
    db.commit()
    db.refresh(member)
    return member
