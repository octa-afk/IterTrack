"""add the linked google account to users

Revision ID: c6e1a8f4b2d9
Revises: a9e4c7b2d5f8
Create Date: 2026-12-25

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c6e1a8f4b2d9"
down_revision: Union[str, Sequence[str], None] = "a9e4c7b2d5f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("google_email", sa.String(length=320), nullable=True))
    # Índice único y no una restricción: SQLite no agrega restricciones a una tabla existente.
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_google_sub", table_name="users")
    op.drop_column("users", "google_email")
    op.drop_column("users", "google_sub")
