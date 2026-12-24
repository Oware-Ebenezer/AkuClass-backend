from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.schemas.common import PageQuery


def one_page[T](db: Session, query: Select[tuple[T]], page: PageQuery) -> tuple[list[T], int]:
    """The rows of one page, and how many there are in all. `query` must be ordered to the last row."""
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    return list(db.scalars(query.offset(page.offset).limit(page.page_size))), total
