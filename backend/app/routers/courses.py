from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Course

router = APIRouter(prefix="/api/courses", tags=["courses"])


class CourseInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    color: Literal["indigo", "jade", "coral", "amber", "blue", "plum"] = "indigo"


class CourseOut(CourseInput):
    model_config = ConfigDict(from_attributes=True)
    id: int


@router.get("", response_model=list[CourseOut])
def courses(db: Session = Depends(get_db)):
    return db.scalars(select(Course).order_by(Course.id)).all()


@router.post("", response_model=CourseOut, status_code=201)
def create_course(body: CourseInput, db: Session = Depends(get_db)):
    row = Course(**body.model_dump())
    db.add(row)
    db.commit()
    return row


@router.put("/{course_id}", response_model=CourseOut)
def edit_course(course_id: int, body: CourseInput, db: Session = Depends(get_db)):
    row = db.get(Course, course_id)
    if not row:
        raise HTTPException(404, "Course not found")
    row.name, row.color = body.name, body.color
    db.commit()
    return row
