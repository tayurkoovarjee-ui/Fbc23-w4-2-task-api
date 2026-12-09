"""index the newest-first order: user, created_at, id

Revision ID: 0003
Revises: 0002

The web page lists newest first by default and pages through the list by cursor. This index
matches that order (read backwards), so the database can jump to a place in the list instead of
sorting every task the user has.
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_tasks_user_id_created_at_id", "tasks", ["user_id", "created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_tasks_user_id_created_at_id", table_name="tasks")
