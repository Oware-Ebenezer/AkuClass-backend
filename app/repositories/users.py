from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Role, User


def by_login(db: Session, login: str) -> User | None:
    """`login` is an email or a username, in small letters. Only emails contain @."""
    column = User.email if "@" in login else User.username
    return db.scalar(select(User).where(column == login))


def lock_all(db: Session, user_ids: Collection[UUID]) -> None:
    """Like `lock`, always in the same order."""
    query = select(User).where(User.id.in_(user_ids)).order_by(User.id).with_for_update(of=User, key_share=True)
    db.scalars(query, execution_options={"populate_existing": True}).all()


def lock(db: Session, user_id: UUID) -> User | None:
    """Reads the user again and holds the row until the commit.

    Everything that starts, renews or ends sessions takes this lock first. Otherwise a refresh running at the same
    moment as a password reset could leave a session alive.
    """
    query = select(User).where(User.id == user_id).with_for_update(of=User, key_share=True)
    return db.scalar(query, execution_options={"populate_existing": True})


def admins_of(db: Session, school_ids: Collection[UUID]) -> list[User]:
    query = select(User).where(User.role == Role.SCHOOL_ADMIN, User.school_id.in_(school_ids))
    return list(db.scalars(query.order_by(User.created_at, User.id)))
