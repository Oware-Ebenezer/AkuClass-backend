"""Database tables. Import every model here, so that migrations can find it."""

from app.models.base import Base
from app.models.calendar import AcademicYear, Division, PeriodStatus, Term
from app.models.classes import ClassLevel, ClassSubject, RecordStatus, SchoolClass, Subject, SubjectCategory
from app.models.people import Enrollment, EnrollmentStatus, Gender, Outcome, Student, Teacher
from app.models.school import School, SchoolStatus, SchoolType
from app.models.security import AuditLog, AuditOutcome, IdempotencyKey, RefreshSession, SignInAttempt
from app.models.teaching import ClassTeacher, TeacherAssignment, TeacherAssignmentStatus, TeachingConfirmation
from app.models.user import Role, Scope, User, UserStatus

__all__ = [
    "AcademicYear",
    "ClassLevel",
    "ClassSubject",
    "Division",
    "Enrollment",
    "EnrollmentStatus",
    "Gender",
    "Outcome",
    "Student",
    "Teacher",
    "TeacherAssignment",
    "TeacherAssignmentStatus",
    "TeachingConfirmation",
    "ClassTeacher",
    "PeriodStatus",
    "RecordStatus",
    "SchoolClass",
    "Subject",
    "SubjectCategory",
    "Term",
    "AuditLog",
    "AuditOutcome",
    "Base",
    "IdempotencyKey",
    "RefreshSession",
    "Role",
    "School",
    "SchoolStatus",
    "SchoolType",
    "Scope",
    "SignInAttempt",
    "User",
    "UserStatus",
]
