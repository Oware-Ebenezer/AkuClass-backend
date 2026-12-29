from uuid import UUID

from fastapi import Response
from sqlalchemy.orm import Session

from app.controllers.calendar import teaching_in
from app.core.audit import Trail
from app.models import User
from app.schemas.calendar import Teaching
from app.schemas.common import DataResponse, Named
from app.schemas.preparation import (
    OutcomeChoice,
    OutcomesUpdate,
    PlannedSubject,
    Preparation,
    PreparedClass,
    PreparedClassRef,
    PreparedStudent,
    PreparedStudentRef,
    PreparedTeaching,
    SavedTeaching,
    TeachingPlan,
)
from app.services import preparation
from app.services.preparation import Choice


def show(db: Session, admin: User, year_id: UUID) -> DataResponse[Preparation]:
    year, last, rows = preparation.progress(db, admin, year_id)
    return DataResponse(
        data=Preparation(
            academic_year=Named.model_validate(year),
            previous_year=last and Named.model_validate(last),
            classes=[
                PreparedClass(
                    school_class=PreparedClassRef(
                        id=p.school_class.id, name=p.school_class.name, division=p.school_class.division
                    ),
                    students=p.students,
                    students_decided=p.decided,
                    teaching_confirmed=p.confirmed,
                )
                for p in rows
            ],
        )
    )


def _choice(c: Choice) -> OutcomeChoice:
    return OutcomeChoice(outcome=c.outcome, next_class=c.next_class and Named.model_validate(c.next_class))


def students(db: Session, admin: User, year_id: UUID, class_id: UUID) -> DataResponse[list[PreparedStudent]]:
    return DataResponse(
        data=[
            PreparedStudent(
                student=PreparedStudentRef(
                    id=c.enrollment.student.id,
                    display_name=c.enrollment.student.user.display_name,
                    admission_number=c.enrollment.student.admission_number,
                ),
                average=None,  # comes with results (backlog B7)
                attendance_rate=None,  # comes with attendance (backlog B6)
                suggested=_choice(c.suggested),
                saved=c.saved and _choice(c.saved),
            )
            for c in preparation.candidates(db, admin, year_id, class_id)
        ]
    )


def save_students(db: Session, admin: User, year_id: UUID, body: OutcomesUpdate, trail: Trail) -> Response:
    preparation.save_outcomes(db, admin, year_id, body.students, trail)
    db.commit()
    return Response(status_code=204)


def teaching(db: Session, admin: User, year_id: UUID, class_id: UUID) -> DataResponse[PreparedTeaching]:
    school_class, last, plan = preparation.plan(db, admin, year_id, class_id)
    nobody = Teaching(class_teacher=None, subjects=[])
    return DataResponse(
        data=PreparedTeaching(
            previous=teaching_in(db, [school_class], last.id)[school_class.id] if last else nobody,
            saved=plan
            and SavedTeaching(
                class_teacher_id=plan.class_teacher_id,
                subjects=[PlannedSubject(subject_id=s, teacher_id=t) for s, t in plan.subjects],
            ),
        )
    )


def save_teaching(db: Session, admin: User, year_id: UUID, body: TeachingPlan, trail: Trail) -> Response:
    preparation.save_teaching(db, admin, year_id, body, trail)
    db.commit()
    return Response(status_code=204)
