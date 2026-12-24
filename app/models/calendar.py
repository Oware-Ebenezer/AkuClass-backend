"""Contract §9.5 and §9.6. The rules that need more than one row are in app/services/calendar.py."""

from datetime import date
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps, choice


class PeriodStatus(StrEnum):
    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Division(StrEnum):
    JHS = "JHS"
    SHS = "SHS"


class AcademicYear(Timestamps, Base):
    __tablename__ = "academic_years"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="dates"),
        Index("uq_academic_years_name", "school_id", func.lower(text("name")), unique=True),
        Index("uq_academic_years_active", "school_id", unique=True, postgresql_where=text("status = 'ACTIVE'")),
    )

    school_id: Mapped[UUID] = mapped_column(ForeignKey("schools.id"))
    name: Mapped[str] = mapped_column(String(60))
    start_date: Mapped[date]
    end_date: Mapped[date]
    status: Mapped[PeriodStatus] = mapped_column(choice(PeriodStatus, "status"), default=PeriodStatus.PLANNED)

    terms: Mapped[list[Term]] = relationship(
        back_populates="year", cascade="all, delete-orphan", lazy="selectin", order_by="Term.division, Term.sequence"
    )


class Term(Timestamps, Base):
    __tablename__ = "terms"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="dates"),
        UniqueConstraint("academic_year_id", "division", "sequence"),
        Index(
            "uq_terms_active",
            "academic_year_id",
            "division",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    academic_year_id: Mapped[UUID] = mapped_column(ForeignKey("academic_years.id"))
    division: Mapped[Division] = mapped_column(choice(Division, "division"))
    name: Mapped[str] = mapped_column(String(60))
    sequence: Mapped[int]
    start_date: Mapped[date]
    end_date: Mapped[date]
    status: Mapped[PeriodStatus] = mapped_column(choice(PeriodStatus, "status"), default=PeriodStatus.PLANNED)

    year: Mapped[AcademicYear] = relationship(back_populates="terms")
