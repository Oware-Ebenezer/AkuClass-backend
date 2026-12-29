"""Contract §10.21."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import Division, Outcome
from app.schemas.calendar import Teaching
from app.schemas.common import Named


class OfClass(BaseModel):
    class_id: UUID


class PreparedClassRef(Named):
    division: Division


class PreparedClass(BaseModel):
    school_class: PreparedClassRef = Field(serialization_alias="class")
    students: int  # of last year
    students_decided: int
    teaching_confirmed: bool


class Preparation(BaseModel):
    academic_year: Named
    previous_year: Named | None
    classes: list[PreparedClass]


class PreparedStudentRef(BaseModel):
    id: UUID
    display_name: str
    admission_number: str


class OutcomeChoice(BaseModel):
    outcome: Outcome
    next_class: Named | None


class PreparedStudent(BaseModel):
    student: PreparedStudentRef
    average: float | None
    attendance_rate: float | None
    suggested: OutcomeChoice
    saved: OutcomeChoice | None


class StudentOutcome(BaseModel):
    student_id: UUID
    outcome: Outcome
    next_class_id: UUID | None


class OutcomesUpdate(BaseModel):
    students: Annotated[list[StudentOutcome], Field(max_length=500)]


class PlannedSubject(BaseModel):
    subject_id: UUID
    teacher_id: UUID | None


class SavedTeaching(BaseModel):
    class_teacher_id: UUID | None
    subjects: Annotated[list[PlannedSubject], Field(max_length=100)]


class TeachingPlan(SavedTeaching):
    class_id: UUID


class PreparedTeaching(BaseModel):
    previous: Teaching
    saved: SavedTeaching | None
