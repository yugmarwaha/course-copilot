"""Course study records and a disposable embedding cache."""

import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"
branch_labels = depends_on = None


def table(name, *cols):
    op.create_table(
        name,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "course_id",
            sa.Integer,
            sa.ForeignKey("courses.id"),
            nullable=False,
            index=True,
        ),
        *cols,
    )


def upgrade():
    table(
        "study_tasks",
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("day", sa.Date),
        sa.Column("minutes", sa.Integer, nullable=False),
        sa.Column("done", sa.Boolean, nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("external_id", sa.String(180)),
        sa.Column("due_at", sa.DateTime),
        sa.UniqueConstraint("course_id", "external_id"),
    )
    table(
        "flashcards",
        sa.Column("front", sa.Text, nullable=False),
        sa.Column("back", sa.Text, nullable=False),
        sa.Column("due", sa.Date, nullable=False),
        sa.Column("interval_days", sa.Integer, nullable=False),
        sa.Column("reviews", sa.Integer, nullable=False),
    )
    table(
        "chat_turns",
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("answer", sa.Text, nullable=False),
        sa.Column("sources", sa.JSON, nullable=False),
    )
    table(
        "passage_vectors",
        sa.Column(
            "item_id",
            sa.Integer,
            sa.ForeignKey("resource_items.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("vector", sa.JSON, nullable=False),
        sa.UniqueConstraint("item_id", "digest"),
    )


def downgrade():
    for name in ("passage_vectors", "chat_turns", "flashcards", "study_tasks"):
        op.drop_table(name)
