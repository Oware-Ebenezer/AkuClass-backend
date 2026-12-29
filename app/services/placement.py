"""Moving students from one year into the next, as decided while it was prepared (contract §9.8, §10.21)."""

from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.models import AcademicYear, Enrollment, PeriodStatus, UserStatus
from app.repositories import calendar, people, sessions, teaching, users


def previous_year(db: Session, year: AcademicYear) -> AcademicYear | None:
    """The year whose students and teachers continue in this one.

    None for a school's first year, and while the year directly before is itself still being prepared.
    """
    earlier = [y for y in calendar.of_school(db, year.school_id) if y.start_date < year.start_date]
    if year.status != PeriodStatus.PLANNED:
        earlier = [y for y in earlier if y.status != PeriodStatus.PLANNED]
    return earlier[0] if earlier and earlier[0].status != PeriodStatus.PLANNED else None


def day_in(year: AcademicYear) -> date:
    return min(max(date.today(), year.start_date), year.end_date)


def place(db: Session, moving: list[Enrollment], year: AcademicYear, day: date) -> None:
    """`moving` are last year's enrollments, each with its outcome. Expects the lock of the school."""
    here = people.latest(db, [e.student_id for e in moving], year)
    users.lock_all(db, [e.student.user_id for e in moving])
    leaving = []
    for last in moving:
        user, now = last.student.user, here.get(last.student_id)
        if last.next_class_id:
            if now:
                now.class_id = last.next_class_id
            else:
                db.add(
                    Enrollment(
                        student_id=last.student_id,
                        class_id=last.next_class_id,
                        academic_year_id=year.id,
                        start_date=day,
                    )
                )
            if user.status == UserStatus.INACTIVE:
                user.status = UserStatus.ACTIVE
        elif now is None or now.school_class.division == last.school_class.division:
            if now:
                db.delete(now)
            user.status = UserStatus.INACTIVE
            leaving.append(user.id)
        # Otherwise they finished JHS and already continue in the school's SHS (§9.8).
    sessions.end_all(db, datetime.now(UTC), leaving)
    db.flush()


def start(db: Session, year: AcademicYear) -> None:
    """Everything prepared takes effect together. Whoever was left out has no class until an admin places them."""
    if last := previous_year(db, year):
        place(db, [e for e in people.enrolled(db, last) if e.outcome], year, year.start_date)
    teaching.start(db, year)  # its dates may have moved since the teachers were chosen
