"""agregar geocercas

Revision ID: e3b7d9a1c5f2
Revises: c6e1a8f4b2d9
Create Date: 2026-12-29

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "e3b7d9a1c5f2"
down_revision: Union[str, Sequence[str], None] = "c6e1a8f4b2d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "geofences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("radius_m", sa.Integer(), nullable=False),
        sa.Column("alert_on_exit", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("alert_on_enter", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("alert_from", sa.Time(), nullable=True),
        sa.Column("alert_to", sa.Time(), nullable=True),
        sa.Column("all_trucks", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("radius_m BETWEEN 150 AND 5000", name="ck_geofences_radius"),
        sa.CheckConstraint(
            "(alert_from IS NULL) = (alert_to IS NULL)", name="ck_geofences_schedule"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "name", name="uq_geofences_org_name"),
    )
    op.create_index("ix_geofences_organization_id", "geofences", ["organization_id"])

    op.create_table(
        "geofence_trucks",
        sa.Column("geofence_id", sa.Integer(), nullable=False),
        sa.Column("truck_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["geofence_id"], ["geofences.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["truck_id"], ["trucks.id"]),
        sa.PrimaryKeyConstraint("geofence_id", "truck_id"),
    )
    op.create_index("ix_geofence_trucks_truck_id", "geofence_trucks", ["truck_id"])

    op.create_table(
        "geofence_states",
        sa.Column("geofence_id", sa.Integer(), nullable=False),
        sa.Column("truck_id", sa.Integer(), nullable=False),
        sa.Column("inside", sa.Boolean(), nullable=True),
        sa.Column("last_recorded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_lat", sa.Float(), nullable=True),
        sa.Column("pending_lng", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["geofence_id"], ["geofences.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["truck_id"], ["trucks.id"]),
        sa.PrimaryKeyConstraint("geofence_id", "truck_id"),
    )
    op.create_index("ix_geofence_states_truck_id", "geofence_states", ["truck_id"])

    op.create_table(
        "geofence_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("geofence_id", sa.Integer(), nullable=True),
        sa.Column("truck_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("is_alert", sa.Boolean(), nullable=False),
        sa.Column("geofence_name", sa.String(length=120), nullable=False),
        sa.Column("geofence_lat", sa.Float(), nullable=False),
        sa.Column("geofence_lng", sa.Float(), nullable=False),
        sa.Column("geofence_radius_m", sa.Integer(), nullable=False),
        sa.Column("geofence_alert_from", sa.Time(), nullable=True),
        sa.Column("geofence_alert_to", sa.Time(), nullable=True),
        sa.CheckConstraint("kind IN ('enter','exit')", name="ck_geofence_events_kind"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        sa.ForeignKeyConstraint(["geofence_id"], ["geofences.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["truck_id"], ["trucks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_geofence_events_geofence_id", "geofence_events", ["geofence_id"])
    op.create_index("ix_geofence_events_truck_id", "geofence_events", ["truck_id"])
    op.create_index(
        "ix_geofence_events_org_occurred",
        "geofence_events",
        ["organization_id", sa.text("occurred_at DESC"), sa.text("id DESC")],
    )


def downgrade() -> None:
    op.drop_table("geofence_events")
    op.drop_table("geofence_states")
    op.drop_table("geofence_trucks")
    op.drop_table("geofences")
