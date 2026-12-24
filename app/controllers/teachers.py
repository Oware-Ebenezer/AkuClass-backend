from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.csv_file import csv_response
from app.core.idempotency import Once
from app.models import Teacher, User, UserStatus
from app.repositories import calendar
from app.repositories import people as repository
from app.repositories.paging import one_page
from app.schemas.accounts import Account, AccountData
from app.schemas.common import DataResponse, Named, PageResponse
from app.schemas.people import (
    TeacherCreate,
    TeacherDetail,
    TeacherFilter,
    TeacherItem,
    TeacherQuery,
    TeacherUpdate,
    TeacherWithAccount,
)
from app.services import teachers


def _item(t: Teacher) -> dict:
    """What a teacher teaches comes with teacher assignments (backlog B5)."""
    of_user = ("display_name", "first_name", "other_names", "last_name", "email", "status")
    return {
        "id": t.id,
        "staff_number": t.staff_number,
        "phone": t.phone,
        "photo_url": None,
        "level": None,
        "subjects": [],
        "classes": [],
        **{name: getattr(t.user, name) for name in of_user},
    }


def _detail(db: Session, t: Teacher) -> TeacherDetail:
    year = calendar.active(db, t.school_id)
    return TeacherDetail(**_item(t), assignments=[], academic_year=year.name if year else "")


def index(db: Session, admin: User, query: TeacherQuery) -> PageResponse[TeacherItem]:
    rows, total = one_page(db, repository.teachers(admin.school_id, query), query)
    return PageResponse(data=[TeacherItem(**_item(t)) for t in rows], pagination=query.pagination(total))


def export(db: Session, admin: User, query: TeacherFilter, trail: Trail) -> Response:
    items = [_item(t) for t in db.scalars(repository.teachers(admin.school_id, query))]
    trail.success(db)
    db.commit()
    return csv_response(
        ["Staff No.", "Name", "Email", "Phone", "Level", "Subjects", "Classes", "Status"],
        [
            [
                t["staff_number"],
                t["display_name"],
                t["email"],
                t["phone"],
                t["level"],
                "; ".join(t["subjects"]),
                "; ".join(c.name for c in t["classes"]),
                t["status"],
            ]
            for t in items
        ],
    )


def show(db: Session, admin: User, teacher_id: UUID) -> DataResponse[TeacherDetail]:
    return DataResponse(data=_detail(db, teachers.get(db, admin, teacher_id)))


def create(db: Session, admin: User, body: TeacherCreate, once: Once, trail: Trail) -> JSONResponse:
    def save() -> DataResponse[Named]:
        teacher = teachers.create(db, admin, body, trail)
        return DataResponse(data=Named(id=teacher.id, name=teacher.staff_number))

    def with_password(stored: dict, repeat: bool) -> DataResponse[TeacherWithAccount]:
        teacher, password = teachers.first_password(db, admin, UUID(stored["data"]["id"]), repeat, trail)
        account = Account(username=teacher.user.email, temporary_password=password)
        return DataResponse(data=TeacherWithAccount(teacher=_detail(db, teacher), account=account))

    return once.run(save, finish=with_password)


def update(
    db: Session, admin: User, teacher_id: UUID, body: TeacherUpdate, trail: Trail
) -> DataResponse[TeacherDetail]:
    answer = DataResponse(data=_detail(db, teachers.update(db, admin, teacher_id, body, trail)))
    db.commit()
    return answer


def set_status(
    db: Session, admin: User, teacher_id: UUID, status: UserStatus, trail: Trail
) -> DataResponse[TeacherDetail]:
    answer = DataResponse(data=_detail(db, teachers.set_status(db, admin, teacher_id, status, trail)))
    db.commit()
    return answer


def reset_password(db: Session, admin: User, teacher_id: UUID, trail: Trail) -> DataResponse[AccountData]:
    teacher, password = teachers.reset_password(db, admin, teacher_id, trail)
    account = Account(username=teacher.user.email, temporary_password=password)
    db.commit()
    return DataResponse(data=AccountData(account=account))
