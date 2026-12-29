from uuid import UUID

from fastapi import Response
from fastapi.responses import JSONResponse
from sqlalchemy import Select
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.csv_file import csv_response
from app.core.idempotency import Once
from app.models import AcademicYear, ClassSubject, SchoolClass, TeacherAssignment, User
from app.repositories import calendar, people, teaching
from app.repositories import classes as repository
from app.repositories.paging import one_page
from app.schemas.classes import (
    ClassCreate,
    ClassData,
    ClassFilter,
    ClassQuery,
    ClassSubjectCreate,
    ClassSubjectData,
    ClassSubjectQuery,
    ClassTeacherUpdate,
    ClassUpdate,
    MyClass,
    MyClassRef,
    MySubject,
    PersonRef,
    SubjectTeacherUpdate,
    TeacherRef,
)
from app.schemas.common import DataResponse, Named, PageResponse
from app.services import access, classes
from app.services import teaching as teaching_service


def _rows(db: Session, rows: list[SchoolClass], year: AcademicYear | None) -> list[ClassData]:
    ids = [r.id for r in rows]
    sizes = people.class_sizes(db, ids, year)
    leads = teaching.class_teachers(db, ids, [year.id]) if year else {}

    def one(r: SchoolClass) -> ClassData:
        teacher = year and leads.get((r.id, year.id))
        return ClassData(
            id=r.id,
            name=r.name,
            division=r.division,
            level=r.level,
            section=r.section,
            student_count=sizes.get(r.id, 0),
            class_teacher=teacher and PersonRef(id=teacher.id, display_name=teacher.user.display_name),
            academic_year=year.name if year else "",
            status=r.status,
        )

    return [one(r) for r in rows]


def _one(db: Session, user: User, row: SchoolClass, year_id: UUID | None = None) -> DataResponse[ClassData]:
    return DataResponse(data=_rows(db, [row], classes.year_or_active(db, user, year_id))[0])


def _find(db: Session, user: User, query: ClassFilter) -> tuple[Select[tuple[SchoolClass]], AcademicYear | None]:
    year = classes.year_or_active(db, user, query.academic_year_id)
    divisions, only = access.readable_divisions(db, user), access.own_class_ids(db, user)
    return repository.classes(user.school_id, divisions, query, year, only), year


def index(db: Session, user: User, query: ClassQuery) -> PageResponse[ClassData]:
    found, year = _find(db, user, query)
    rows, total = one_page(db, found, query)
    return PageResponse(data=_rows(db, rows, year), pagination=query.pagination(total))


def export(db: Session, admin: User, query: ClassFilter, trail: Trail) -> Response:
    found, year = _find(db, admin, query)
    items = _rows(db, list(db.scalars(found)), year)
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


def show(db: Session, user: User, class_id: UUID, year_id: UUID | None) -> DataResponse[ClassData]:
    return _one(db, user, classes.get(db, user, class_id), year_id)


def create(db: Session, admin: User, body: ClassCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: _one(db, admin, classes.create(db, admin, body, trail)))


def update(db: Session, admin: User, class_id: UUID, body: ClassUpdate, trail: Trail) -> DataResponse[ClassData]:
    answer = _one(db, admin, classes.update(db, admin, class_id, body, trail))
    db.commit()
    return answer


def _subjects(db: Session, rows: list[ClassSubject]) -> list[ClassSubjectData]:
    now = teaching.assignments(db, [r.id for r in rows])

    def teacher(a: TeacherAssignment | None) -> TeacherRef | None:
        t = a and a.teacher
        return t and TeacherRef(id=t.id, display_name=t.user.display_name, staff_number=t.staff_number)

    return [
        ClassSubjectData(
            id=r.id,
            subject=Named.model_validate(r.subject),
            teacher=teacher(now.get(r.id)),
            teacher_assignment_id=now[r.id].id if r.id in now else None,
        )
        for r in rows
    ]


def subjects(db: Session, user: User, class_id: UUID, query: ClassSubjectQuery) -> PageResponse[ClassSubjectData]:
    school_class = classes.get(db, user, class_id)
    year = classes.year_or_active(db, user, query.academic_year_id)
    rows, total = one_page(db, repository.class_subjects([school_class.id], year.id), query) if year else ([], 0)
    return PageResponse(data=_subjects(db, rows), pagination=query.pagination(total))


def set_class_teacher(
    db: Session, admin: User, class_id: UUID, body: ClassTeacherUpdate, trail: Trail
) -> DataResponse[ClassData]:
    year_id = body.academic_year_id
    row = teaching_service.set_class_teacher(db, admin, class_id, body.teacher_id, year_id, trail)
    answer = _one(db, admin, row, year_id)
    db.commit()
    return answer


def set_subject_teacher(
    db: Session, admin: User, class_subject_id: UUID, body: SubjectTeacherUpdate, trail: Trail
) -> DataResponse[ClassSubjectData]:
    item = teaching_service.set_subject_teacher(db, admin, class_subject_id, body.teacher_id, trail)
    answer = DataResponse(data=_subjects(db, [item])[0])
    db.commit()
    return answer


def mine(db: Session, teacher: User) -> DataResponse[list[MyClass]]:
    taught = access.own_classes(db, teacher)
    sizes = people.class_sizes(db, [t.school_class.id for t in taught], calendar.active(db, teacher.school_id))
    return DataResponse(
        data=[
            MyClass(
                school_class=MyClassRef(
                    id=t.school_class.id,
                    name=t.school_class.name,
                    division=t.school_class.division,
                    student_count=sizes.get(t.school_class.id, 0),
                ),
                is_class_teacher=t.is_class_teacher,
                subjects=[
                    MySubject(
                        class_subject_id=a.class_subject_id,
                        teacher_assignment_id=a.id,
                        subject=Named.model_validate(a.class_subject.subject),
                    )
                    for a in t.assignments
                ],
            )
            for t in taught
        ]
    )


def add_subject(db: Session, admin: User, body: ClassSubjectCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: DataResponse(data=_subjects(db, [classes.add_subject(db, admin, body, trail)])[0]))
