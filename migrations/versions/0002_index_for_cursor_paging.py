"""index the whole task order: user, due date, id

Revision ID: 0002
Revises: 0001

The task list is ordered by due date, then id. An index that ends in id matches that
order exactly, which is what lets cursor paging jump to its place instead of counting
through the rows before it. It replaces the shorter (user_id, due_date) index, which
this one can do the same job as.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_tasks_user_id_due_date_id", "tasks", ["user_id", "due_date", "id"])
    op.drop_index("ix_tasks_user_id_due_date", table_name="tasks")


def downgrade() -> None:
    op.create_index("ix_tasks_user_id_due_date", "tasks", ["user_id", "due_date"])
    op.drop_index("ix_tasks_user_id_due_date_id", table_name="tasks")
