"""Contract §10.2, the class rolls and the enrollments of §10.4. A teacher reads only their classes (§7.6)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.controllers import students
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.idempotency import SaveOnce
from app.core.permissions import SchoolAdmin, SchoolStaff
from app.schemas.accounts import AccountData, AccountStatusUpdate
from app.schemas.common import DataResponse, PageResponse
from app.schemas.people import (
    AcademicRecord,
    EnrollmentCreate,
    EnrollmentData,
    LimitedRosterItem,
    LimitedStudentDetail,
    RecordQuery,
    RosterItem,
    RosterQuery,
    StudentCreate,
    StudentDetail,
    StudentFilter,
    StudentItem,
    StudentQuery,
    StudentSummary,
    StudentUpdate,
    StudentWithAccount,
)

router = APIRouter(tags=["Students"])


class StudentExport(StudentFilter):
    format: Literal["csv"] = "csv"


@router.get("/students")
def index(admin: SchoolAdmin, db: Db, query: Annotated[StudentQuery, Query()]) -> PageResponse[StudentItem]:
    return students.index(db, admin, query)


@router.post(
    "/students",
    status_code=201,
    response_model=DataResponse[StudentWithAccount],
    dependencies=[audited("student.create")],
)
def create(admin: SchoolAdmin, body: StudentCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return students.create(db, admin, body, once, trail)


@router.get("/students/summary")
def summary(admin: SchoolAdmin, db: Db, query: Annotated[StudentFilter, Query()]) -> DataResponse[StudentSummary]:
    return students.summary(db, admin, query)


@router.get("/students/export", response_class=Response, dependencies=[audited("student.export")])
def export(admin: SchoolAdmin, db: Db, query: Annotated[StudentExport, Query()], trail: CurrentTrail) -> Response:
    return students.export(db, admin, query, trail)


@router.get("/students/{student_id}")
def show(user: SchoolStaff, student_id: UUID, db: Db) -> DataResponse[StudentDetail | LimitedStudentDetail]:
    return students.show(db, user, student_id)


@router.patch("/students/{student_id}", dependencies=[audited("student.update")])
def update(
    admin: SchoolAdmin, student_id: UUID, body: StudentUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[StudentDetail]:
    return students.update(db, admin, student_id, body, trail)


@router.patch("/students/{student_id}/status", dependencies=[audited("student.update_status")])
def set_status(
    admin: SchoolAdmin, student_id: UUID, body: AccountStatusUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[StudentDetail]:
    return students.set_status(db, admin, student_id, body.status, trail)


@router.post("/students/{student_id}/reset-password", dependencies=[audited("student.reset_password")])
def reset_password(admin: SchoolAdmin, student_id: UUID, db: Db, trail: CurrentTrail) -> DataResponse[AccountData]:
    return students.reset_password(db, admin, student_id, trail)


@router.get("/students/{student_id}/academic-record")
def academic_record(
    user: SchoolStaff, student_id: UUID, db: Db, query: Annotated[RecordQuery, Query()]
) -> DataResponse[AcademicRecord]:
    return students.academic_record(db, user, student_id, query.academic_year_id)


@router.get("/classes/{class_id}/students")
def roster(
    user: SchoolStaff, class_id: UUID, db: Db, query: Annotated[RosterQuery, Query()]
) -> PageResponse[RosterItem | LimitedRosterItem]:
    return students.roster(db, user, class_id, query)


@router.post(
    "/enrollments",
    status_code=201,
    response_model=DataResponse[EnrollmentData],
    dependencies=[audited("enrollment.create")],
)
def enroll(admin: SchoolAdmin, body: EnrollmentCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return students.enroll(db, admin, body, once, trail)
