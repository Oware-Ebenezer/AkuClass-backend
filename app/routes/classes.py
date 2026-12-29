"""Contract §10.4 and §10.5, without students. A teacher reads their own classes (§7.6)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.controllers import classes, subjects
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.idempotency import SaveOnce
from app.core.permissions import OnlyTeacher, SchoolAdmin, SchoolStaff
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
    SubjectCreate,
    SubjectDetail,
    SubjectFilter,
    SubjectItem,
    SubjectQuery,
    SubjectTeacherUpdate,
    SubjectUpdate,
)
from app.schemas.common import DataResponse, PageResponse

router = APIRouter()
CLASSES, SUBJECTS = ["Classes"], ["Subjects"]


class ClassExport(ClassFilter):
    format: Literal["csv"] = "csv"


class SubjectExport(SubjectFilter):
    format: Literal["csv"] = "csv"


@router.get("/classes", tags=CLASSES)
def list_classes(user: SchoolStaff, db: Db, query: Annotated[ClassQuery, Query()]) -> PageResponse[ClassData]:
    return classes.index(db, user, query)


@router.post(
    "/classes",
    tags=CLASSES,
    status_code=201,
    response_model=DataResponse[ClassData],
    dependencies=[audited("class.create")],
)
def create_class(admin: SchoolAdmin, body: ClassCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return classes.create(db, admin, body, once, trail)


@router.get("/classes/export", tags=CLASSES, response_class=Response, dependencies=[audited("class.export")])
def export_classes(admin: SchoolAdmin, db: Db, query: Annotated[ClassExport, Query()], trail: CurrentTrail) -> Response:
    return classes.export(db, admin, query, trail)


@router.get("/classes/{class_id}", tags=CLASSES)
def show_class(
    user: SchoolStaff, class_id: UUID, db: Db, academic_year_id: UUID | None = None
) -> DataResponse[ClassData]:
    return classes.show(db, user, class_id, academic_year_id)


@router.patch("/classes/{class_id}", tags=CLASSES, dependencies=[audited("class.update")])
def update_class(
    admin: SchoolAdmin, class_id: UUID, body: ClassUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[ClassData]:
    return classes.update(db, admin, class_id, body, trail)


@router.put("/classes/{class_id}/class-teacher", tags=CLASSES, dependencies=[audited("class.set_teacher")])
def set_class_teacher(
    admin: SchoolAdmin, class_id: UUID, body: ClassTeacherUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[ClassData]:
    return classes.set_class_teacher(db, admin, class_id, body, trail)


@router.get("/me/classes", tags=CLASSES)
def my_classes(teacher: OnlyTeacher, db: Db) -> DataResponse[list[MyClass]]:
    return classes.mine(db, teacher)


@router.get("/classes/{class_id}/subjects", tags=CLASSES)
def class_subjects(
    user: SchoolStaff, class_id: UUID, db: Db, query: Annotated[ClassSubjectQuery, Query()]
) -> PageResponse[ClassSubjectData]:
    return classes.subjects(db, user, class_id, query)


@router.post(
    "/class-subjects",
    tags=CLASSES,
    status_code=201,
    response_model=DataResponse[ClassSubjectData],
    dependencies=[audited("class_subject.create")],
)
def add_class_subject(
    admin: SchoolAdmin, body: ClassSubjectCreate, db: Db, once: SaveOnce, trail: CurrentTrail
) -> Response:
    return classes.add_subject(db, admin, body, once, trail)


@router.put(
    "/class-subjects/{class_subject_id}/teacher", tags=CLASSES, dependencies=[audited("class_subject.set_teacher")]
)
def set_subject_teacher(
    admin: SchoolAdmin, class_subject_id: UUID, body: SubjectTeacherUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[ClassSubjectData]:
    return classes.set_subject_teacher(db, admin, class_subject_id, body, trail)


@router.get("/subjects", tags=SUBJECTS)
def list_subjects(admin: SchoolAdmin, db: Db, query: Annotated[SubjectQuery, Query()]) -> PageResponse[SubjectItem]:
    return subjects.index(db, admin, query)


@router.post(
    "/subjects",
    tags=SUBJECTS,
    status_code=201,
    response_model=DataResponse[SubjectItem],
    dependencies=[audited("subject.create")],
)
def create_subject(admin: SchoolAdmin, body: SubjectCreate, db: Db, once: SaveOnce, trail: CurrentTrail) -> Response:
    return subjects.create(db, admin, body, once, trail)


@router.get("/subjects/export", tags=SUBJECTS, response_class=Response, dependencies=[audited("subject.export")])
def export_subjects(
    admin: SchoolAdmin, db: Db, query: Annotated[SubjectExport, Query()], trail: CurrentTrail
) -> Response:
    return subjects.export(db, admin, query, trail)


@router.get("/subjects/{subject_id}", tags=SUBJECTS)
def show_subject(admin: SchoolAdmin, subject_id: UUID, db: Db) -> DataResponse[SubjectDetail]:
    return subjects.show(db, admin, subject_id)


@router.patch("/subjects/{subject_id}", tags=SUBJECTS, dependencies=[audited("subject.update")])
def update_subject(
    admin: SchoolAdmin, subject_id: UUID, body: SubjectUpdate, db: Db, trail: CurrentTrail
) -> DataResponse[SubjectItem]:
    return subjects.update(db, admin, subject_id, body, trail)
