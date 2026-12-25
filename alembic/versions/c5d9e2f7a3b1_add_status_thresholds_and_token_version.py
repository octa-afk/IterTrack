"""add status thresholds to organizations and token_version to users

Revision ID: c5d9e2f7a3b1
Revises: b4c8d1e6f2a9
Create Date: 2026-12-16 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "c5d9e2f7a3b1"
down_revision: Union[str, Sequence[str], None] = "b4c8d1e6f2a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch:
        batch.add_column(
            sa.Column("stale_after_min", sa.Integer(), nullable=False, server_default="10")
        )
        batch.add_column(
            sa.Column("idle_below_kmh", sa.Integer(), nullable=False, server_default="3")
        )
        batch.create_check_constraint(
            "ck_organizations_stale_after", "stale_after_min BETWEEN 2 AND 120"
        )
        batch.create_check_constraint(
            "ck_organizations_idle_below", "idle_below_kmh BETWEEN 1 AND 20"
        )
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("token_version")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_constraint("ck_organizations_idle_below", type_="check")
        batch.drop_constraint("ck_organizations_stale_after", type_="check")
        batch.drop_column("idle_below_kmh")
        batch.drop_column("stale_after_min")
