"""Class teachers, subject teachers, and what a teacher may read (contract §7.5, §7.6, §9.11, §9.25, §10.4, §10.5)."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models import ClassTeacher, Role, Student, Teacher, TeacherAssignment
from tests.conftest import PASSWORD_HASH, add_user, new_client
from tests.helpers import ME, Api, add_admin, code, field, log, new_school
from tests.test_people import NEXT, YEAR, body, move_to_next_year, open_next

LIMITED = {
    "id",
    "admission_number",
    "display_name",
    "photo_url",
    "division",
    "class_id",
    "class_name",
    "gender",
}


@pytest.fixture
def both(app, admin) -> Api:
    return Api(app, admin.email)


@pytest.fixture
def jhs(app, db, school) -> Api:
    add_admin(db, school, "jhs@example.com", "JHS")
    return Api(app, "jhs@example.com")


@pytest.fixture
def shs(app, db, school) -> Api:
    add_admin(db, school, "shs@example.com", "SHS")
    return Api(app, "shs@example.com")


def add_teacher(db, school, name, number):
    """Straight into the database, so the tests need not go through a temporary password."""
    user = add_user(db, Role.TEACHER, school, f"{name.lower()}@example.com", first_name=name, last_name="Owusu")
    teacher = Teacher(user_id=user.id, school_id=school.id, staff_number=number, phone="+233200000002")
    db.add(teacher)
    db.commit()
    return str(teacher.id)


@pytest.fixture
def s(both, db, school):
    """A combined school: two JHS classes and one SHS class, each with subjects, and three teachers."""
    year = both.post(f"/academic-years/{both.post('/academic-years', YEAR)['id']}/open")
    made = SimpleNamespace(year=year, subjects={})
    for key, name in (("a", "JHS 1A"), ("b", "JHS 1B"), ("x", "SHS 1 Science")):
        setattr(made, key, both.post("/classes", {"name": name, "level": name[:5]})["id"])
    subjects = (("maths", "Mathematics", "JHS"), ("english", "English", "JHS"), ("physics", "Physics", "SHS"))
    for key, name, level in subjects:
        made.subjects[key] = both.post("/subjects", {"name": name, "level": level, "category": "CORE"})["id"]
    for item in ("a_maths", "a_english", "b_maths", "x_physics"):
        class_key, subject = item.split("_")
        sent = {"class_id": getattr(made, class_key), "subject_id": made.subjects[subject]}
        setattr(made, item, both.post("/class-subjects", sent | {"academic_year_id": year["id"]})["id"])
    made.kofi, made.abena, made.yaw = (add_teacher(db, school, n, f"T-{n}") for n in ("Kofi", "Abena", "Yaw"))
    return made


def lead(api, class_id, teacher_id, year):
    sent = {"teacher_id": teacher_id, "academic_year_id": year["id"]}
    return api.ok("PUT", f"/classes/{class_id}/class-teacher", sent)


def teach(api, class_subject_id, teacher_id):
    return api.ok("PUT", f"/class-subjects/{class_subject_id}/teacher", {"teacher_id": teacher_id})


def add(api, class_id, year, number, **more):
    return api.post("/students", body({"id": class_id}, year, admission_number=number, **more))["student"]["id"]


def staff(api, **query):
    return [t["staff_number"] for t in api.get("/teachers", **query)]


def refused(api, method, path, sent=None):
    return code(api.raw(method, path, sent))


# ---------- choosing teachers ----------


def test_the_class_teacher(both, db, s):
    assert lead(both, s.a, s.kofi, s.year)["class_teacher"] == {"id": s.kofi, "display_name": "Kofi Owusu"}
    assert lead(both, s.a, s.abena, s.year)["class_teacher"]["id"] == s.abena
    assert both.get(f"/classes/{s.a}")["class_teacher"]["id"] == s.abena
    assert [c["class_teacher"] and c["class_teacher"]["id"] for c in both.get("/classes")] == [s.abena, None, None]
    assert db.query(ClassTeacher).count() == 1
    assert [c["name"] for c in both.get("/classes", search="abena owu")] == ["JHS 1A"]
    entry = log(db)[-1]
    assert (entry.action, str(entry.entity_id)) == ("class.set_teacher", s.a)
    assert "Abena Owusu" in both.raw("GET", "/classes/export").text


def test_a_subject_teacher_is_replaced_and_the_history_kept(both, db, s):
    first = teach(both, s.a_maths, s.kofi)
    assert first["teacher"] == {"id": s.kofi, "display_name": "Kofi Owusu", "staff_number": "T-Kofi"}
    assert teach(both, s.a_maths, s.kofi) == first  # nothing to change
    second = teach(both, s.a_maths, s.abena)
    assert second["teacher_assignment_id"] != first["teacher_assignment_id"]
    listed = {x["subject"]["name"]: x["teacher"] and x["teacher"]["id"] for x in both.get(f"/classes/{s.a}/subjects")}
    assert listed == {"Mathematics": s.abena, "English": None}
    gone = teach(both, s.a_maths, None)
    assert (gone["teacher"], gone["teacher_assignment_id"]) == (None, None)
    teach(both, s.a_maths, s.kofi)
    rows = db.query(TeacherAssignment).order_by(TeacherAssignment.created_at).all()
    assert [(r.status, r.end_date is None) for r in rows] == [("ENDED", False), ("ENDED", False), ("ACTIVE", True)]
    assert log(db)[-1].action == "class_subject.set_teacher"


def test_two_teachers_at_the_same_moment(both, db, s):
    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(lambda t: teach(both, s.a_maths, t)["teacher"]["id"], [s.kofi, s.abena, s.yaw, s.kofi]))
        list(pool.map(lambda t: lead(both, s.a, t, s.year), [s.kofi, s.abena, s.yaw]))
    assert len(done) == 4
    assert db.query(TeacherAssignment).filter_by(status="ACTIVE").count() == 1
    assert db.query(ClassTeacher).count() == 1


def test_what_cannot_be_chosen(both, db, s):
    year = {"academic_year_id": s.year["id"]}
    theirs = add_teacher(db, new_school(db), "Efua", "T-9")
    both.patch(f"/teachers/{s.yaw}/status", {"status": "SUSPENDED"})
    for teacher in (theirs, s.yaw, str(uuid4())):
        for path, sent in ((f"/classes/{s.a}/class-teacher", year), (f"/class-subjects/{s.a_maths}/teacher", {})):
            assert field(both.raw("PUT", path, sent | {"teacher_id": teacher})) == (422, "teacher_id", "INVALID")
    assert both.raw("PUT", f"/classes/{s.a}/class-teacher", year | {"teacher_id": None}).status_code == 422
    for path, sent in ((f"/classes/{uuid4()}/class-teacher", year), (f"/class-subjects/{uuid4()}/teacher", {})):
        assert refused(both, "PUT", path, sent | {"teacher_id": s.kofi})[0] == 404
    both.patch(f"/classes/{s.b}", {"status": "INACTIVE"})
    assert refused(both, "PUT", f"/classes/{s.b}/class-teacher", year | {"teacher_id": s.kofi})[0] == 409
    both.post(f"/academic-years/{s.year['id']}/close")
    assert refused(both, "PUT", f"/classes/{s.a}/class-teacher", year | {"teacher_id": s.kofi})[0] == 409
    assert refused(both, "PUT", f"/class-subjects/{s.a_maths}/teacher", {"teacher_id": s.kofi})[0] == 409
    assert db.query(ClassTeacher).count() == db.query(TeacherAssignment).count() == 0


def test_an_inactive_teacher_keeps_their_classes(both, s):
    lead(both, s.a, s.kofi, s.year)
    both.patch(f"/teachers/{s.kofi}/status", {"status": "INACTIVE"})
    assert both.get(f"/classes/{s.a}")["class_teacher"]["id"] == s.kofi


# ---------- how teachers are shown to admins ----------


def test_what_a_teacher_teaches(both, s):
    lead(both, s.a, s.kofi, s.year)
    for item in (s.a_maths, s.b_maths):
        teach(both, item, s.kofi)
    teach(both, s.x_physics, s.abena)
    teach(both, s.a_english, s.abena)
    add(both, s.a, s.year, "GH 1")
    kofi = both.get(f"/teachers/{s.kofi}")
    assert (kofi["level"], kofi["subjects"], kofi["academic_year"]) == ("JHS", ["Mathematics"], "2026/2027")
    assert [(c["name"], c["is_class_teacher"], c["student_count"]) for c in kofi["classes"]] == [
        ("JHS 1A", True, 1),
        ("JHS 1B", False, 0),
    ]
    assert [(a["class"]["name"], a["subject"]["name"], a["is_class_teacher"]) for a in kofi["assignments"]] == [
        ("JHS 1A", "Mathematics", True),
        ("JHS 1B", "Mathematics", False),
    ]
    assert both.get(f"/teachers/{s.abena}")["level"] == "BOTH"
    assert (staff(both, level="JHS"), staff(both, level="BOTH")) == (["T-Kofi"], ["T-Abena"])
    assert staff(both, level="SHS") == []
    assert staff(both, subject_id=s.subjects["physics"]) == staff(both, search="phys") == ["T-Abena"]
    assert len(staff(both)) == 3
    lines = both.raw("GET", "/teachers/export", level="JHS").content.decode("utf-8-sig").splitlines()
    assert lines[1].endswith(",JHS,Mathematics,JHS 1A; JHS 1B,ACTIVE")
    maths = both.get(f"/subjects/{s.subjects['maths']}")
    assert [t["id"] for t in maths["teachers"]] == [s.kofi]


def test_the_head_of_one_division_and_teachers(both, jhs, shs, s):
    teach(both, s.a_maths, s.kofi)
    teach(both, s.x_physics, s.abena)
    # Yaw teaches nowhere, so both heads see him.
    assert (staff(jhs), staff(shs)) == (["T-Kofi", "T-Yaw"], ["T-Abena", "T-Yaw"])
    assert refused(jhs, "GET", f"/teachers/{s.abena}")[0] == 404
    assert field(jhs.raw("PUT", f"/class-subjects/{s.a_english}/teacher", {"teacher_id": s.abena}))[0] == 422
    assert refused(jhs, "PUT", f"/class-subjects/{s.x_physics}/teacher", {"teacher_id": s.kofi})[0] == 404
    sent = {"teacher_id": s.kofi, "academic_year_id": s.year["id"]}
    assert refused(jhs, "PUT", f"/classes/{s.x}/class-teacher", sent)[0] == 404

    teach(both, s.a_english, s.abena)  # now in both divisions
    seen = jhs.get(f"/teachers/{s.abena}")
    assert (seen["level"], seen["subjects"], [c["name"] for c in seen["classes"]]) == ("BOTH", ["English"], ["JHS 1A"])
    assert [a["subject"]["name"] for a in seen["assignments"]] == ["English"]
    for method, tail, change in (
        ("PATCH", "", {"phone": "+233200000009"}),
        ("PATCH", "/status", {"status": "INACTIVE"}),
        ("POST", "/reset-password", {}),
    ):
        assert refused(jhs, method, f"/teachers/{s.abena}{tail}", change) == (403, "OUT_OF_SCOPE")
    assert jhs.patch(f"/teachers/{s.kofi}", {"phone": "+233200000009"})["phone"] == "+233200000009"
    assert both.patch(f"/teachers/{s.abena}", {"phone": "+233200000009"})["phone"] == "+233200000009"
    assert teach(jhs, s.b_maths, s.abena)["teacher"]["id"] == s.abena


def test_another_school_changes_nothing(app, both, db, s):
    add_admin(db, new_school(db), "other@example.com")
    other = Api(app, "other@example.com")
    sent = {"teacher_id": s.kofi, "academic_year_id": s.year["id"]}
    assert refused(other, "PUT", f"/classes/{s.a}/class-teacher", sent)[0] == 404
    assert refused(other, "PUT", f"/class-subjects/{s.a_maths}/teacher", {"teacher_id": s.kofi})[0] == 404
    assert staff(other) == []


def test_the_check_when_a_term_opens(both, s):
    lead(both, s.a, s.kofi, s.year)
    teach(both, s.a_maths, s.abena)
    both.patch(f"/teachers/{s.abena}/status", {"status": "INACTIVE"})
    term = {"division": "JHS", "name": "Term 1", "sequence": 1, "start_date": "2026-09-08", "end_date": "2026-12-17"}
    made = both.post(f"/academic-years/{s.year['id']}/terms", term)
    a, b = both.get(f"/terms/{made['id']}/teaching")
    assert a["class_teacher"] == {"id": s.kofi, "display_name": "Kofi Owusu", "active": True}
    assert [(x["subject"]["name"], x["teacher"] and x["teacher"]["active"]) for x in a["subjects"]] == [
        ("English", None),
        ("Mathematics", False),
    ]
    assert b["class_teacher"] is None


def test_a_year_with_a_class_teacher_is_not_deleted(both, s):
    planned = both.post("/academic-years", NEXT)
    lead(both, s.a, s.kofi, planned)
    assert both.raw("DELETE", f"/academic-years/{planned['id']}").status_code == 409


# ---------- what a teacher reads ----------


@pytest.fixture
def kofi(app, both, s) -> Api:
    """Class teacher of JHS 1A, and teaches Mathematics in JHS 1B."""
    lead(both, s.a, s.kofi, s.year)
    teach(both, s.b_maths, s.kofi)
    return Api(app, "kofi@example.com")


def test_a_teachers_own_classes(kofi, both, s):
    for division in ("JHS", "SHS"):
        term = {"division": division, "name": "Term 1", "sequence": 1, "start_date": "2026-09-08"}
        made = both.post(f"/academic-years/{s.year['id']}/terms", term | {"end_date": "2026-12-17"})
        both.post(f"/terms/{made['id']}/open")
    add(both, s.a, s.year, "GH 1")
    lists = kofi.get("/me/classes")
    assert [(c["class"]["name"], c["class"]["student_count"], c["is_class_teacher"]) for c in lists] == [
        ("JHS 1A", 1, True),
        ("JHS 1B", 0, False),
    ]
    assert lists[0]["subjects"] == []
    [maths] = lists[1]["subjects"]
    assert (maths["class_subject_id"], maths["subject"]["name"]) == (s.b_maths, "Mathematics")
    assert maths["teacher_assignment_id"]
    assert [c["name"] for c in kofi.get("/classes")] == ["JHS 1A", "JHS 1B"]
    assert kofi.get("/classes", division="SHS") == []
    assert kofi.get(f"/classes/{s.b}")["name"] == "JHS 1B"
    assert len(kofi.get(f"/classes/{s.a}/subjects")) == 2
    for tail in ("", "/students", "/subjects"):
        assert refused(kofi, "GET", f"/classes/{s.x}{tail}")[0] == 404
    assert [t["division"] for t in kofi.get("/auth/me")["academic_context"]["terms"]] == ["JHS"]
    [year] = kofi.get("/academic-years")
    assert [t["division"] for t in year["terms"]] == ["JHS"]


def test_only_the_class_teacher_sees_the_whole_student(kofi, both, s):
    own, taught = add(both, s.a, s.year, "GH 1", email="esi@example.com"), add(both, s.b, s.year, "GH 2")
    stranger = add(both, s.x, s.year, "GH 3")
    [whole], [limited] = kofi.get(f"/classes/{s.a}/students"), kofi.get(f"/classes/{s.b}/students")
    assert (whole["email"], whole["status"]) == ("esi@example.com", "ACTIVE")
    assert set(limited) == LIMITED | {"last_year"}
    assert kofi.get(f"/students/{own}")["guardian_phone"] == "+233200000001"
    assert kofi.get(f"/students/{own}")["enrollment_history"][0]["class_teacher"] == "Kofi Owusu"
    seen = kofi.get(f"/students/{taught}")
    assert set(seen) == LIMITED | {"academic_year", "enrollment_history"}
    assert refused(kofi, "GET", f"/students/{stranger}")[0] == 404
    record = kofi.get(f"/students/{taught}/academic-record", academic_year_id=s.year["id"])
    assert record["class"]["name"] == "JHS 1B"
    hidden = kofi.raw("GET", f"/students/{stranger}/academic-record", academic_year_id=s.year["id"])
    assert hidden.status_code == 404


def test_access_ends_when_another_teacher_takes_over(app, kofi, both, s):
    student = add(both, s.b, s.year, "GH 2")
    assert kofi.get(f"/students/{student}")["id"] == student
    teach(both, s.b_maths, s.abena)
    assert refused(kofi, "GET", f"/students/{student}")[0] == 404
    assert refused(kofi, "GET", f"/classes/{s.b}")[0] == 404
    assert Api(app, "abena@example.com").get(f"/students/{student}")["id"] == student


def test_access_follows_the_active_year(kofi, both, db, s):
    student = add(both, s.a, s.year, "GH 1")
    planned = both.post("/academic-years", NEXT)
    lead(both, s.b, s.abena, planned)
    move_to_next_year(both, db, {"id": student}, {"id": s.b})
    years = open_next(both)
    # Kofi has no classes in the new year, so he reads nothing, not even last year's class.
    assert kofi.get("/me/classes") == kofi.get("/classes") == []
    assert refused(kofi, "GET", f"/students/{student}")[0] == 404
    old = {"academic_year_id": years["2026/2027"]}
    assert both.get(f"/classes/{s.a}", **old)["class_teacher"]["id"] == s.kofi
    assert {x["teacher"] and x["teacher"]["id"] for x in both.get(f"/classes/{s.b}/subjects", **old)} == {s.kofi}
    assert both.get(f"/teachers/{s.kofi}")["level"] is None
    assert staff(both, level="JHS", **old) == ["T-Kofi"]
    history = both.get(f"/students/{student}")["enrollment_history"]
    assert [h["class_teacher"] for h in history] == ["Abena Owusu", "Kofi Owusu"]


def test_a_teacher_does_not_read_the_roll_of_earlier_years(app, kofi, both, db, s):
    student = add(both, s.a, s.year, "GH 1")
    both.post("/academic-years", NEXT)
    move_to_next_year(both, db, {"id": student}, {"id": s.b})
    years = open_next(both)
    lead(both, s.a, s.kofi, {"id": years["2027/2028"]})
    path = f"/classes/{s.a}/students"
    assert len(both.get(path, academic_year_id=years["2026/2027"])) == 1
    assert kofi.get(path, academic_year_id=years["2026/2027"]) == []


def test_a_teacher_changes_nothing(kofi, both, db, s):
    student = add(both, s.a, s.year, "GH 1")
    lead_body = {"teacher_id": s.kofi, "academic_year_id": s.year["id"]}
    for method, path, sent in (
        ("GET", "/students", None),
        ("GET", "/students/summary", None),
        ("GET", "/students/export", None),
        ("GET", "/teachers", None),
        ("GET", f"/teachers/{s.kofi}", None),
        ("GET", "/subjects", None),
        ("GET", "/classes/export", None),
        ("PATCH", f"/students/{student}", {"last_name": "X"}),
        ("POST", f"/students/{student}/reset-password", {}),
        ("PATCH", f"/classes/{s.a}", {"name": "X"}),
        ("PUT", f"/classes/{s.a}/class-teacher", lead_body),
        ("PUT", f"/class-subjects/{s.a_maths}/teacher", {"teacher_id": s.kofi}),
        ("POST", "/class-subjects", {}),
        ("POST", "/enrollments", {}),
        ("POST", "/academic-years", NEXT),
        ("POST", f"/academic-years/{s.year['id']}/close", {}),
    ):
        assert refused(kofi, method, path, sent)[0] == 403, path
    assert db.get(Student, student).user.last_name == "Boateng"


def test_who_may_ask_for_their_classes(app, both, db, school, s):
    assert both.raw("GET", "/me/classes").status_code == 403
    assert new_client(app).get("/api/v1/me/classes").status_code == 401
    add_user(db, Role.TEACHER, school, "new@example.com", password_hash=PASSWORD_HASH)
    nobody = Api(app, "new@example.com")  # an account without classes
    assert nobody.get("/me/classes") == nobody.get("/classes") == []
    assert nobody.client.get(ME).json()["data"]["academic_context"]["terms"] == []
