"""Contract §10.17 and `GET /terms/{term_id}/teaching` of §10.21."""

from datetime import date
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models import Division, PeriodStatus
from app.schemas.common import Named, TrimmedText

PeriodName = Annotated[TrimmedText, Field(min_length=1, max_length=60)]


class YearCreate(BaseModel):
    name: PeriodName
    start_date: date
    end_date: date


class TermCreate(YearCreate):
    division: Division
    sequence: Annotated[int, Field(ge=1, le=12)]


class DatesUpdate(BaseModel):
    """Only what was sent is changed. Nothing may be null."""

    name: PeriodName = None
    start_date: date = None
    end_date: date = None
    # Saves although records fall outside the new dates (RECORDS_OUTSIDE_DATES, §9.5).
    confirm_records_outside: bool = False


class YearQuery(BaseModel):
    status: PeriodStatus | None = None


class TermData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    division: Division
    sequence: int
    start_date: date
    end_date: date
    status: PeriodStatus


class YearData(BaseModel):
    id: UUID
    name: str
    start_date: date
    end_date: date
    status: PeriodStatus
    terms: list[TermData]


class MissingResults(BaseModel):
    school_class: Named = Field(serialization_alias="class")
    subject: Named
    entered: int
    students: int


class ClosingCheck(BaseModel):
    missing_results: list[MissingResults]
    not_released: list[Named]


class StaffRef(BaseModel):
    id: UUID
    display_name: str
    active: bool


class SubjectTeaching(BaseModel):
    subject: Named
    teacher: StaffRef | None


class Teaching(BaseModel):
    class_teacher: StaffRef | None
    subjects: list[SubjectTeaching]


class ClassTeaching(Teaching):
    school_class: Named = Field(serialization_alias="class")
