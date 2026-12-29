"""Contract §9.3, §9.4 and §9.8. Names, email and status are those of the linked user."""

from datetime import date
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps, choice
from app.models.calendar import AcademicYear
from app.models.classes import SchoolClass
from app.models.user import User


class Gender(StrEnum):
    MALE = "MALE"
    FEMALE = "FEMALE"


class Student(Timestamps, Base):
    __tablename__ = "students"
    __table_args__ = (
        # Without spaces, as in the username (§6.9): "AKC 12" and "AKC12" are the same number.
        Index(
            "uq_students_admission_number",
            "school_id",
            func.lower(func.replace(text("admission_number"), text("' '"), text("''"))),
            unique=True,
        ),
        CheckConstraint("date_of_birth < admission_date", name="dates"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    school_id: Mapped[UUID] = mapped_column(ForeignKey("schools.id"))
    admission_number: Mapped[str] = mapped_column(String(40))
    date_of_birth: Mapped[date]
    gender: Mapped[Gender] = mapped_column(choice(Gender, "gender"))
    phone: Mapped[str | None] = mapped_column(String(20))
    address: Mapped[str | None] = mapped_column(String(300))
    admission_date: Mapped[date]
    guardian_name: Mapped[str] = mapped_column(String(150))
    guardian_relationship: Mapped[str | None] = mapped_column(String(80))
    guardian_phone: Mapped[str] = mapped_column(String(20))
    guardian_email: Mapped[str | None] = mapped_column(String(254))
    guardian_address: Mapped[str | None] = mapped_column(String(300))

    user: Mapped[User] = relationship(lazy="joined", innerjoin=True)


class Teacher(Timestamps, Base):
    __tablename__ = "teachers"
    __table_args__ = (Index("uq_teachers_staff_number", "school_id", func.lower(text("staff_number")), unique=True),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    school_id: Mapped[UUID] = mapped_column(ForeignKey("schools.id"))
    staff_number: Mapped[str] = mapped_column(String(40))
    phone: Mapped[str] = mapped_column(String(20))

    user: Mapped[User] = relationship(lazy="joined", innerjoin=True)


class EnrollmentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class Outcome(StrEnum):
    PROMOTED = "PROMOTED"
    REPEATED = "REPEATED"
    COMPLETED = "COMPLETED"
    LEFT = "LEFT"


class Enrollment(Timestamps, Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="dates"),
        CheckConstraint("(status = 'ENDED') = (end_date IS NOT NULL)", name="ended"),
        Index(
            "uq_enrollments_active",
            "student_id",
            "academic_year_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(None, "student_id"),
    )

    student_id: Mapped[UUID] = mapped_column(ForeignKey("students.id"))
    class_id: Mapped[UUID] = mapped_column(ForeignKey("classes.id"), index=True)
    academic_year_id: Mapped[UUID] = mapped_column(ForeignKey("academic_years.id"), index=True)
    start_date: Mapped[date]
    end_date: Mapped[date | None]
    status: Mapped[EnrollmentStatus] = mapped_column(
        choice(EnrollmentStatus, "status"), default=EnrollmentStatus.ACTIVE
    )
    # Decided while the next year is prepared. Shown to others only once it took effect: `final_outcome`.
    outcome: Mapped[Outcome | None] = mapped_column(choice(Outcome, "outcome"))
    next_class_id: Mapped[UUID | None] = mapped_column(ForeignKey("classes.id"))

    student: Mapped[Student] = relationship()
    school_class: Mapped[SchoolClass] = relationship(foreign_keys=[class_id], lazy="joined", innerjoin=True)
    year: Mapped[AcademicYear] = relationship(lazy="joined", innerjoin=True)

    @property
    def final_outcome(self) -> Outcome | None:
        """An enrollment ends when the next year opens, and its outcome takes effect then (§9.8)."""
        return self.outcome if self.status == EnrollmentStatus.ENDED else None
