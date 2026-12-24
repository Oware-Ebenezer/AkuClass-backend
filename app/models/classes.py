"""Contract §9.7, §9.9 and §9.10."""

from enum import StrEnum
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps, choice
from app.models.calendar import Division


class RecordStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class ClassLevel(StrEnum):
    JHS_1 = "JHS 1"
    JHS_2 = "JHS 2"
    JHS_3 = "JHS 3"
    SHS_1 = "SHS 1"
    SHS_2 = "SHS 2"
    SHS_3 = "SHS 3"

    @property
    def division(self) -> Division:
        return Division(self.value[:3])


class SchoolClass(Timestamps, Base):
    __tablename__ = "classes"
    __table_args__ = (Index("uq_classes_name", "school_id", func.lower(text("name")), unique=True),)

    school_id: Mapped[UUID] = mapped_column(ForeignKey("schools.id"))
    name: Mapped[str] = mapped_column(String(60))
    level: Mapped[ClassLevel] = mapped_column(choice(ClassLevel, "level"))
    section: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[RecordStatus] = mapped_column(choice(RecordStatus, "status"), default=RecordStatus.ACTIVE)

    @property
    def division(self) -> Division:
        return self.level.division


class SubjectCategory(StrEnum):
    CORE = "CORE"
    SCIENCE = "SCIENCE"
    BUSINESS = "BUSINESS"
    GENERAL_ARTS = "GENERAL_ARTS"
    VISUAL_ARTS = "VISUAL_ARTS"
    HOME_ECONOMICS = "HOME_ECONOMICS"
    AGRICULTURE = "AGRICULTURE"
    TECHNICAL = "TECHNICAL"


class Subject(Timestamps, Base):
    """Belongs to one division. A subject taught in both is entered once for each (§9.9)."""

    __tablename__ = "subjects"
    __table_args__ = (
        Index("uq_subjects_name", "school_id", "level", func.lower(text("name")), unique=True),
        Index("uq_subjects_code", "school_id", "level", func.lower(text("code")), unique=True),
    )

    school_id: Mapped[UUID] = mapped_column(ForeignKey("schools.id"))
    name: Mapped[str] = mapped_column(String(100))
    code: Mapped[str | None] = mapped_column(String(12))
    description: Mapped[str | None] = mapped_column(String(500))
    level: Mapped[Division] = mapped_column(choice(Division, "level"))
    category: Mapped[SubjectCategory] = mapped_column(choice(SubjectCategory, "category"))
    status: Mapped[RecordStatus] = mapped_column(choice(RecordStatus, "status"), default=RecordStatus.ACTIVE)


class ClassSubject(Timestamps, Base):
    """Its `status` (§9.10) comes with the decision on removing a subject from a class (backlog D6)."""

    __tablename__ = "class_subjects"
    __table_args__ = (UniqueConstraint("class_id", "subject_id", "academic_year_id", name="uq_class_subjects"),)

    class_id: Mapped[UUID] = mapped_column(ForeignKey("classes.id"))
    subject_id: Mapped[UUID] = mapped_column(ForeignKey("subjects.id"), index=True)
    academic_year_id: Mapped[UUID] = mapped_column(ForeignKey("academic_years.id"), index=True)

    subject: Mapped[Subject] = relationship(lazy="joined")
