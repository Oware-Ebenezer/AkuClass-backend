from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy import Select
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.csv_file import csv_response
from app.core.idempotency import Once
from app.core.permissions import managed_divisions, school_divisions
from app.models import AcademicYear, Scope, Teacher, User, UserStatus
from app.repositories import calendar, teaching
from app.repositories import people as repository
from app.repositories.paging import one_page
from app.repositories.teaching import Taught
from app.schemas.accounts import Account, AccountData
from app.schemas.common import DataResponse, Named, PageResponse
from app.schemas.people import (
    TeacherAssignmentItem,
    TeacherClassDetail,
    TeacherCreate,
    TeacherDetail,
    TeacherFilter,
    TeacherItem,
    TeacherQuery,
    TeacherUpdate,
    TeacherWithAccount,
)
from app.services import teachers
from app.services.classes import year_or_active


def _items(db: Session, admin: User, rows: list[Teacher], year: AcademicYear | None) -> list[dict]:
    """The level says where a teacher teaches in the whole school. Classes and subjects are those the admin may see."""
    of_user = ("display_name", "first_name", "other_names", "last_name", "email", "status")
    everywhere = school_divisions(admin.school.school_type)
    taught = teaching.classes_of(db, [t.id for t in rows], year and year.id, everywhere)
    mine = managed_divisions(admin)

    def one(t: Teacher) -> dict:
        divisions = {c.school_class.division for c in taught[t.id]}
        seen = [c for c in taught[t.id] if c.school_class.division in mine]
        return {
            "id": t.id,
            "staff_number": t.staff_number,
            "phone": t.phone,
            "photo_url": None,  # comes with files (backlog B13)
            "level": Scope.BOTH if len(divisions) > 1 else next((Scope(d.value) for d in divisions), None),
            "subjects": sorted({a.class_subject.subject.name for c in seen for a in c.assignments}),
            "classes": seen,
            **{name: getattr(t.user, name) for name in of_user},
        }

    return [one(t) for t in rows]


def _class(c: Taught) -> dict:
    return {"id": c.school_class.id, "name": c.school_class.name, "is_class_teacher": c.is_class_teacher}


def _detail(db: Session, admin: User, t: Teacher) -> TeacherDetail:
    """What they teach in the active year."""
    year = calendar.active(db, admin.school_id)
    [item] = _items(db, admin, [t], year)
    seen: list[Taught] = item.pop("classes")
    sizes = repository.class_sizes(db, [c.school_class.id for c in seen], year)
    name = year.name if year else ""
    return TeacherDetail(
        **item,
        classes=[
            TeacherClassDetail(
                **_class(c), division=c.school_class.division, student_count=sizes.get(c.school_class.id, 0)
            )
            for c in seen
        ],
        assignments=[
            TeacherAssignmentItem(
                id=a.id,
                subject=Named.model_validate(a.class_subject.subject),
                school_class=Named.model_validate(c.school_class),
                is_class_teacher=c.is_class_teacher,
                academic_year=name,
            )
            for c in seen
            for a in c.assignments
        ],
        academic_year=name,
    )


def _find(db: Session, admin: User, query: TeacherFilter) -> tuple[Select[tuple[Teacher]], AcademicYear | None]:
    year = year_or_active(db, admin, query.academic_year_id)
    active, everywhere = calendar.active(db, admin.school_id), school_divisions(admin.school.school_type)
    return repository.teachers(admin.school_id, everywhere, managed_divisions(admin), query, active, year), year


def index(db: Session, admin: User, query: TeacherQuery) -> PageResponse[TeacherItem]:
    found, year = _find(db, admin, query)
    rows, total = one_page(db, found, query)
    items = _items(db, admin, rows, year)
    data = [TeacherItem(**i | {"classes": [_class(c) for c in i["classes"]]}) for i in items]
    return PageResponse(data=data, pagination=query.pagination(total))


def export(db: Session, admin: User, query: TeacherFilter, trail: Trail) -> Response:
    found, year = _find(db, admin, query)
    items = _items(db, admin, list(db.scalars(found)), year)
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
                "; ".join(c.school_class.name for c in t["classes"]),
                t["status"],
            ]
            for t in items
        ],
    )


def show(db: Session, admin: User, teacher_id: UUID) -> DataResponse[TeacherDetail]:
    return DataResponse(data=_detail(db, admin, teachers.get(db, admin, teacher_id)))


def create(db: Session, admin: User, body: TeacherCreate, once: Once, trail: Trail) -> JSONResponse:
    def save() -> DataResponse[Named]:
        teacher = teachers.create(db, admin, body, trail)
        return DataResponse(data=Named(id=teacher.id, name=teacher.staff_number))

    def with_password(stored: dict, repeat: bool) -> DataResponse[TeacherWithAccount]:
        teacher, password = teachers.first_password(db, admin, UUID(stored["data"]["id"]), repeat, trail)
        account = Account(username=teacher.user.email, temporary_password=password)
        return DataResponse(data=TeacherWithAccount(teacher=_detail(db, admin, teacher), account=account))

    return once.run(save, finish=with_password)


def update(
    db: Session, admin: User, teacher_id: UUID, body: TeacherUpdate, trail: Trail
) -> DataResponse[TeacherDetail]:
    answer = DataResponse(data=_detail(db, admin, teachers.update(db, admin, teacher_id, body, trail)))
    db.commit()
    return answer


def set_status(
    db: Session, admin: User, teacher_id: UUID, status: UserStatus, trail: Trail
) -> DataResponse[TeacherDetail]:
    answer = DataResponse(data=_detail(db, admin, teachers.set_status(db, admin, teacher_id, status, trail)))
    db.commit()
    return answer


def reset_password(db: Session, admin: User, teacher_id: UUID, trail: Trail) -> DataResponse[AccountData]:
    teacher, password = teachers.reset_password(db, admin, teacher_id, trail)
    account = Account(username=teacher.user.email, temporary_password=password)
    db.commit()
    return DataResponse(data=AccountData(account=account))
