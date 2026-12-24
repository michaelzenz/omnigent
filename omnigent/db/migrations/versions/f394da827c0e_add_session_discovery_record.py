"""Store a bounded search record on each session."""

import sqlalchemy as sa
from alembic import op

revision = "f394da827c0e"
down_revision = "4ba762d9ce13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = "omnigent_conversation_metadata"
    if not any(c["name"] == "discovery_record" for c in sa.inspect(op.get_bind()).get_columns(table)):
        op.add_column(table, sa.Column("discovery_record", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("omnigent_conversation_metadata") as batch:
        batch.drop_column("discovery_record")
