"""Drop the host and the workspace of GlobalHub managers.

Revision ID: eb6698991aa2
Revises: 4c9f74887397

All GlobalHub roles run on the owner's GlobalHub host and workspace, so a
manager no longer keeps a host or a workspace of its own. Batch mode keeps the
change working on SQLite.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from omnigent.db.db_models import Uuid16

revision: str = "eb6698991aa2"
down_revision: str | None = "4c9f74887397"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("managers") as batch_op:
        batch_op.drop_column("workspace")
        batch_op.drop_column("host_id")


def downgrade() -> None:
    with op.batch_alter_table("managers") as batch_op:
        batch_op.add_column(sa.Column("host_id", Uuid16(), nullable=True))
        batch_op.add_column(sa.Column("workspace", sa.Text(), nullable=True))
