"""Give existing data a home before accepting multi-course writes."""

import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"
branch_labels = depends_on = None
TABLES = (
    "resources",
    "resource_items",
    "resource_item_tags",
    "agent_runs",
    "output_items",
    "tool_calls",
    "llm_calls",
    "quiz_attempts",
    "quiz_attempt_questions",
)


def upgrade():
    courses = op.create_table(
        "courses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("color", sa.String(16), nullable=False),
    )
    op.bulk_insert(courses, [{"id": 1, "name": "My course", "color": "indigo"}])
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column("course_id", sa.Integer, nullable=False, server_default="1")
            )
            batch.create_foreign_key(
                f"fk_{table}_course", "courses", ["course_id"], ["id"]
            )
            batch.create_index(f"ix_{table}_course_id", ["course_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("select count(*) from courses")) > 1:
        raise RuntimeError(
            "Downgrade would merge courses. Restore a pre-migration backup instead."
        )
    for table in reversed(TABLES):
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"fk_{table}_course", type_="foreignkey")
            batch.drop_index(f"ix_{table}_course_id")
            batch.drop_column("course_id")
    op.drop_table("courses")
