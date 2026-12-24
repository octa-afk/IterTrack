"""add organization_since to trucks and devices

Revision ID: d8f1b3a6c2e4
Revises: c5d9e2f7a3b1
Create Date: 2026-12-22 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d8f1b3a6c2e4"
down_revision: Union[str, Sequence[str], None] = "c5d9e2f7a3b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("trucks", "devices"):
        op.add_column(
            table, sa.Column("organization_since", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    for table in ("devices", "trucks"):
        op.drop_column(table, "organization_since")
