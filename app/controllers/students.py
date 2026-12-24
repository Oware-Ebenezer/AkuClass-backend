from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.csv_file import csv_response
from app.core.idempotency import Once
from app.core.permissions import managed_divisions, not_found
from app.models import AcademicYear, Division, Enrollment, PeriodStatus, Student, User, UserStatus
from app.repositories import calendar
from app.repositories import people as repository
from app.repositories.paging import one_page
from app.schemas.accounts import Account, AccountData
from app.schemas.common import DataResponse, Named, PageResponse
from app.schemas.people import (
    AcademicRecord,
    EnrollmentCreate,
    EnrollmentData,
    EnrollmentHistoryItem,
    LastYear,
    RecordClass,
    RecordTerm,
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
    TermRecord,
)
from app.services import classes, students
from app.services.students import Found


def _item(s: Student, latest: Enrollment, here: Enrollment | None) -> dict:
    """`here` is the student's class in the year asked for. The division is that of the latest enrollment otherwise."""
    return {
        "id": s.id,
        "admission_number": s.admission_number,
        "display_name": s.user.display_name,
        "email": s.user.email,
        "photo_url": None,  # comes with files (backlog B13)
        "division": latest.school_class.division,
        "class_id": here and here.class_id,
        "class_name": here and here.school_class.name,
        "gender": s.gender,
        "attendance_rate": None,  # comes with attendance (backlog B6)
        "status": s.user.status,
    }


def _items(db: Session, rows: list[Student], active: AcademicYear | None, year: AcademicYear | None) -> list[dict]:
    ids = [s.id for s in rows]
    if year and year is not active:
        here = repository.latest(db, ids, year)
        return [_item(s, here[s.id], here[s.id]) for s in rows]
    latest = repository.latest(db, ids)
    here = repository.latest(db, ids, active) if active else {}
    return [_item(s, latest[s.id], here.get(s.id)) for s in rows]


def _years(db: Session, admin: User, query: StudentFilter) -> tuple[AcademicYear | None, AcademicYear | None]:
    """The active year and the one asked for."""
    year = None if query.moved_on else classes.year_or_active(db, admin, query.academic_year_id)
    return calendar.active(db, admin.school_id), year


def index(db: Session, admin: User, query: StudentQuery) -> PageResponse[StudentItem]:
    active, year = _years(db, admin, query)
    rows, total = one_page(
        db, repository.students(admin.school_id, managed_divisions(admin), query, active, year), query
    )
    data = [StudentItem(**i) for i in _items(db, rows, active, year)]
    return PageResponse(data=data, pagination=query.pagination(total))


def summary(db: Session, admin: User, query: StudentFilter) -> DataResponse[StudentSummary]:
    active, year = _years(db, admin, query)
    mine = managed_divisions(admin)

    everyone = repository.students(admin.school_id, mine, query, active, year)

    def in_division(division: Division) -> int:
        if query.division not in (None, division):
            return 0
        only = query.model_copy(update={"division": division})
        return repository.count(db, repository.students(admin.school_id, mine, only, active, year))

    running = [t for t in active.terms if t.status == PeriodStatus.ACTIVE and t.division in mine] if active else []
    return DataResponse(
        data=StudentSummary(
            total=repository.count(db, everyone),
            jhs=in_division(Division.JHS),
            shs=in_division(Division.SHS),
            enrolled_this_term=repository.count(db, repository.enrolled_in(everyone, running)) if running else 0,
            average_attendance=None,  # comes with attendance (backlog B6)
            attendance_change=None,
        )
    )


def export(db: Session, admin: User, query: StudentFilter, trail: Trail) -> Response:
    active, year = _years(db, admin, query)
    rows = list(db.scalars(repository.students(admin.school_id, managed_divisions(admin), query, active, year)))
    items = _items(db, rows, active, year)
    trail.success(db)
    db.commit()
    names = (
        "admission_number",
        "display_name",
        "gender",
        "division",
        "class_name",
        "email",
        "attendance_rate",
        "status",
    )
    return csv_response(
        ["Admission No.", "Name", "Gender", "Division", "Class", "Email", "Attendance %", "Status"],
        [[i[name] for name in names] for i in items],
    )


