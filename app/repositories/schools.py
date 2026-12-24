from collections import defaultdict
from collections.abc import Collection
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Role, School, SchoolStatus, User, UserStatus
from app.schemas.schools import SchoolCounts, SchoolQuery


def lock(db: Session, school_id: UUID) -> School | None:
    """Reads the school again and holds the row until the commit. Take it before locking a user.

    Needed wherever something must fit the school's code, type or status, such as registering its first student.
    """
    query = select(School).where(School.id == school_id).with_for_update(key_share=True)
    return db.scalar(query, execution_options={"populate_existing": True})


def search(db: Session, q: SchoolQuery) -> tuple[list[School], int]:
    query = select(School)
    if q.search:
        query = query.where(
            or_(School.name.icontains(q.search, autoescape=True), School.code.icontains(q.search, autoescape=True))
        )
    if q.status:
        query = query.where(School.status == q.status)
    if q.school_type:
        query = query.where(School.school_type == q.school_type)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    page = query.order_by(func.lower(School.name), School.id).offset(q.offset).limit(q.page_size)
    return list(db.scalars(page)), total


def counts(db: Session, school_ids: Collection[UUID]) -> dict[UUID, SchoolCounts]:
    """Active people in each school."""
    query = select(User.school_id, User.role, func.count()).group_by(User.school_id, User.role)
    found: dict[UUID, SchoolCounts] = defaultdict(SchoolCounts)
    for school_id, role, n in db.execute(query.where(User.school_id.in_(school_ids), User.status == UserStatus.ACTIVE)):
        name = {Role.STUDENT: "students", Role.TEACHER: "teachers", Role.SCHOOL_ADMIN: "active_admins"}[role]
        setattr(found[school_id], name, n)
    return found


def has_students(db: Session, school_id: UUID) -> bool:
    query = select(User.id).where(User.school_id == school_id, User.role == Role.STUDENT)
    return db.scalar(query.limit(1)) is not None


def number_by_status(db: Session) -> dict[SchoolStatus, int]:
    return dict(db.execute(select(School.status, func.count()).group_by(School.status)).all())


def active(db: Session) -> list[School]:
    query = select(School).where(School.status == SchoolStatus.ACTIVE)
    return list(db.scalars(query.order_by(func.lower(School.name), School.id)))
