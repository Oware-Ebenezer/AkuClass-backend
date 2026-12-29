"""Contract §10.2, §10.3 and the enrollments of §10.4."""

from datetime import date
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.models import Division, EnrollmentStatus, Gender, Outcome, PeriodStatus, Scope, UserStatus
from app.schemas.accounts import AccountData
from app.schemas.common import (
    Address,
    Email,
    Named,
    OtherNames,
    PageQuery,
    PersonName,
    Phone,
    Search,
    TrimmedText,
    blank_is_none,
)


def _school_number(value: str) -> str:
    """Usernames are made from it, so it holds nothing that is hard to type (§6.9)."""
    if not value.isascii() or not all(c.isalnum() or c in " ./_-" for c in value):
        raise ValueError("Use only letters, digits, spaces and . / - _")
    return value


AdmissionNumber = Annotated[TrimmedText, Field(min_length=1, max_length=40), AfterValidator(_school_number)]
StaffNumber = Annotated[TrimmedText, Field(min_length=1, max_length=40)]
GuardianName = Annotated[TrimmedText, Field(min_length=1, max_length=150)]
Relationship = Annotated[Annotated[TrimmedText, Field(max_length=80)] | None, AfterValidator(blank_is_none)]


# ---------- students ----------


class FirstEnrollment(BaseModel):
    class_id: UUID
    academic_year_id: UUID


class StudentCreate(BaseModel):
    first_name: PersonName
    other_names: OtherNames = None
    last_name: PersonName
    date_of_birth: date
    gender: Gender
    admission_number: AdmissionNumber
    admission_date: date
    email: Email | None = None
    phone: Phone | None = None
    address: Address = None
    photo_file_id: UUID | None = None
    guardian_name: GuardianName
    guardian_relationship: Relationship = None
    guardian_phone: Phone
    guardian_email: Email | None = None
    guardian_address: Address = None
    enrollment: FirstEnrollment


class StudentUpdate(BaseModel):
    """Only what was sent is changed. What is required at registration may be left out, but not be null."""

    first_name: PersonName = None
    other_names: OtherNames = None
    last_name: PersonName = None
    date_of_birth: date = None
    gender: Gender = None
    admission_number: AdmissionNumber = None
    admission_date: date = None
    email: Email | None = None
    phone: Phone | None = None
    address: Address = None
    photo_file_id: UUID | None = None
    guardian_name: GuardianName = None
    guardian_relationship: Relationship = None
    guardian_phone: Phone = None
    guardian_email: Email | None = None
    guardian_address: Address = None


class StudentFilter(BaseModel):
    search: Search = ""
    division: Division | None = None
    class_id: UUID | None = None
    status: UserStatus | None = None
    academic_year_id: UUID | None = None
    moved_on: bool = False


class StudentQuery(StudentFilter, PageQuery):
    pass


class StudentOnRoll(BaseModel):
    """All that a subject teacher sees of a student (§7.6)."""

    id: UUID
    admission_number: str
    display_name: str
    photo_url: str | None
    division: Division
    class_id: UUID | None  # null until an admin places the student in the active year (§9.8)
    class_name: str | None
    gender: Gender


class StudentItem(StudentOnRoll):
    email: str | None
    attendance_rate: float | None  # null while no register was taken
    status: UserStatus


class StudentSummary(BaseModel):
    """What the web app shows above the list. Both attendance figures are null while no register was taken."""

    total: int
    jhs: int
    shs: int
    enrolled_this_term: int
    average_attendance: float | None
    attendance_change: float | None


class EnrollmentHistoryItem(BaseModel):
    id: UUID
    academic_year_id: UUID
    academic_year: str
    class_name: str
    division: Division
    class_teacher: str | None
    start_date: date
    end_date: date | None
    is_current: bool
    outcome: Outcome | None


class LimitedStudentDetail(StudentOnRoll):
    """For a subject teacher (§7.6)."""

    academic_year: str
    enrollment_history: list[EnrollmentHistoryItem]


class StudentDetail(StudentItem):
    school_class: Named | None = Field(serialization_alias="class")
    first_name: str
    other_names: str | None
    last_name: str
    date_of_birth: date
    admission_date: date
    academic_year: str
    phone: str | None
    address: str | None
    guardian_name: str
    guardian_relationship: str | None
    guardian_phone: str
    guardian_email: str | None
    guardian_address: str | None
    enrollment_history: list[EnrollmentHistoryItem]


class StudentWithAccount(AccountData):
    student: StudentDetail


class RosterQuery(PageQuery):
    search: Search = ""
    gender: Gender | None = None
    academic_year_id: UUID | None = None


class LastYear(BaseModel):
    class_name: str
    outcome: Outcome | None


class RosterItem(StudentItem):
    last_year: LastYear | None


class LimitedRosterItem(StudentOnRoll):
    last_year: LastYear | None


class RecordQuery(BaseModel):
    academic_year_id: UUID


class RecordClass(Named):
    division: Division


class RecordTerm(Named):
    status: PeriodStatus


class TermRecord(BaseModel):
    """`results` and `attendance` get their fields with results and registers (backlog B6, B7)."""

    term: RecordTerm
    results: list[None]
    attendance: None


class AcademicRecord(BaseModel):
    academic_year: Named
    school_class: RecordClass = Field(serialization_alias="class")
    terms: list[TermRecord]


class EnrollmentCreate(BaseModel):
    student_id: UUID
    class_id: UUID
    start_date: date


class EnrollmentData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    student_id: UUID
    class_id: UUID
    academic_year_id: UUID
    start_date: date
    end_date: date | None
    status: EnrollmentStatus
    outcome: Outcome | None


# ---------- teachers ----------


class TeacherCreate(BaseModel):
    first_name: PersonName
    other_names: OtherNames = None
    last_name: PersonName
    email: Email
    phone: Phone
    staff_number: StaffNumber


class TeacherUpdate(BaseModel):
    """Only what was sent is changed. All but `other_names` may be left out, but not be null."""

    first_name: PersonName = None
    other_names: OtherNames = None
    last_name: PersonName = None
    email: Email = None
    phone: Phone = None
    staff_number: StaffNumber = None


class TeacherFilter(BaseModel):
    search: Search = ""
    level: Scope | None = None
    subject_id: UUID | None = None
    status: UserStatus | None = None
    academic_year_id: UUID | None = None


class TeacherQuery(TeacherFilter, PageQuery):
    pass


class TeacherClass(Named):
    is_class_teacher: bool


class TeacherItem(BaseModel):
    id: UUID
    staff_number: str
    display_name: str
    first_name: str
    other_names: str | None
    last_name: str
    email: str
    phone: str
    photo_url: str | None
    level: Scope | None  # null while the teacher has no classes
    subjects: list[str]
    classes: list[TeacherClass]
    status: UserStatus


class TeacherClassDetail(TeacherClass):
    division: Division
    student_count: int


class TeacherAssignmentItem(BaseModel):
    id: UUID
    subject: Named
    school_class: Named = Field(serialization_alias="class")
    is_class_teacher: bool
    academic_year: str


class TeacherDetail(TeacherItem):
    classes: list[TeacherClassDetail]
    assignments: list[TeacherAssignmentItem]
    academic_year: str


class TeacherWithAccount(AccountData):
    teacher: TeacherDetail
