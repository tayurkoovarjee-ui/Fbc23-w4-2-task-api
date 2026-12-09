"""Database tables. Only the repositories and Alembic import this file."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Gives every constraint and index a predictable name. Without this the database
# invents names, and the migration and the models could disagree about them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    # Every table class below inherits from this, which is how SQLAlchemy (and
    # Alembic) find the full list of tables.
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UserRow(Base):
    __tablename__ = "users"

    # Mapped[int] is the Python type. mapped_column() adds the database details.
    id: Mapped[int] = mapped_column(primary_key=True)
    # unique=True: the database itself refuses two users with the same email.
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # server_default means PostgreSQL fills this in with now(), not Python.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaskRow(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        # Rules enforced by the database even if someone bypasses the API.
        CheckConstraint("status IN ('todo', 'in_progress', 'done')", name="status_valid"),
        CheckConstraint("char_length(btrim(title)) > 0", name="title_not_blank"),
        # Indexes for the two ways tasks are looked up: list by due date, filter by status.
        # The due-date index ends in id, because the list is ordered by due date then id.
        # Cursor paging can then jump straight to its place in the index.
        Index("ix_tasks_user_id_due_date_id", "user_id", "due_date", "id"),
        Index("ix_tasks_user_id_status", "user_id", "status"),
        # The web page's default order is newest first, so give it an index of its own to jump into.
        Index("ix_tasks_user_id_created_at_id", "user_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Foreign key: every task must belong to a real user. ondelete="CASCADE"
    # means deleting a user also deletes their tasks.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)  # "| None" = the column allows NULL
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), server_default="todo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Week 5 (UP-2). 1 when the task is created, and +1 for every successful update, whatever
    # the number of fields it changed. Only the repository changes it, while it holds the row's lock.
    revision: Mapped[int] = mapped_column(Integer, server_default="1")
    # onupdate refreshes this every time the row is changed.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class IdempotencyKeyRow(Base):
    """A create request that has already succeeded (Week 5, IK-2 to IK-5).

    The primary key is (user_id, key): a key belongs to one user, so two users can use the same
    value (IK-4), and the database itself refuses a second row with the same pair, which is what
    makes two simultaneous requests with one key safe.
    A row is only ever committed together with the task it made, in the same transaction, so a
    failed create leaves no row behind (IK-5)."""

    __tablename__ = "idempotency_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    # A hash of the content the key was first used with. A repeat with another hash is a 422 (IK-3).
    fingerprint: Mapped[str] = mapped_column(String(64))
    # What the client was first told, so a repeat can be answered with the same thing (IK-2).
    status_code: Mapped[int] = mapped_column(Integer)
    response: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
