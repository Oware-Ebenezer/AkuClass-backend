from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.csv_file import csv_response
from app.core.idempotency import Once
from app.core.permissions import managed_divisions
from app.models import AcademicYear, ClassSubject, SchoolClass, User
from app.repositories import classes as repository
from app.repositories import people
from app.repositories.paging import one_page
from app.schemas.classes import (
    ClassCreate,
    ClassData,
    ClassFilter,
    ClassQuery,
    ClassSubjectCreate,
    ClassSubjectData,
    ClassSubjectQuery,
    ClassUpdate,
)
from app.schemas.common import DataResponse, Named, PageResponse
from app.services import classes


def _data(row: SchoolClass, year: AcademicYear | None, sizes: dict[UUID, int]) -> ClassData:
    return ClassData(
        id=row.id,
        name=row.name,
        division=row.division,
        level=row.level,
        section=row.section,
        student_count=sizes.get(row.id, 0),
        class_teacher=None,  # comes with class teachers (backlog B5)
        academic_year=year.name if year else "",
        status=row.status,
    )


def _one(db: Session, admin: User, row: SchoolClass, year_id: UUID | None = None) -> DataResponse[ClassData]:
    year = classes.year_or_active(db, admin, year_id)
    return DataResponse(data=_data(row, year, people.class_sizes(db, [row.id], year)))


def index(db: Session, admin: User, query: ClassQuery) -> PageResponse[ClassData]:
    year = classes.year_or_active(db, admin, query.academic_year_id)
    rows, total = one_page(db, repository.classes(admin.school_id, managed_divisions(admin), query), query)
    sizes = people.class_sizes(db, [r.id for r in rows], year)
    return PageResponse(data=[_data(r, year, sizes) for r in rows], pagination=query.pagination(total))


def export(db: Session, admin: User, query: ClassFilter, trail: Trail) -> Response:
    year = classes.year_or_active(db, admin, query.academic_year_id)
    rows = list(db.scalars(repository.classes(admin.school_id, managed_divisions(admin), query)))
    sizes = people.class_sizes(db, [r.id for r in rows], year)
    items = [_data(r, year, sizes) for r in rows]
    trail.success(db)
    db.commit()
    return csv_response(
        ["Class", "Level", "Section", "Division", "Class Teacher", "Students", "Academic Year", "Status"],
        [
            [
                c.name,
                c.level,
                c.section,
                c.division,
                c.class_teacher and c.class_teacher.display_name,
                c.student_count,
                c.academic_year,
                c.status,
            ]
            for c in items
        ],
    )


def show(db: Session, admin: User, class_id: UUID, year_id: UUID | None) -> DataResponse[ClassData]:
    return _one(db, admin, classes.get(db, admin, class_id), year_id)


def create(db: Session, admin: User, body: ClassCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: _one(db, admin, classes.create(db, admin, body, trail)))


def update(db: Session, admin: User, class_id: UUID, body: ClassUpdate, trail: Trail) -> DataResponse[ClassData]:
    answer = _one(db, admin, classes.update(db, admin, class_id, body, trail))
    db.commit()
    return answer


def _taken(item: ClassSubject) -> ClassSubjectData:
    """Its teacher comes with teachers (backlog B5)."""
    return ClassSubjectData(
        id=item.id, subject=Named.model_validate(item.subject), teacher=None, teacher_assignment_id=None
    )


def subjects(db: Session, admin: User, class_id: UUID, query: ClassSubjectQuery) -> PageResponse[ClassSubjectData]:
    school_class = classes.get(db, admin, class_id)
    year = classes.year_or_active(db, admin, query.academic_year_id)
    rows, total = one_page(db, repository.class_subjects([school_class.id], year.id), query) if year else ([], 0)
    return PageResponse(data=[_taken(r) for r in rows], pagination=query.pagination(total))


def add_subject(db: Session, admin: User, body: ClassSubjectCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: DataResponse(data=_taken(classes.add_subject(db, admin, body, trail))))
