"""What a Super Admin sees of the whole platform (contract §10.12)."""

from collections import defaultdict

from sqlalchemy.orm import Session

from app.models import School, SchoolStatus, SchoolType, Scope, UserStatus
from app.repositories import calendar, schools, users
from app.schemas.common import Named
from app.schemas.platform import Attention, PlatformDashboard, SchoolTotals


def _reasons(school: School, scopes: list[Scope], has_year: bool) -> list[str]:
    reasons = [] if scopes else ["NO_ACTIVE_ADMIN"]
    if not has_year:
        reasons.append("NO_ACTIVE_YEAR")
    if scopes and school.school_type == SchoolType.JHS_SHS and Scope.BOTH not in scopes:
        reasons.append("NO_COMBINED_ADMIN")
    return reasons


def dashboard(db: Session) -> PlatformDashboard:
    by_status = schools.number_by_status(db)
    active = schools.active(db)
    ids = [s.id for s in active]
    people = schools.counts(db, ids).values()
    scopes: dict = defaultdict(list)
    for admin in users.admins_of(db, ids):
        if admin.status == UserStatus.ACTIVE:
            scopes[admin.school_id].append(admin.administrative_scope)
    with_year = calendar.schools_with_active_year(db)
    attention = [
        Attention(school=Named.model_validate(s), reasons=reasons)
        for s in active
        if (reasons := _reasons(s, scopes[s.id], s.id in with_year))
    ]
    return PlatformDashboard(
        schools=SchoolTotals(
            total=sum(by_status.values()),
            active=by_status.get(SchoolStatus.ACTIVE, 0),
            suspended=by_status.get(SchoolStatus.SUSPENDED, 0),
        ),
        students=sum(p.students for p in people),
        teachers=sum(p.teachers for p in people),
        school_admins=sum(p.active_admins for p in people),
        attention=attention,
    )
