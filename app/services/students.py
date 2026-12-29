"""Students and their enrollments (contract §6.9, §7.5, §9.3, §9.8, §10.2, §10.4)."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.errors import conflict, field_problem, refuse_duplicate
from app.core.permissions import managed_divisions, need_whole_school, not_found, out_of_scope
from app.models import (
    AcademicYear,
    Enrollment,
    EnrollmentStatus,
    PeriodStatus,
    RecordStatus,
    Role,
    School,
    SchoolClass,
    Student,
    User,
    UserStatus,
)
from app.repositories import calendar, people, users
from app.schemas.people import EnrollmentCreate, StudentCreate, StudentUpdate
from app.services import access, accounts, schools

_OF_USER = {"first_name", "other_names", "last_name", "email"}


@dataclass(frozen=True)
class Found:
    student: Student
    enrollments: list[Enrollment]  # those the admin may read, newest first
    latest: Enrollment
    may_change: bool


def get(db: Session, admin: User, student_id: UUID) -> Found:
    """§7.5: the division a student is in now reads every year. A division they left reads only its own years.

    A teacher reads the students of their classes, also their earlier years, and changes nothing (§7.6).
    """
    student = db.get(Student, student_id)
    if student is None or student.school_id != admin.school_id:
        raise not_found("Student was not found.", outside_scope=student is not None)
    all_years = people.enrollments_of(db, student.id)
    if admin.role == Role.TEACHER:
        active = calendar.active(db, admin.school_id)
        here = people.latest(db, [student.id], active).get(student.id) if active else None
        if here is None or here.class_id not in access.own_class_ids(db, admin):
            raise not_found("Student was not found.", outside_scope=True)
        return Found(student, all_years, all_years[0], may_change=False)
    mine = managed_divisions(admin)
    may_change = all_years[0].school_class.division in mine
    readable = all_years if may_change else [e for e in all_years if e.school_class.division in mine]
    if not readable:
        raise not_found("Student was not found.", outside_scope=True)
    return Found(student, readable, all_years[0], may_change)


def _to_change(db: Session, admin: User, student_id: UUID, trail: Trail) -> Found:
    schools.lock(db, admin.school_id, trail)
    found = get(db, admin, student_id)
    accounts.lock(db, found.student.user, found.student.id, trail)
    if not found.may_change:
        raise out_of_scope()
    return found


def _unique_number(db: Session):
    message = "This admission number is already used in your school."
    return refuse_duplicate(db, "uq_students_admission_number", "admission_number", message)


def _check_birth(born: date, admitted: date) -> None:
    if born >= datetime.now(UTC).date():
        raise field_problem("date_of_birth", "INVALID", "The date of birth must be in the past.")
    if born >= admitted:
        raise field_problem("date_of_birth", "INVALID", "The date of birth must be before the admission date.")


def _check_photo(values: dict[str, Any]) -> None:
    if values.pop("photo_file_id", None):  # comes with files (backlog B13)
        raise field_problem("photo_file_id", "INVALID", "Photos cannot be saved yet. Leave the photo out.")


def _need_within(year: AcademicYear, day: date, field: str, message: str) -> None:
    if not year.start_date <= day <= year.end_date:
        raise field_problem(field, "OUT_OF_RANGE", message)


def _username(db: Session, school: School, admission_number: str) -> str:
    """§6.9. A number that was corrected leaves its old username behind, so the next one may need an ending."""
    plain = f"{school.code}.{admission_number}".lower().replace(" ", "")
    username, n = plain, 1
    while users.by_login(db, username):
        n += 1
        username = f"{plain}-{n}"
    return username


def _class(db: Session, admin: User, class_id: UUID, field: str) -> SchoolClass:
    found = db.get(SchoolClass, class_id)
    if found is None or found.school_id != admin.school_id or found.status != RecordStatus.ACTIVE:
        raise field_problem(field, "NOT_FOUND", "Choose an active class.")
    return found


def create(db: Session, admin: User, values: StudentCreate, trail: Trail) -> Student:
    """The account cannot be used until `first_password` gives it a password."""
    school = schools.lock(db, admin.school_id, trail)  # so its code and classes cannot change meanwhile
    school_class = _class(db, admin, values.enrollment.class_id, "enrollment.class_id")
    if school_class.division not in managed_divisions(admin):
        raise out_of_scope()
    year = db.get(AcademicYear, values.enrollment.academic_year_id)
    if year is None or year.school_id != school.id:
        raise field_problem("enrollment.academic_year_id", "NOT_FOUND", "Choose an academic year.")
    _need_within(year, values.admission_date, "admission_date", f"The admission date must fall within {year.name}.")
    _check_birth(values.date_of_birth, values.admission_date)

    fields = values.model_dump(exclude={"enrollment"})
    _check_photo(fields)
    user = User(
        role=Role.STUDENT,
        school=school,
        password_hash="!",  # noqa: S106
        **{name: fields.pop(name) for name in _OF_USER},
    )
    student = Student(user=user, school_id=school.id, **fields)
    with _unique_number(db), accounts.unique_email(db):
        user.username = _username(db, school, values.admission_number)
        db.add(student)
    over = _is_over(db, year)
    db.add(
        Enrollment(
            student_id=student.id,
            school_class=school_class,
            year=year,
            start_date=values.admission_date,
            status=EnrollmentStatus.ENDED if over else EnrollmentStatus.ACTIVE,
            end_date=year.end_date if over else None,
        )
    )
    db.flush()
    trail.entity_id = student.id
    trail.success(db)
    return student


def _is_over(db: Session, year: AcademicYear) -> bool:
    active = calendar.active(db, year.school_id)
    return year.status == PeriodStatus.CLOSED or (active is not None and year.start_date < active.start_date)


def first_password(db: Session, admin: User, student_id: UUID, repeat: bool, trail: Trail) -> tuple[Found, str]:
    found = _to_change(db, admin, student_id, trail)
    return found, accounts.first_password(db, found.student.user, repeat, trail)


def update(db: Session, admin: User, student_id: UUID, values: StudentUpdate, trail: Trail) -> Found:
    """The username stays, also when the admission number is corrected (§6.9)."""
    found = _to_change(db, admin, student_id, trail)
    student = found.student
    changes = values.model_dump(exclude_unset=True)
    _check_photo(changes)
    born = changes.get("date_of_birth", student.date_of_birth)
    admitted = changes.get("admission_date", student.admission_date)
    if admitted != student.admission_date:
        _move_admission(found.enrollments[-1], student, admitted)
    _check_birth(born, admitted)
    with _unique_number(db), accounts.unique_email(db):
        for name, value in changes.items():
            setattr(student.user if name in _OF_USER else student, name, value)
    trail.success(db)
    return found


def _move_admission(first: Enrollment, student: Student, day: date) -> None:
    """The first enrollment starts on the admission date (§9.8), so both are corrected together."""
    _need_within(first.year, day, "admission_date", f"The admission date must fall within {first.year.name}.")
    if first.start_date == student.admission_date:
        first.start_date = day


def set_status(db: Session, admin: User, student_id: UUID, status: UserStatus, trail: Trail) -> Found:
    found = _to_change(db, admin, student_id, trail)
    accounts.set_status(db, found.student.user, status, trail)
    return found


def reset_password(db: Session, admin: User, student_id: UUID, trail: Trail) -> tuple[Student, str]:
    student = _to_change(db, admin, student_id, trail).student
    return student, accounts.reset_password(db, student.user, trail)


def enroll(db: Session, admin: User, values: EnrollmentCreate, trail: Trail) -> Enrollment:
    """A class for a student who has none in the active year (§10.4)."""
    schools.lock(db, admin.school_id, trail)
    found = get(db, admin, values.student_id)
    year = calendar.active(db, admin.school_id)
    if year is None:
        raise conflict("Open an academic year first.")
    school_class = _class(db, admin, values.class_id, "class_id")
    if not found.may_change or school_class.division not in managed_divisions(admin):
        raise out_of_scope()
    if school_class.division != found.latest.school_class.division:
        need_whole_school(admin)
    if any(e.academic_year_id == year.id and e.status == EnrollmentStatus.ACTIVE for e in found.enrollments):
        raise conflict("This student already has a class this year.")
    _need_within(year, values.start_date, "start_date", f"Choose a date in {year.name}.")
    user = accounts.lock(db, found.student.user, found.student.id, trail)
    if user.status == UserStatus.INACTIVE:
        user.status = UserStatus.ACTIVE
    enrollment = Enrollment(
        student_id=found.student.id, school_class=school_class, year=year, start_date=values.start_date
    )
    db.add(enrollment)
    db.flush()
    trail.entity_id = enrollment.id
    trail.success(db)
    return enrollment
