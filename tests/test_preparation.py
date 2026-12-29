"""Preparing a new year, and opening it (contract §9.5, §9.8, §10.21)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models import Enrollment, RefreshSession, Role, Student, TeacherAssignment, TeachingConfirmation
from tests.conftest import PASSWORD_HASH, add_user
from tests.helpers import Api, add_admin, code, log, new_school
from tests.test_people import NEXT, YEAR, body
from tests.test_teaching import add_teacher, lead, teach


@pytest.fixture
def both(app, admin) -> Api:
    return Api(app, admin.email)


@pytest.fixture
def jhs(app, db, school) -> Api:
    add_admin(db, school, "jhs@example.com", "JHS")
    return Api(app, "jhs@example.com")


@pytest.fixture
def s(both, db, school):
    """An open year with students in JHS 1A, JHS 3A and SHS 1A, and the next year planned."""
    now = both.post(f"/academic-years/{both.post('/academic-years', YEAR)['id']}/open")
    made = SimpleNamespace(now=now, next=both.post("/academic-years", NEXT), c={}, st={}, sub={})
    for name in ("JHS 1A", "JHS 1B", "JHS 2A", "JHS 2B", "JHS 3A", "SHS 1A", "SHS 2A"):
        made.c[name] = both.post("/classes", {"name": name, "level": name[:5]})["id"]
    for i, (name, place) in enumerate(
        (("Adwoa", "JHS 1A"), ("Baaba", "JHS 1A"), ("Cudjoe", "JHS 1A"), ("Dede", "JHS 3A"), ("Efe", "SHS 1A"))
    ):
        sent = body({"id": made.c[place]}, now, first_name=name, last_name="Mensah", admission_number=f"GH {i}")
        made.st[name] = both.post("/students", sent)["student"]["id"]
    for name, level in (("Mathematics", "JHS"), ("English", "JHS"), ("Physics", "SHS")):
        made.sub[name] = both.post("/subjects", {"name": name, "level": level, "category": "CORE"})["id"]
    made.kofi, made.abena = (add_teacher(db, school, n, f"T-{n}") for n in ("Kofi", "Abena"))
    made.path = f"/academic-years/{made.next['id']}/preparation"
    return made


def decide(s, name, outcome, to=None):
    return {"student_id": s.st[name], "outcome": outcome, "next_class_id": s.c[to] if to else None}


def save(api, s, *items):
    return api.raw("PUT", f"{s.path}/students", {"students": list(items)})


def saved(api, s, *items):
    answer = save(api, s, *items)
    assert answer.status_code == 204, answer.text


def rows(api, s, class_name="JHS 1A"):
    return {r["student"]["display_name"].split()[0]: r for r in api.get(f"{s.path}/students", class_id=s.c[class_name])}


def plan(s, class_name, lead_id=None, **subjects):
    return {
        "class_id": s.c[class_name],
        "class_teacher_id": lead_id,
        "subjects": [{"subject_id": s.sub[n], "teacher_id": t} for n, t in subjects.items()],
    }


def teachers(api, s, sent):
    return api.raw("PUT", f"{s.path}/teaching", sent)


def progress(api, s):
    return {
        c["class"]["name"]: (c["students"], c["students_decided"], c["teaching_confirmed"])
        for c in api.get(s.path)["classes"]
    }


def change_year(api, s):
    api.post(f"/academic-years/{s.now['id']}/close")
    return api.post(f"/academic-years/{s.next['id']}/open")


# ---------- students ----------


def test_suggestions(both, s):
    both.patch(f"/students/{s.st['Cudjoe']}/status", {"status": "INACTIVE"})
    seen = both.get(s.path)
    assert (seen["academic_year"]["name"], seen["previous_year"]["name"]) == ("2027/2028", "2026/2027")
    assert progress(both, s)["JHS 1A"] == (3, 0, False)
    first = rows(both, s)
    assert list(first) == ["Adwoa", "Baaba", "Cudjoe"]
    assert first["Adwoa"] == {
        "student": {"id": s.st["Adwoa"], "display_name": "Adwoa Mensah", "admission_number": "GH 0"},
        "average": None,
        "attendance_rate": None,
        "suggested": {"outcome": "PROMOTED", "next_class": {"id": s.c["JHS 2A"], "name": "JHS 2A"}},
        "saved": None,
    }
    assert first["Cudjoe"]["suggested"] == {"outcome": "LEFT", "next_class": None}
    assert rows(both, s, "JHS 3A")["Dede"]["suggested"] == {"outcome": "COMPLETED", "next_class": None}
    both.patch(f"/classes/{s.c['JHS 2A']}", {"status": "INACTIVE"})
    assert rows(both, s)["Adwoa"]["suggested"] == {"outcome": "PROMOTED", "next_class": None}


def test_all_outcomes_or_none(both, db, s):
    good = decide(s, "Adwoa", "PROMOTED", "JHS 2A")
    for wrong in (
        decide(s, "Baaba", "PROMOTED", "JHS 1A"),
        decide(s, "Baaba", "PROMOTED", "JHS 3A"),
        decide(s, "Baaba", "PROMOTED", "SHS 2A"),
        decide(s, "Baaba", "PROMOTED"),
        decide(s, "Baaba", "REPEATED", "JHS 2A"),
        decide(s, "Baaba", "REPEATED"),
        decide(s, "Baaba", "COMPLETED"),
        decide(s, "Baaba", "LEFT", "JHS 2A"),
        decide(s, "Dede", "PROMOTED", "SHS 1A"),
        decide(s, "Dede", "COMPLETED", "SHS 1A"),
        decide(s, "Baaba", "PROMOTED") | {"next_class_id": str(uuid4())},
    ):
        answer = save(both, s, good, wrong)
        assert answer.status_code == 422, wrong
        assert [d["field"] for d in answer.json()["error"]["details"]] == ["students.1.next_class_id"]
    twice = save(both, s, good, good)
    assert twice.json()["error"]["details"][0]["field"] == "students.1.student_id"
    assert save(both, s, good, good | {"student_id": str(uuid4())}).status_code == 404
    both.patch(f"/classes/{s.c['JHS 2B']}", {"status": "INACTIVE"})
    assert save(both, s, decide(s, "Baaba", "PROMOTED", "JHS 2B")).status_code == 422
    assert db.query(Enrollment).filter(Enrollment.outcome.is_not(None)).count() == 0


def test_nothing_changes_until_the_year_opens(app, both, db, s):
    lead(both, s.c["JHS 1A"], s.kofi, s.now)
    saved(both, s, decide(s, "Adwoa", "PROMOTED", "JHS 2A"), decide(s, "Baaba", "LEFT"))
    assert log(db)[-1].action == "academic_year.prepare_students"
    assert rows(both, s)["Adwoa"]["saved"] == {
        "outcome": "PROMOTED",
        "next_class": {"id": s.c["JHS 2A"], "name": "JHS 2A"},
    }
    assert progress(both, s)["JHS 1A"] == (3, 2, False)
    for api in (both, Api(app, "kofi@example.com")):  # nobody else is told what was decided
        student = api.get(f"/students/{s.st['Adwoa']}")
        assert (student["class_name"], student["enrollment_history"][0]["outcome"]) == ("JHS 1A", None)
    assert both.get(f"/students/{s.st['Baaba']}")["status"] == "ACTIVE"
    saved(both, s, decide(s, "Adwoa", "REPEATED", "JHS 1B"))
    assert rows(both, s)["Adwoa"]["saved"]["next_class"]["name"] == "JHS 1B"


def test_what_a_preparation_holds_in_place(both, s):
    saved(both, s, decide(s, "Adwoa", "PROMOTED", "JHS 2A"))
    assert code(both.raw("DELETE", f"/academic-years/{s.next['id']}"))[0] == 409
    assert code(both.raw("PATCH", f"/classes/{s.c['JHS 2A']}", {"status": "INACTIVE"}))[0] == 409


def test_confirmed_without_teachers_still_counts(both, s):
    assert teachers(both, s, plan(s, "JHS 2A")).status_code == 204
    assert progress(both, s)["JHS 2A"] == (0, 0, True)
    assert both.get(f"{s.path}/teaching", class_id=s.c["JHS 2A"])["saved"] == {"class_teacher_id": None, "subjects": []}
    assert code(both.raw("DELETE", f"/academic-years/{s.next['id']}"))[0] == 409


# ---------- opening ----------


def test_everybody_moves_when_the_year_opens(app, both, db, s):
    leaver = db.get(Student, s.st["Baaba"]).user
    leaver.password_hash, leaver.must_change_password = PASSWORD_HASH, False
    db.commit()
    signed_in = Api(app, leaver.username)
    saved(
        both,
        s,
        decide(s, "Adwoa", "PROMOTED", "JHS 2A"),
        decide(s, "Baaba", "LEFT"),
        decide(s, "Dede", "COMPLETED"),
        decide(s, "Efe", "REPEATED", "SHS 1A"),
    )
    change_year(both, s)
    adwoa = both.get(f"/students/{s.st['Adwoa']}")
    assert (adwoa["class_name"], adwoa["academic_year"]) == ("JHS 2A", "2027/2028")
    new, old = adwoa["enrollment_history"]
    assert (new["is_current"], new["outcome"], new["start_date"]) == (True, None, NEXT["start_date"])
    assert (old["outcome"], old["end_date"]) == ("PROMOTED", YEAR["end_date"])
    for name in ("Baaba", "Dede"):
        gone = both.get(f"/students/{s.st[name]}")
        assert (gone["class_id"], gone["status"]) == (None, "INACTIVE")
    assert signed_in.raw("GET", "/auth/me").status_code == 401
    assert db.query(RefreshSession).filter_by(user_id=leaver.id, revoked_at=None).count() == 0
    waiting = both.get(f"/students/{s.st['Cudjoe']}")
    assert (waiting["class_id"], waiting["status"], waiting["enrollment_history"][0]["outcome"]) == (
        None,
        "ACTIVE",
        None,
    )
    [efe] = both.get(f"/classes/{s.c['SHS 1A']}/students")
    assert efe["last_year"] == {"class_name": "SHS 1A", "outcome": "REPEATED"}
    assert progress(both, s)["JHS 1A"] == (3, 2, False)


def test_opening_again_moves_nobody_twice(both, db, s):
    saved(both, s, decide(s, "Adwoa", "PROMOTED", "JHS 2A"))
    change_year(both, s)
    saved(both, s, decide(s, "Adwoa", "LEFT"))
    both.patch(f"/students/{s.st['Adwoa']}/status", {"status": "ACTIVE"})
    both.post(f"/academic-years/{s.next['id']}/close")
    assert save(both, s, decide(s, "Baaba", "LEFT")).status_code == 409
    assert teachers(both, s, plan(s, "JHS 2A")).status_code == 409
    both.post(f"/academic-years/{s.next['id']}/open")
    assert both.get(f"/students/{s.st['Adwoa']}")["status"] == "ACTIVE"
    assert db.query(Enrollment).filter_by(academic_year_id=s.next["id"]).count() == 0


def test_late_decisions_and_corrections(both, db, s):
    saved(both, s, decide(s, "Adwoa", "PROMOTED", "JHS 2A"), decide(s, "Baaba", "LEFT"))
    change_year(both, s)
    saved(both, s, decide(s, "Cudjoe", "PROMOTED", "JHS 2B"))
    saved(both, s, decide(s, "Adwoa", "REPEATED", "JHS 1A"), decide(s, "Baaba", "PROMOTED", "JHS 2A"))
    where = {n: both.get(f"/students/{s.st[n]}") for n in ("Adwoa", "Baaba", "Cudjoe")}
    assert [x["class_name"] for x in where.values()] == ["JHS 1A", "JHS 2A", "JHS 2B"]
    assert {x["status"] for x in where.values()} == {"ACTIVE"}
    assert [e["outcome"] for e in where["Adwoa"]["enrollment_history"]] == [None, "REPEATED"]
    assert db.query(Enrollment).filter_by(academic_year_id=s.next["id"]).count() == 3
    saved(both, s, decide(s, "Adwoa", "LEFT"))
    assert both.get(f"/students/{s.st['Adwoa']}")["class_id"] is None


def test_a_student_placed_by_hand_is_no_longer_waiting(both, s):
    change_year(both, s)
    sent = {"student_id": s.st["Adwoa"], "class_id": s.c["JHS 2B"], "start_date": "2027-09-10"}
    both.post("/enrollments", sent)
    assert progress(both, s)["JHS 1A"][:2] == (3, 1)
    adwoa = rows(both, s)["Adwoa"]
    assert (adwoa["saved"], adwoa["suggested"]["next_class"]["name"]) == (None, "JHS 2B")
    saved(both, s, decide(s, "Adwoa", "PROMOTED", "JHS 2B"))
    assert both.get(f"/students/{s.st['Adwoa']}")["enrollment_history"][0]["start_date"] == "2027-09-10"


def test_finishing_jhs_and_continuing_in_shs(both, jhs, s):
    change_year(both, s)
    both.post("/enrollments", {"student_id": s.st["Dede"], "class_id": s.c["SHS 1A"], "start_date": "2027-09-10"})
    assert save(both, s, decide(s, "Dede", "REPEATED", "JHS 3A")).status_code == 409
    saved(jhs, s, decide(s, "Dede", "COMPLETED"))
    dede = both.get(f"/students/{s.st['Dede']}")
    assert (dede["class_name"], dede["status"]) == ("SHS 1A", "ACTIVE")


# ---------- teachers ----------


def test_teachers_are_carried_over(app, both, db, s):
    lead(both, s.c["JHS 1A"], s.kofi, s.now)
    for name in ("Mathematics", "English"):
        sent = {"class_id": s.c["JHS 1A"], "subject_id": s.sub[name], "academic_year_id": s.now["id"]}
        teach(both, both.post("/class-subjects", sent)["id"], s.abena)
    both.patch(f"/teachers/{s.abena}/status", {"status": "INACTIVE"})
    found = both.get(f"{s.path}/teaching", class_id=s.c["JHS 1A"])
    assert found["saved"] is None
    assert found["previous"]["class_teacher"] == {"id": s.kofi, "display_name": "Kofi Owusu", "active": True}
    assert [(x["subject"]["name"], x["teacher"]["active"]) for x in found["previous"]["subjects"]] == [
        ("English", False),
        ("Mathematics", False),
    ]
    both.patch(f"/teachers/{s.abena}/status", {"status": "ACTIVE"})

    assert teachers(both, s, plan(s, "JHS 1A", s.kofi, Mathematics=s.kofi, English=None)).status_code == 204
    second = plan(s, "JHS 1A", s.abena, Mathematics=s.abena)
    assert teachers(both, s, second).status_code == 204  # replaces the first
    assert both.get(f"{s.path}/teaching", class_id=s.c["JHS 1A"])["saved"] == {
        k: second[k] for k in ("class_teacher_id", "subjects")
    }
    assert log(db)[-1].action == "academic_year.prepare_teaching"
    # Until then this year goes on as it was.
    assert both.get(f"/classes/{s.c['JHS 1A']}")["class_teacher"]["id"] == s.kofi
    abena = Api(app, "abena@example.com")
    assert abena.get("/me/classes")[0]["is_class_teacher"] is False

    both.patch(f"/academic-years/{s.next['id']}", {"start_date": "2027-09-06"})
    change_year(both, s)
    assert both.get(f"/classes/{s.c['JHS 1A']}")["class_teacher"]["id"] == s.abena
    [maths] = both.get(f"/classes/{s.c['JHS 1A']}/subjects")
    assert (maths["subject"]["name"], maths["teacher"]["id"]) == ("Mathematics", s.abena)
    [mine] = abena.get("/me/classes")
    assert (mine["is_class_teacher"], [x["subject"]["name"] for x in mine["subjects"]]) == (True, ["Mathematics"])
    assert Api(app, "kofi@example.com").get("/me/classes") == []
    started = db.query(TeacherAssignment).filter_by(academic_year_id=s.next["id"]).one()
    assert started.start_date == date(2027, 9, 6)


def test_teachers_once_the_year_is_open(both, s):
    teachers(both, s, plan(s, "JHS 1A", s.kofi))
    change_year(both, s)
    assert teachers(both, s, plan(s, "JHS 1A", s.abena)).status_code == 409
    assert teachers(both, s, plan(s, "JHS 1B", s.abena, English=s.abena)).status_code == 204  # was left open
    assert both.get(f"/classes/{s.c['JHS 1B']}")["class_teacher"]["id"] == s.abena
    # Set on the class page: confirming would undo it, so the class counts as confirmed.
    lead(both, s.c["JHS 2B"], s.kofi, s.next)
    assert progress(both, s)["JHS 2B"][2] is True
    assert teachers(both, s, plan(s, "JHS 2B")).status_code == 409


def test_teachers_that_cannot_be_saved(both, db, school, s):
    both.patch(f"/teachers/{s.abena}/status", {"status": "SUSPENDED"})
    for sent, field in (
        (plan(s, "JHS 1A", s.abena), "class_teacher_id"),
        (plan(s, "JHS 1A", str(uuid4())), "class_teacher_id"),
        (plan(s, "JHS 1A", s.kofi, English=s.kofi, Mathematics=s.abena), "subjects.1.teacher_id"),
        (plan(s, "JHS 1A", s.kofi, Physics=s.kofi), "subjects.0.subject_id"),
    ):
        answer = teachers(both, s, sent)
        assert (answer.status_code, answer.json()["error"]["details"][0]["field"]) == (422, field)
    twice = plan(s, "JHS 1A", English=None)
    twice["subjects"] *= 2
    assert teachers(both, s, twice).json()["error"]["details"][0]["field"] == "subjects.1.subject_id"
    both.patch(f"/classes/{s.c['JHS 2B']}", {"status": "INACTIVE"})
    assert teachers(both, s, plan(s, "JHS 2B")).status_code == 409
    assert "JHS 2B" not in progress(both, s)
    assert db.query(TeachingConfirmation).count() == 0


def test_the_same_class_confirmed_twice_at_once(both, db, s):
    with ThreadPoolExecutor(4) as pool:
        sent = [plan(s, "JHS 1A", t, English=t, Mathematics=t) for t in (s.kofi, s.abena, s.kofi, s.abena)]
        assert {a.status_code for a in pool.map(lambda p: teachers(both, s, p), sent)} == {204}
    assert db.query(TeachingConfirmation).count() == 1
    assert db.query(TeacherAssignment).count() == 2


# ---------- which years, and who ----------


def test_a_first_year_and_a_year_too_far_ahead(both, s):
    first = f"/academic-years/{s.now['id']}/preparation"
    assert both.get(first)["previous_year"] is None
    assert both.get(f"{first}/students", class_id=s.c["JHS 1A"]) == []
    assert both.get(f"{first}/teaching", class_id=s.c["JHS 1A"])["previous"] == {"class_teacher": None, "subjects": []}
    assert both.raw("PUT", f"{first}/students", {"students": []}).status_code == 409
    later = both.post("/academic-years", {"name": "2028/2029", "start_date": "2028-09-01", "end_date": "2029-07-31"})
    path = f"/academic-years/{later['id']}/preparation"
    assert both.get(path)["previous_year"] is None  # 2027/2028 comes first
    sent = {"students": [decide(s, "Adwoa", "PROMOTED", "JHS 2A")]}
    assert both.raw("PUT", f"{path}/students", sent).status_code == 409
    saved(both, s, *sent["students"])
    assert both.raw("DELETE", f"/academic-years/{later['id']}").status_code == 204


def test_the_head_of_one_division(both, jhs, s):
    assert {n[:3] for n in progress(jhs, s)} == {"JHS"}
    saved(jhs, s, decide(s, "Adwoa", "PROMOTED", "JHS 2A"))
    assert save(jhs, s, decide(s, "Baaba", "LEFT"), decide(s, "Efe", "LEFT")).status_code == 404
    assert rows(both, s)["Baaba"]["saved"] is None
    assert teachers(jhs, s, plan(s, "JHS 1A", s.kofi)).status_code == 204
    assert teachers(jhs, s, plan(s, "SHS 1A", s.kofi)).status_code == 404
    for part in ("students", "teaching"):
        assert jhs.raw("GET", f"{s.path}/{part}", class_id=s.c["SHS 1A"]).status_code == 404
        assert jhs.raw("GET", f"{s.path}/{part}").status_code == 422


def test_nobody_else(app, both, db, school, s):
    add_admin(db, new_school(db), "other@example.com")
    add_user(db, Role.SUPER_ADMIN, None, "root@example.com")
    lead(both, s.c["JHS 1A"], s.kofi, s.now)
    for login, status in (("other@example.com", 404), ("kofi@example.com", 403), ("root@example.com", 403)):
        api = Api(app, login)
        assert api.raw("GET", s.path).status_code == status
        assert save(api, s, decide(s, "Adwoa", "LEFT")).status_code == status
        assert teachers(api, s, plan(s, "JHS 1A")).status_code == status
        for part in ("students", "teaching"):
            assert api.raw("GET", f"{s.path}/{part}", class_id=s.c["JHS 1A"]).status_code == status
