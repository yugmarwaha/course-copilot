from datetime import date, datetime

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, CourseScoped


class StudyTask(CourseScoped, Base):
    __tablename__ = "study_tasks"
    __table_args__ = (UniqueConstraint("course_id", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    day: Mapped[date | None]
    minutes: Mapped[int] = mapped_column(default=25)
    done: Mapped[bool] = mapped_column(default=False)
    origin: Mapped[str] = mapped_column(String(16), default="manual")
    external_id: Mapped[str | None] = mapped_column(String(180))
    due_at: Mapped[datetime | None]


class Flashcard(CourseScoped, Base):
    __tablename__ = "flashcards"
    id: Mapped[int] = mapped_column(primary_key=True)
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    due: Mapped[date]
    interval_days: Mapped[int] = mapped_column(default=0)
    reviews: Mapped[int] = mapped_column(default=0)


class ChatTurn(CourseScoped, Base):
    __tablename__ = "chat_turns"
    id: Mapped[int] = mapped_column(primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSON)


class PassageVector(CourseScoped, Base):
    __tablename__ = "passage_vectors"
    __table_args__ = (UniqueConstraint("item_id", "digest"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("resource_items.id", ondelete="CASCADE"), index=True
    )
    digest: Mapped[str] = mapped_column(String(64))
    vector: Mapped[list] = mapped_column(JSON)
