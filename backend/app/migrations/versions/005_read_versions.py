"""Transactional cache versions shared by the API and workers."""

import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"
branch_labels = depends_on = None


def upgrade():
    for name in ("revision", "materials_revision"):
        op.add_column(
            "courses",
            sa.Column(name, sa.BigInteger(), nullable=False, server_default="0"),
        )


def downgrade():
    op.drop_column("courses", "materials_revision")
    op.drop_column("courses", "revision")
