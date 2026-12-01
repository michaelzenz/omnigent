"""Rename the manual of GlobalHub watchers to instruction, and add their preset.

Revision ID: 4c9f74887397
Revises: d3be49cb4558

A watcher's manual is now packaged text, and the column keeps only the user's
instruction. The preset names the default watcher whose packaged "What to
watch" section a watcher runs. Batch mode keeps the changes working on SQLite.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4c9f74887397"
down_revision: str | None = "d3be49cb4558"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("watchers") as batch_op:
        batch_op.alter_column(
            "manual",
            new_column_name="instruction",
            existing_type=sa.Text(),
            existing_nullable=True,
        )
        batch_op.add_column(sa.Column("preset", sa.SmallInteger(), nullable=True))
        batch_op.create_check_constraint("ck_watchers_preset", "preset IN (1, 2, 3)")


def downgrade() -> None:
    with op.batch_alter_table("watchers") as batch_op:
        batch_op.drop_constraint("ck_watchers_preset", type_="check")
        batch_op.drop_column("preset")
        batch_op.alter_column(
            "instruction",
            new_column_name="manual",
            existing_type=sa.Text(),
            existing_nullable=True,
        )
