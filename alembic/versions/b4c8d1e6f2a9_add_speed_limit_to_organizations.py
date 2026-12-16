"""add speed limit to organizations

Revision ID: b4c8d1e6f2a9
Revises: a7d3e9f1b2c4
Create Date: 2026-12-16 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b4c8d1e6f2a9"
down_revision: Union[str, Sequence[str], None] = "a7d3e9f1b2c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch:
        batch.add_column(
            sa.Column("speed_limit_kmh", sa.Integer(), nullable=False, server_default="90")
        )
        batch.create_check_constraint(
            "ck_organizations_speed_limit", "speed_limit_kmh BETWEEN 20 AND 160"
        )


def downgrade() -> None:
    with op.batch_alter_table("organizations") as batch:
        batch.drop_constraint("ck_organizations_speed_limit", type_="check")
        batch.drop_column("speed_limit_kmh")
