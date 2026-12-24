from uuid import UUID

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.idempotency import Once
from app.models import School, SchoolStatus
from app.repositories import calendar
from app.repositories import schools as repository
from app.schemas.common import DataResponse, Named, PageResponse
from app.schemas.schools import SchoolCounts, SchoolCreate, SchoolDetail, SchoolItem, SchoolQuery, SchoolUpdate
from app.services import schools


def _item(school: School, counts: SchoolCounts) -> dict:
    names = ("id", "name", "code", "school_type", "status", "created_at")
    return {name: getattr(school, name) for name in names} | {"counts": counts}


def _detail(db: Session, school: School) -> DataResponse[SchoolDetail]:
    counts = repository.counts(db, [school.id])[school.id]
    year = calendar.active(db, school.id)
    return DataResponse(
        data=SchoolDetail(
            **_item(school, counts),
            address=school.address,
            phone=school.phone,
            email=school.email,
            active_academic_year=year and Named.model_validate(year),
        )
    )


def index(db: Session, query: SchoolQuery) -> PageResponse[SchoolItem]:
    rows, total = repository.search(db, query)
    counts = repository.counts(db, [s.id for s in rows])
    return PageResponse(data=[SchoolItem(**_item(s, counts[s.id])) for s in rows], pagination=query.pagination(total))


def show(db: Session, school_id: UUID) -> DataResponse[SchoolDetail]:
    return _detail(db, schools.get(db, school_id))


def create(db: Session, body: SchoolCreate, once: Once, trail: Trail) -> JSONResponse:
    return once.run(lambda: _detail(db, schools.create(db, body, trail)))


def update(db: Session, school_id: UUID, body: SchoolUpdate, trail: Trail) -> DataResponse[SchoolDetail]:
    answer = _detail(db, schools.update(db, school_id, body, trail))
    db.commit()
    return answer


def set_status(db: Session, school_id: UUID, status: SchoolStatus, trail: Trail) -> DataResponse[SchoolDetail]:
    answer = _detail(db, schools.set_status(db, school_id, status, trail))
    db.commit()
    return answer
