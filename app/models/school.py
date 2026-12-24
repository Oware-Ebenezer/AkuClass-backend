"""Contract §9.1."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps, choice


class SchoolType(StrEnum):
    JHS = "JHS"
    SHS = "SHS"
    JHS_SHS = "JHS_SHS"


class SchoolStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class School(Timestamps, Base):
    __tablename__ = "schools"
    __table_args__ = (CheckConstraint("code ~ '^[A-Z0-9]{3,10}$'", name="code_form"),)

    name: Mapped[str] = mapped_column(String(150))
    code: Mapped[str] = mapped_column(String(10), unique=True)
    school_type: Mapped[SchoolType] = mapped_column(choice(SchoolType, "school_type"))
    status: Mapped[SchoolStatus] = mapped_column(choice(SchoolStatus, "status"), default=SchoolStatus.ACTIVE)
    address: Mapped[str | None] = mapped_column(String(300))
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(254))
