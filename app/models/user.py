"""Contract §9.2. Emails and usernames are stored in small letters."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps, choice
from app.models.school import School, SchoolStatus


class Role(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    SCHOOL_ADMIN = "SCHOOL_ADMIN"
    TEACHER = "TEACHER"
    STUDENT = "STUDENT"


class Scope(StrEnum):
    JHS = "JHS"
    SHS = "SHS"
    BOTH = "BOTH"


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    SUSPENDED = "SUSPENDED"


class User(Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("(role = 'SUPER_ADMIN') = (school_id IS NULL)", name="school_by_role"),
        CheckConstraint("(role = 'SCHOOL_ADMIN') = (administrative_scope IS NOT NULL)", name="scope_by_role"),
        CheckConstraint("(role = 'STUDENT') = (username IS NOT NULL)", name="username_by_role"),
        CheckConstraint("role = 'STUDENT' OR email IS NOT NULL", name="email_by_role"),
        # Only emails contain @, so a username can never equal someone else's email (§6.2).
        CheckConstraint("email = lower(email) AND strpos(email, '@') > 1", name="email_form"),
        CheckConstraint("username = lower(username) AND strpos(username, '@') = 0", name="username_form"),
    )

    school_id: Mapped[UUID | None] = mapped_column(ForeignKey("schools.id"), index=True)
    role: Mapped[Role] = mapped_column(choice(Role, "role"))
    administrative_scope: Mapped[Scope | None] = mapped_column(choice(Scope, "administrative_scope"))
    status: Mapped[UserStatus] = mapped_column(choice(UserStatus, "status"), default=UserStatus.ACTIVE)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    username: Mapped[str | None] = mapped_column(String(100), unique=True)
    first_name: Mapped[str] = mapped_column(String(80))
    other_names: Mapped[str | None] = mapped_column(String(80))
    last_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(200))
    must_change_password: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None]

    school: Mapped[School | None] = relationship(lazy="joined")

    @property
    def display_name(self) -> str:
        return " ".join(filter(None, (self.first_name, self.other_names, self.last_name)))

    @property
    def may_sign_in(self) -> bool:
        return self.status == UserStatus.ACTIVE and (self.school is None or self.school.status == SchoolStatus.ACTIVE)
