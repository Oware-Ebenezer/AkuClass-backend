from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.csv_file import csv_response
from app.core.idempotency import Once
from app.core.permissions import managed_divisions
from app.models import Subject, User
from app.repositories import calendar, teaching
from app.repositories import classes as repository
from app.repositories.paging import one_page
from app.schemas.classes import (
    SubjectCreate,
    SubjectDetail,
    SubjectFilter,
    SubjectItem,
    SubjectQuery,
    SubjectUpdate,
    TeacherRef,
)
from app.schemas.common import DataResponse, Named, PageResponse
from app.services import subjects


def _items(db: Session, admin: User, rows: list[Subject]) -> list[SubjectItem]:
    """`class_count` is for the active year, in the divisions the admin manages."""
    year = calendar.active(db, admin.school_id)
    counts = repository.class_counts(db, [s.id for s in rows], year.id, managed_divisions(admin)) if year else {}
    return [
        SubjectItem(
            id=s.id,
            name=s.name,
            code=s.code,
            level=s.level,
            category=s.category,
            description=s.description,
            class_count=counts.get(s.id, 0),
            status=s.status,
        )
        for s in rows
    ]


def _query(admin: User, query: SubjectFilter):
    return repository.subjects(admin.school_id, managed_divisions(admin), query)


def index(db: Session, admin: User, query: SubjectQuery) -> PageResponse[SubjectItem]:
    rows, total = one_page(db, _query(admin, query), query)
    return PageResponse(data=_items(db, admin, rows), pagination=query.pagination(total))


def export(db: Session, admin: User, query: SubjectFilter, trail: Trail) -> Response:
    items = _items(db, admin, list(db.scalars(_query(admin, query))))
    trail.success(db)
    db.commit()
    return csv_response(
        ["Code", "Subject", "Level", "Category", "Classes", "Status"],
        [[s.code, s.name, s.level, s.category, s.class_count, s.status] for s in items],
    )


def show(db: Session, admin: User, subject_id: UUID) -> DataResponse[SubjectDetail]:
    subject = subjects.get(db, admin, subject_id)
    year = calendar.active(db, admin.school_id)
    taking = repository.taking(db, subject.id, year.id, managed_divisions(admin)) if year else []
    item = _items(db, admin, [subject])[0]
    teachers = teaching.teachers_of_subject(db, subject.id, year.id, managed_divisions(admin)) if year else []
    return DataResponse(
        data=SubjectDetail(
            **item.model_dump(),
            classes=[Named.model_validate(c) for c in taking],
            teachers=[
                TeacherRef(id=t.id, display_name=t.user.display_name, staff_number=t.staff_number) for t in teachers
            ],
        )
    )


def create(db: Session, admin: User, body: SubjectCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: DataResponse(data=_items(db, admin, [subjects.create(db, admin, body, trail)])[0]))


def update(db: Session, admin: User, subject_id: UUID, body: SubjectUpdate, trail: Trail) -> DataResponse[SubjectItem]:
    answer = DataResponse(data=_items(db, admin, [subjects.update(db, admin, subject_id, body, trail)])[0])
    db.commit()
    return answer
