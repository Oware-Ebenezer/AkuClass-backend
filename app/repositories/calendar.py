from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AcademicYear, ClassSubject, ClassTeacher, Enrollment, PeriodStatus, TeachingConfirmation, Term


def of_school(db: Session, school_id: UUID, status: PeriodStatus | None = None) -> list[AcademicYear]:
    """Newest first."""
    query = select(AcademicYear).where(AcademicYear.school_id == school_id)
    if status:
        query = query.where(AcademicYear.status == status)
    return list(db.scalars(query.order_by(AcademicYear.start_date.desc())))


def active(db: Session, school_id: UUID) -> AcademicYear | None:
    query = select(AcademicYear).where(AcademicYear.school_id == school_id, AcademicYear.status == PeriodStatus.ACTIVE)
    return db.scalar(query)


def schools_with_active_year(db: Session) -> set[UUID]:
    return set(db.scalars(select(AcademicYear.school_id).where(AcademicYear.status == PeriodStatus.ACTIVE)))


def term(db: Session, term_id: UUID) -> Term | None:
    return db.get(Term, term_id)


def has_outcomes(db: Session, year_id: UUID) -> bool:
    """Whether it was decided for a student of this year where they go next."""
    query = select(Enrollment.id).where(Enrollment.academic_year_id == year_id, Enrollment.outcome.is_not(None))
    return db.scalar(query.limit(1)) is not None


def has_records(db: Session, year_id: UUID) -> bool:
    """§9.5. Registers and results are added here with their modules."""
    kinds = (ClassSubject, ClassTeacher, Enrollment, TeachingConfirmation)
    return any(db.scalar(select(k.id).where(k.academic_year_id == year_id).limit(1)) is not None for k in kinds)
