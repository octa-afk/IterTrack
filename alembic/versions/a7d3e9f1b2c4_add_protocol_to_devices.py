"""add protocol to devices

Revision ID: a7d3e9f1b2c4
Revises: c1a4b7d2e903
Create Date: 2026-12-11 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a7d3e9f1b2c4"
down_revision: Union[str, Sequence[str], None] = "c1a4b7d2e903"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("devices") as batch:
        batch.add_column(
            sa.Column("protocol", sa.String(length=16), nullable=False, server_default="http")
        )
        batch.create_check_constraint(
            "ck_devices_protocol", "protocol IN ('http', 'teltonika')"
        )


def downgrade() -> None:
    with op.batch_alter_table("devices") as batch:
        batch.drop_constraint("ck_devices_protocol", type_="check")
        batch.drop_column("protocol")