def roster(db: Session, admin: User, class_id: UUID, query: RosterQuery) -> PageResponse[RosterItem]:
    school_class = classes.get(db, admin, class_id)
    year = classes.year_or_active(db, admin, query.academic_year_id)
    if year is None:
        return PageResponse(data=[], pagination=query.pagination(0))
    rows, total = one_page(db, repository.roster(school_class, year, query), query)
    ids = [s.id for s in rows]
    here, before = repository.latest(db, ids, year), repository.latest(db, ids, before=year)

    def last_year(s: Student) -> LastYear | None:
        e = before.get(s.id)
        return e and LastYear(class_name=e.school_class.name, outcome=e.outcome)

    data = [RosterItem(**_item(s, here[s.id], here[s.id]), last_year=last_year(s)) for s in rows]
    return PageResponse(data=data, pagination=query.pagination(total))


def _detail(db: Session, admin: User, found: Found) -> StudentDetail:
    s, active = found.student, calendar.active(db, admin.school_id)
    here = repository.latest(db, [s.id], active).get(s.id) if active else None
    own = ("date_of_birth", "admission_date", "phone", "address", "guardian_name", "guardian_relationship")
    own += ("guardian_phone", "guardian_email", "guardian_address")
    return StudentDetail(
        **_item(s, found.latest, here),
        **{name: getattr(s, name) for name in own},
        **{name: getattr(s.user, name) for name in ("first_name", "other_names", "last_name")},
        school_class=here and Named.model_validate(here.school_class),
        academic_year=found.enrollments[0].year.name,
        enrollment_history=[
            EnrollmentHistoryItem(
                id=e.id,
                academic_year_id=e.year.id,
                academic_year=e.year.name,
                class_name=e.school_class.name,
                division=e.school_class.division,
                class_teacher=None,  # comes with class teachers (backlog B5)
                start_date=e.start_date,
                end_date=e.end_date,
                is_current=here is not None and e.id == here.id,
                outcome=e.outcome,
            )
            for e in found.enrollments
        ],
    )


def show(db: Session, admin: User, student_id: UUID) -> DataResponse[StudentDetail]:
    return DataResponse(data=_detail(db, admin, students.get(db, admin, student_id)))


def academic_record(db: Session, admin: User, student_id: UUID, year_id: UUID) -> DataResponse[AcademicRecord]:
    """Results and attendance come with their modules (backlog B6, B7). Until then nothing has been recorded."""
    found = students.get(db, admin, student_id)
    enrollment = next((e for e in found.enrollments if e.academic_year_id == year_id), None)
    if enrollment is None:
        raise not_found("This student has no record for that year.")
    school_class, year = enrollment.school_class, enrollment.year
    started = [t for t in year.terms if t.division == school_class.division and t.status != PeriodStatus.PLANNED]
    return DataResponse(
        data=AcademicRecord(
            academic_year=Named.model_validate(year),
            school_class=RecordClass(id=school_class.id, name=school_class.name, division=school_class.division),
            terms=[
                TermRecord(term=RecordTerm(id=t.id, name=t.name, status=t.status), results=[], attendance=None)
                for t in started
            ],
        )
    )


def create(db: Session, admin: User, body: StudentCreate, once: Once, trail: Trail) -> JSONResponse:
    def save() -> DataResponse[Named]:
        student = students.create(db, admin, body, trail)
        return DataResponse(data=Named(id=student.id, name=student.admission_number))

    def with_password(stored: dict, repeat: bool) -> DataResponse[StudentWithAccount]:
        found, password = students.first_password(db, admin, UUID(stored["data"]["id"]), repeat, trail)
        account = Account(username=found.student.user.username, temporary_password=password)
        return DataResponse(data=StudentWithAccount(student=_detail(db, admin, found), account=account))

    return once.run(save, finish=with_password)


def update(
    db: Session, admin: User, student_id: UUID, body: StudentUpdate, trail: Trail
) -> DataResponse[StudentDetail]:
    answer = DataResponse(data=_detail(db, admin, students.update(db, admin, student_id, body, trail)))
    db.commit()
    return answer


def set_status(
    db: Session, admin: User, student_id: UUID, status: UserStatus, trail: Trail
) -> DataResponse[StudentDetail]:
    answer = DataResponse(data=_detail(db, admin, students.set_status(db, admin, student_id, status, trail)))
    db.commit()
    return answer


def reset_password(db: Session, admin: User, student_id: UUID, trail: Trail) -> DataResponse[AccountData]:
    student, password = students.reset_password(db, admin, student_id, trail)
    account = Account(username=student.user.username, temporary_password=password)
    db.commit()
    return DataResponse(data=AccountData(account=account))


def enroll(db: Session, admin: User, body: EnrollmentCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: DataResponse(data=EnrollmentData.model_validate(students.enroll(db, admin, body, trail))))
