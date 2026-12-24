from uuid import UUID

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import Trail
from app.core.idempotency import Once
from app.models import User, UserStatus
from app.schemas.accounts import Account, AccountData
from app.schemas.common import DataResponse
from app.schemas.schools import AdminCreate, AdminData, AdminUpdate, AdminWithAccount
from app.services import school_admins


def _answer(admin: User) -> DataResponse[AdminData]:
    return DataResponse(data=AdminData.model_validate(admin))


def index(db: Session, school_id: UUID) -> DataResponse[list[AdminData]]:
    return DataResponse(data=[AdminData.model_validate(a) for a in school_admins.of_school(db, school_id)])


def create(db: Session, school_id: UUID, body: AdminCreate, once: Once, trail: Trail) -> JSONResponse:
    def with_password(stored: dict, repeat: bool) -> DataResponse[AdminWithAccount]:
        admin, password = school_admins.issue_first_password(db, UUID(stored["data"]["id"]), repeat, trail)
        account = Account(username=admin.email, temporary_password=password)
        return DataResponse(data=AdminWithAccount(admin=AdminData.model_validate(admin), account=account))

    return once.run(lambda: _answer(school_admins.create(db, school_id, body, trail)), finish=with_password)


def update(db: Session, user_id: UUID, body: AdminUpdate, trail: Trail) -> DataResponse[AdminData]:
    admin = school_admins.update(db, user_id, body, trail)
    db.commit()
    return _answer(admin)


def set_status(db: Session, user_id: UUID, status: UserStatus, trail: Trail) -> DataResponse[AdminData]:
    admin = school_admins.set_status(db, user_id, status, trail)
    db.commit()
    return _answer(admin)


def reset_password(db: Session, user_id: UUID, trail: Trail) -> DataResponse[AccountData]:
    admin, password = school_admins.reset_password(db, user_id, trail)
    db.commit()
    return DataResponse(data=AccountData(account=Account(username=admin.email, temporary_password=password)))
