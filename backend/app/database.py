from collections.abc import Generator

from fastapi import Header, HTTPException
from sqlalchemy import create_engine, event, ForeignKey, select
from sqlalchemy.orm import (
    DeclarativeBase,
    Session,
    sessionmaker,
    Mapped,
    mapped_column,
    with_loader_criteria,
)

from app.config import get_settings


class Base(DeclarativeBase):
    pass


class CourseScoped:
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id"), index=True, server_default="1"
    )


@event.listens_for(Session, "do_orm_execute")
def _course_filter(state):
    # Sessions never switch courses. Scope direct lookups, aggregates and joins
    # as well as relationship loads. Course and account credentials are global.
    if state.is_select or state.is_update or state.is_delete:
        course_id = state.session.info.get("course_id", 1)
        state.statement = state.statement.options(
            with_loader_criteria(
                CourseScoped,
                lambda row: row.course_id == course_id,
                include_aliases=True,
                propagate_to_loaders=False,
            )
        )


@event.listens_for(Session, "before_flush")
def _course_owner(db, context, instances):
    owner = db.info.get("course_id", 1)
    from app.models import Course, ResourceItem

    changed = materials = False
    for row in db.new | db.dirty | db.deleted:
        if isinstance(row, CourseScoped):
            changed = True
            materials |= isinstance(row, ResourceItem)
            if row.course_id is None and row in db.new:
                row.course_id = owner
            if row.course_id != owner:
                raise ValueError("Cross-course write rejected")

    if changed:
        db.info.pop("revision", None)
        # Same transaction as the write. Concurrent workers increment in SQL,
        # and rollbacks leave the previous snapshot valid.
        table = Course.__table__
        values = {"revision": table.c.revision + 1}
        if materials:
            db.info["material_write"] = True
            values["materials_revision"] = table.c.materials_revision + 1
        db.connection().execute(
            table.update().where(table.c.id == owner).values(**values)
        )


def job_session(model, row_id: int) -> Session:
    # Jobs contain a globally unique row ID. Resolve its owner before loading
    # any ORM objects, including jobs queued before the migration.
    with engine.connect() as conn:
        table = model.__table__
        owner = conn.scalar(select(table.c.course_id).where(table.c.id == row_id))
    if owner is None:
        raise KeyError("Job target no longer exists")
    return SessionLocal(info={"course_id": owner})


def _make_engine():
    return create_engine(get_settings().database_url, pool_pre_ping=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db(
    x_course_id: int = Header(1, gt=0), if_none_match: str | None = Header(None)
) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    from app.models import Course

    db = SessionLocal(info={"course_id": x_course_id})
    try:
        course = db.get(Course, x_course_id)
        if course is None:
            raise HTTPException(404, "Course not found")
        db.info["revision"] = course.revision
        db.info["if_none_match"] = if_none_match
        yield db
    finally:
        db.close()
