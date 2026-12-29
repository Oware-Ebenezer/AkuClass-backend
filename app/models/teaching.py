"""Who teaches what in one academic year (contract §9.11 and §9.25)."""

from datetime import date
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps, choice
from app.models.classes import ClassSubject
from app.models.people import Teacher


class ClassTeacher(Timestamps, Base):
    __tablename__ = "class_teachers"
    __table_args__ = (UniqueConstraint("class_id", "academic_year_id", name="uq_class_teachers"),)

    class_id: Mapped[UUID] = mapped_column(ForeignKey("classes.id"))
    teacher_id: Mapped[UUID] = mapped_column(ForeignKey("teachers.id"), index=True)
    academic_year_id: Mapped[UUID] = mapped_column(ForeignKey("academic_years.id"), index=True)

    teacher: Mapped[Teacher] = relationship(lazy="joined", innerjoin=True)


class TeachingConfirmation(Timestamps, Base):
    """The teachers and subjects of a class were confirmed for a year, even if nobody was chosen (§10.21)."""

    __tablename__ = "teaching_confirmations"
    __table_args__ = (UniqueConstraint("class_id", "academic_year_id", name="uq_teaching_confirmations"),)

    class_id: Mapped[UUID] = mapped_column(ForeignKey("classes.id"))
    academic_year_id: Mapped[UUID] = mapped_column(ForeignKey("academic_years.id"), index=True)


class TeacherAssignmentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class TeacherAssignment(Timestamps, Base):
    """Ended when another teacher takes over. It stays ACTIVE when the year closes, so it still shows who taught."""

    __tablename__ = "teacher_assignments"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="dates"),
        CheckConstraint("(status = 'ENDED') = (end_date IS NOT NULL)", name="ended"),
        Index(
            "uq_teacher_assignments_active", "class_subject_id", unique=True, postgresql_where=text("status = 'ACTIVE'")
        ),
    )

    teacher_id: Mapped[UUID] = mapped_column(ForeignKey("teachers.id"), index=True)
    class_subject_id: Mapped[UUID] = mapped_column(ForeignKey("class_subjects.id"), index=True)
    academic_year_id: Mapped[UUID] = mapped_column(ForeignKey("academic_years.id"), index=True)
    start_date: Mapped[date]
    end_date: Mapped[date | None]
    status: Mapped[TeacherAssignmentStatus] = mapped_column(
        choice(TeacherAssignmentStatus, "status"), default=TeacherAssignmentStatus.ACTIVE
    )

    teacher: Mapped[Teacher] = relationship(lazy="joined", innerjoin=True)
    class_subject: Mapped[ClassSubject] = relationship(lazy="joined", innerjoin=True)
