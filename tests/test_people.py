"""Students, enrollments and teachers (contract §6.9, §7.5, §9.3, §9.4, §9.8, §10.2, §10.3, §10.4)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.models import AcademicYear, Enrollment, EnrollmentStatus, Outcome, Role, SchoolClass, Student, User
from tests.conftest import add_user, new_client, sign_in
from tests.helpers import ME, Api, add_admin, code, field, log, new_school

YEAR = {"name": "2026/2027", "start_date": "2026-09-01", "end_date": "2027-07-31"}
NEXT = {"name": "2027/2028", "start_date": "2027-09-01", "end_date": "2028-07-31"}
STUDENT = {
    "first_name": "Esi",
    "other_names": None,
    "last_name": "Boateng",
    "date_of_birth": "2013-04-02",
    "gender": "FEMALE",
    "admission_number": "GH 001",
    "admission_date": "2026-09-08",
    "email": None,
    "phone": None,
    "address": "12 Ring Road",
    "photo_file_id": None,
    "guardian_name": "Yaw Boateng",
    "guardian_relationship": "Father",
    "guardian_phone": "+233200000001",
    "guardian_email": None,
    "guardian_address": None,
}
TEACHER = {
    "first_name": "Kofi",
    "other_names": None,
    "last_name": "Owusu",
    "email": "kofi@example.com",
    "phone": "+233200000002",
    "staff_number": "T-01",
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


@pytest.fixture
def other(app, db) -> Api:
    """The admin of another school."""
    add_admin(db, new_school(db), "other@example.com")
    return Api(app, "other@example.com")


@pytest.fixture
def year(both):
    return both.post(f"/academic-years/{both.post('/academic-years', YEAR)['id']}/open")


@pytest.fixture
def one_a(both):
    return both.post("/classes", {"name": "JHS 1A", "level": "JHS 1"})


@pytest.fixture
def science(both):
    return both.post("/classes", {"name": "SHS 1 Science", "level": "SHS 1"})


def body(school_class, year, **more):
    return STUDENT | {"enrollment": {"class_id": school_class["id"], "academic_year_id": year["id"]}} | more


def add(api, school_class, year, number="GH 001", **more):
    return api.post("/students", body(school_class, year, admission_number=number, **more))["student"]


def numbers(api, path="/students", **query):
    return [s["admission_number"] for s in api.get(path, **query)]


def refused(api, method, path, sent=None):
    return code(api.raw(method, path, sent))


def move_to_next_year(both, db, student, new_class=None, outcome=Outcome.PROMOTED):
    """Straight into the database: ends the old enrollment and starts the next, before the year is opened."""
    old = db.query(Enrollment).filter_by(student_id=student["id"], status=EnrollmentStatus.ACTIVE).one()
    old.status, old.end_date, old.outcome = EnrollmentStatus.ENDED, date(2027, 7, 31), outcome
    year = db.query(AcademicYear).filter_by(name=NEXT["name"]).one_or_none()
    if year is None:
        made = both.post("/academic-years", NEXT)
        year = db.get(AcademicYear, made["id"])
    if new_class:
        old.next_class_id = new_class["id"]
        db.add(
            Enrollment(
                student_id=student["id"],
                class_id=new_class["id"],
                academic_year_id=year.id,
                start_date=date(2027, 9, 1),
            )
        )
    db.commit()


def open_next(both):
    years = {y["name"]: y["id"] for y in both.get("/academic-years")}
    both.post(f"/academic-years/{years[YEAR['name']]}/close")
    both.post(f"/academic-years/{years[NEXT['name']]}/open")
    return years


# ---------- registering ----------


def test_register_a_student(app, both, db, school, year, one_a):
    made = both.post("/students", body(one_a, year))
    student, account = made["student"], made["account"]
    assert account["username"] == f"{school.code.lower()}.gh001"
    assert student["class"] == {"id": one_a["id"], "name": "JHS 1A"}
    assert (student["class_id"], student["class_name"], student["division"]) == (one_a["id"], "JHS 1A", "JHS")
    assert (student["display_name"], student["status"], student["attendance_rate"]) == ("Esi Boateng", "ACTIVE", None)
    history = student["enrollment_history"]
    assert [
        (h["academic_year"], h["class_name"], h["is_current"], h["start_date"], h["end_date"]) for h in history
    ] == [("2026/2027", "JHS 1A", True, "2026-09-08", None)]
    assert both.get(f"/students/{student['id']}") == student
    assert both.get(f"/classes/{one_a['id']}")["student_count"] == 1
    entry = log(db)[-1]
    assert (entry.action, str(entry.entity_id), entry.outcome) == ("student.create", student["id"], "SUCCESS")

    client = new_client(app)
    sign_in(client, account["username"], account["temporary_password"])
    assert client.get(ME).json()["data"]["must_change_password"] is True


def test_a_student_sees_the_terms_of_their_own_division(app, both, db, school, year, one_a):
    for division in ("JHS", "SHS"):
        term = {"division": division, "name": "Term 1", "sequence": 1}
        made = both.post(
            f"/academic-years/{year['id']}/terms", term | {"start_date": "2026-09-08", "end_date": "2026-12-17"}
        )
        both.post(f"/terms/{made['id']}/open")
    account = both.post("/students", body(one_a, year))["account"]
    client = new_client(app)
    sign_in(client, account["username"], account["temporary_password"])
    context = client.get(ME).json()["data"]["academic_context"]
    assert [t["division"] for t in context["terms"]] == ["JHS"]


def test_a_repeated_request_gives_a_new_password_until_the_account_is_used(app, both, db, year, one_a):
    sent, key = body(one_a, year), str(uuid4())
    first = both.raw("POST", "/students", sent, key).json()["data"]
    again = both.raw("POST", "/students", sent, key)
    assert again.status_code == 201
    second = again.json()["data"]
    assert second["student"]["id"] == first["student"]["id"]
    assert second["account"]["temporary_password"] != first["account"]["temporary_password"]
    assert db.query(Student).count() == 1
    assert [e.action for e in log(db)][-2:] == ["student.create", "student.reset_password"]

    db.query(User).filter_by(role=Role.STUDENT).one().must_change_password = False
    db.commit()
    assert both.raw("POST", "/students", sent, key).status_code == 409


def test_the_password_is_stored_nowhere_in_plain_text(both, db, year, one_a):
    password = both.post("/students", body(one_a, year))["account"]["temporary_password"]
    for table in ("idempotency_keys", "audit_logs", "users"):
        rows = db.execute(text(f"SELECT row_to_json(t)::text FROM {table} t")).scalars().all()  # noqa: S608
        assert rows and not any(password in r for r in rows)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"admission_date": "2026-08-31"}, (422, "admission_date", "OUT_OF_RANGE")),
        ({"admission_date": "2027-08-01"}, (422, "admission_date", "OUT_OF_RANGE")),
        ({"date_of_birth": "2090-01-01"}, (422, "date_of_birth", "INVALID")),
        ({"date_of_birth": "2026-09-08"}, (422, "date_of_birth", "INVALID")),
        ({"photo_file_id": str(uuid4())}, (422, "photo_file_id", "INVALID")),
        ({"first_name": " "}, (422, "first_name", None)),
        ({"guardian_phone": "12"}, (422, "guardian_phone", None)),
        ({"email": "nobody"}, (422, "email", None)),
        ({"gender": "X"}, (422, "gender", None)),
        ({"admission_number": "GH@1"}, (422, "admission_number", None)),
        ({"admission_number": ""}, (422, "admission_number", None)),
        ({"guardian_name": None}, (422, "guardian_name", None)),
    ],
)
def test_wrong_details(both, db, year, one_a, change, expected):
    got = field(both.raw("POST", "/students", body(one_a, year, **change)))
    assert got[:2] == expected[:2]
    assert expected[2] in (None, got[2])
    assert db.query(User).filter_by(role=Role.STUDENT).count() == 0  # nothing is saved


def test_the_class_and_year_must_fit(both, other, db, year, one_a):
    foreign = other.post("/classes", {"name": "JHS 1A", "level": "JHS 1"})
    assert field(both.raw("POST", "/students", body(foreign, year)))[:2] == (422, "enrollment.class_id")
    their_year = other.post("/academic-years", YEAR)
    assert field(both.raw("POST", "/students", body(one_a, their_year)))[:2] == (422, "enrollment.academic_year_id")
    both.patch(f"/classes/{one_a['id']}", {"status": "INACTIVE"})
    assert field(both.raw("POST", "/students", body(one_a, year)))[:2] == (422, "enrollment.class_id")
    assert db.query(Student).count() == 0


def test_duplicates(both, other, db, admin, year, one_a):
    add(both, one_a, year, "GH 001", email="esi@example.com")
    for number in ("GH 001", "gh001", "G H 0 0 1"):
        assert field(both.raw("POST", "/students", body(one_a, year, admission_number=number))) == (
            409,
            "admission_number",
            "DUPLICATE",
        )
    for email in ("ESI@example.com", admin.email):
        sent = body(one_a, year, admission_number="GH 002", email=email)
        assert field(both.raw("POST", "/students", sent)) == (409, "email", "DUPLICATE")
    assert db.query(Student).count() == 1
    # Another school may use the same number.
    their_class = other.post("/classes", {"name": "JHS 1A", "level": "JHS 1"})
    their_year = other.post("/academic-years", YEAR)
    add(other, their_class, their_year, "GH 001")


def test_the_same_number_at_the_same_moment(both, db, year, one_a):
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: both.raw("POST", "/students", body(one_a, year)).status_code, range(4)))
    assert sorted(answers) == [201, 409, 409, 409]
    assert db.query(Student).count() == 1


def test_a_corrected_number_keeps_the_username(both, school, year, one_a):
    student = add(both, one_a, year, "GH 001")
    both.patch(f"/students/{student['id']}", {"admission_number": "GH 010"})
    again = both.post(f"/students/{student['id']}/reset-password")["account"]
    assert again["username"] == f"{school.code.lower()}.gh001"
    # The freed number can be given to someone else, who then needs another username.
    made = both.post("/students", body(one_a, year, admission_number="GH 001"))
    assert made["account"]["username"] == f"{school.code.lower()}.gh001-2"


def test_registering_into_a_past_year_leaves_no_open_class(both, year, one_a):
    past = both.post("/academic-years", {"name": "2025/2026", "start_date": "2025-09-01", "end_date": "2026-07-31"})
    student = add(both, one_a, past, admission_date="2025-09-10")
    assert (student["class_id"], student["class"]) == (None, None)
    assert student["enrollment_history"][0]["end_date"] == "2026-07-31"
    both.post("/enrollments", {"student_id": student["id"], "class_id": one_a["id"], "start_date": "2026-09-08"})
    assert both.get(f"/students/{student['id']}")["class_id"] == one_a["id"]


# ---------- changing ----------


def test_change_a_student(both, db, year, one_a):
    student = add(both, one_a, year)
    path = f"/students/{student['id']}"
    changed = both.patch(path, {"last_name": "Mensah", "phone": "+233200000009", "address": " "})
    assert (changed["display_name"], changed["phone"], changed["address"]) == ("Esi Mensah", "+233200000009", None)
    moved = both.patch(path, {"admission_date": "2026-09-15"})
    assert moved["enrollment_history"][0]["start_date"] == "2026-09-15"
    assert field(both.raw("PATCH", path, {"admission_date": "2027-08-15"}))[:2] == (422, "admission_date")
    assert both.raw("PATCH", path, {"guardian_name": None}).status_code == 422
    # The class changes through enrollments only.
    assert both.patch(path, {"enrollment": {"class_id": str(uuid4())}})["class_id"] == one_a["id"]
    add(both, one_a, year, "GH 002", email="two@example.com")
    assert field(both.raw("PATCH", path, {"admission_number": "gh 002"}))[:2] == (409, "admission_number")
    assert field(both.raw("PATCH", path, {"email": "two@example.com"}))[:2] == (409, "email")


def test_stopping_and_starting_an_account(app, both, db, year, one_a):
    made = both.post("/students", body(one_a, year))
    path, account = f"/students/{made['student']['id']}", made["account"]
    client = new_client(app)
    sign_in(client, account["username"], account["temporary_password"])
    assert both.patch(f"{path}/status", {"status": "SUSPENDED"})["status"] == "SUSPENDED"
    assert client.get(ME).status_code == 401
    assert both.raw("POST", f"{path}/reset-password", {}).status_code == 409
    assert numbers(both, status="SUSPENDED") == ["GH 001"]
    both.patch(f"{path}/status", {"status": "ACTIVE"})
    new = both.post(f"{path}/reset-password")["account"]
    assert new["temporary_password"] != account["temporary_password"]
    sign_in(new_client(app), new["username"], new["temporary_password"])
    assert [e.action for e in log(db)][-3:-1] == ["student.update_status", "student.reset_password"]


# ---------- lists ----------


def test_lists_search_filters_and_pages(both, year, one_a, science):
    add(both, one_a, year, "GH 001")
    add(both, one_a, year, "GH 002", first_name="Kwame", last_name="Addo", gender="MALE")
    add(both, science, year, "SH-100", first_name="Abena", other_names="Serwaa", last_name="Zico")
    assert numbers(both) == ["GH 002", "GH 001", "SH-100"]
    assert numbers(both, division="JHS") == ["GH 002", "GH 001"]
    assert (
        numbers(both, class_id=science["id"]) == numbers(both, search="serwaa zico") == numbers(both, search="Abena S")
    )
    assert numbers(both, search="gh 00") == ["GH 002", "GH 001"]
    assert numbers(both, search="%") == numbers(both, search="_") == []  # not wildcards
    page = both.raw("GET", "/students", page=2, page_size=2).json()
    assert ([s["admission_number"] for s in page["data"]], page["pagination"]["total"]) == (["SH-100"], 3)
    summary = both.get("/students/summary")
    assert (summary["total"], summary["jhs"], summary["shs"]) == (3, 2, 1)
    assert (summary["average_attendance"], summary["attendance_change"], summary["enrolled_this_term"]) == (
        None,
        None,
        0,
    )
    assert both.get("/students/summary", division="JHS")["shs"] == 0
    assert both.raw("GET", "/students", division="X").status_code == 422


def test_enrolled_this_term(both, year, one_a):
    term = {"division": "JHS", "name": "Term 1", "sequence": 1, "start_date": "2026-09-08", "end_date": "2026-12-17"}
    both.post(f"/terms/{both.post(f'/academic-years/{year["id"]}/terms', term)['id']}/open")
    add(both, one_a, year, "GH 001")
    add(both, one_a, year, "GH 002", admission_date="2026-09-01")
    assert both.get("/students/summary")["enrolled_this_term"] == 1


def test_the_class_roll(both, db, year, one_a, science):
    two_a = both.post("/classes", {"name": "JHS 2A", "level": "JHS 2"})
    esi = add(both, one_a, year, "GH 001")
    add(both, one_a, year, "GH 002", first_name="Kwame", last_name="Addo", gender="MALE")
    roll = f"/classes/{one_a['id']}/students"
    assert numbers(both, roll) == ["GH 002", "GH 001"]
    assert numbers(both, roll, gender="FEMALE") == numbers(both, roll, search="boat") == ["GH 001"]
    assert both.get(roll)[0]["last_year"] is None
    move_to_next_year(both, db, esi, two_a)
    years = open_next(both)
    now = both.get(f"/classes/{two_a['id']}/students")
    assert [(s["admission_number"], s["last_year"]) for s in now] == [
        ("GH 001", {"class_name": "JHS 1A", "outcome": "PROMOTED"})
    ]
    assert numbers(both, roll) == []
    assert numbers(both, roll, academic_year_id=years["2026/2027"]) == ["GH 002", "GH 001"]
    assert both.get(f"/classes/{one_a['id']}", academic_year_id=years["2026/2027"])["student_count"] == 2
    assert numbers(both, academic_year_id=years["2026/2027"], class_id=one_a["id"]) == ["GH 002", "GH 001"]


def test_students_without_a_class_this_year_stay_on_the_list(both, db, year, one_a):
    esi = add(both, one_a, year)
    move_to_next_year(both, db, esi, None, Outcome.REPEATED)
    open_next(both)
    [listed] = both.get("/students")
    assert (listed["class_id"], listed["class_name"], listed["division"]) == (None, None, "JHS")


def test_export(both, db, year, one_a, science):
    add(both, one_a, year, "GH 001")
    add(both, science, year, "GH 002", first_name="=cmd()")
    answer = both.raw("GET", "/students/export", division="JHS", format="csv")
    lines = answer.content.decode("utf-8-sig").splitlines()
    assert lines[0] == "Admission No.,Name,Gender,Division,Class,Email,Attendance %,Status"
    assert lines[1:] == ["GH 001,Esi Boateng,FEMALE,JHS,JHS 1A,,,ACTIVE"]
    assert "'=cmd()" in both.raw("GET", "/students/export").text
    assert log(db)[-1].action == "student.export"


# ---------- records of a year, and enrollments ----------


def test_the_record_of_one_year(both, year, one_a):
    student = add(both, one_a, year)
    for n, dates in ((1, ("2026-09-08", "2026-12-17")), (2, ("2027-01-05", "2027-03-25"))):
        term = {"division": "JHS", "name": f"Term {n}", "sequence": n, "start_date": dates[0], "end_date": dates[1]}
        made = both.post(f"/academic-years/{year['id']}/terms", term)
        if n == 1:
            both.post(f"/terms/{made['id']}/open")
    record = both.get(f"/students/{student['id']}/academic-record", academic_year_id=year["id"])
    assert record["class"] == {"id": one_a["id"], "name": "JHS 1A", "division": "JHS"}
    assert [(t["term"]["name"], t["results"], t["attendance"]) for t in record["terms"]] == [("Term 1", [], None)]
    missing = f"/students/{student['id']}/academic-record"
    assert both.raw("GET", missing, academic_year_id=str(uuid4())).status_code == 404
    assert both.raw("GET", missing).status_code == 422


def test_placing_a_student_in_the_new_year(both, db, year, one_a):
    esi = add(both, one_a, year)
    sent = {"student_id": esi["id"], "class_id": one_a["id"], "start_date": "2027-09-02"}
    assert refused(both, "POST", "/enrollments", sent | {"start_date": "2026-10-01"})[0] == 409  # has a class
    move_to_next_year(both, db, esi)
    open_next(both)
    both.patch(f"/students/{esi['id']}/status", {"status": "INACTIVE"})
    assert field(both.raw("POST", "/enrollments", sent | {"start_date": "2026-10-01"}))[:2] == (422, "start_date")
    made = both.post("/enrollments", sent)
    assert (made["status"], made["class_id"], made["outcome"]) == ("ACTIVE", one_a["id"], None)
    now = both.get(f"/students/{esi['id']}")
    assert (now["class_id"], now["status"], len(now["enrollment_history"])) == (one_a["id"], "ACTIVE", 2)
    assert log(db)[-1].action == "enrollment.create"


def test_placing_twice_at_the_same_moment(both, db, year, one_a):
    esi = add(both, one_a, year)
    move_to_next_year(both, db, esi)
    open_next(both)
    sent = {"student_id": esi["id"], "class_id": one_a["id"], "start_date": "2027-09-02"}
    with ThreadPoolExecutor(3) as pool:
        answers = list(pool.map(lambda _: both.raw("POST", "/enrollments", sent).status_code, range(3)))
    assert sorted(answers) == [201, 409, 409]


def test_opening_a_year_ends_what_was_left_open(both, db, year, one_a):
    add(both, one_a, year)
    both.post("/academic-years", NEXT)
    open_next(both)
    [e] = db.query(Enrollment).all()
    assert (e.status, e.end_date, e.outcome) == ("ENDED", date(2027, 7, 31), None)


# ---------- effects on classes and years ----------


def test_a_class_with_students_stays_active(both, year, one_a):
    student = add(both, one_a, year)
    path = f"/classes/{one_a['id']}"
    assert refused(both, "PATCH", path, {"status": "INACTIVE"})[0] == 409
    both.patch(f"/students/{student['id']}/status", {"status": "INACTIVE"})
    assert both.patch(path, {"status": "INACTIVE"})["status"] == "INACTIVE"


def test_year_dates_and_deleting_consider_enrollments(both, year, one_a):
    add(both, one_a, year)  # from 8 September
    path = f"/academic-years/{year['id']}"
    later = {"start_date": "2026-09-10"}
    assert refused(both, "PATCH", path, later) == (409, "RECORDS_OUTSIDE_DATES")
    assert both.patch(path, {"start_date": "2026-09-05"})["start_date"] == "2026-09-05"
    assert both.patch(path, later | {"confirm_records_outside": True})["start_date"] == "2026-09-10"
    planned = both.post("/academic-years", NEXT)
    both.post("/students", body(one_a, planned, admission_number="N 1", admission_date="2027-09-02"))
    assert both.raw("DELETE", f"/academic-years/{planned['id']}").status_code == 409


# ---------- who may do what ----------


def test_the_head_of_one_division(jhs, shs, both, year, one_a, science):
    esi, sam = add(both, one_a, year, "GH 001"), add(both, science, year, "GH 002")
    assert (numbers(jhs), numbers(shs)) == (["GH 001"], ["GH 002"])
    assert numbers(jhs, division="SHS") == []
    assert (jhs.get("/students/summary")["total"], jhs.get("/students/summary")["shs"]) == (1, 0)
    for method, tail, sent in (
        ("GET", "", None),
        ("PATCH", "", {"last_name": "X"}),
        ("PATCH", "/status", {"status": "INACTIVE"}),
        ("POST", "/reset-password", {}),
    ):
        assert refused(jhs, method, f"/students/{sam['id']}{tail}", sent)[0] == 404
    record = jhs.raw("GET", f"/students/{sam['id']}/academic-record", academic_year_id=year["id"])
    assert record.status_code == 404
    assert refused(jhs, "POST", "/students", body(science, year, admission_number="Z")) == (403, "OUT_OF_SCOPE")
    assert refused(jhs, "GET", f"/classes/{science['id']}/students")[0] == 404
    assert jhs.patch(f"/students/{esi['id']}", {"last_name": "Addo"})["last_name"] == "Addo"


def test_moving_on_to_shs(jhs, shs, both, db, year, one_a, science):
    esi = add(both, one_a, year)
    move_to_next_year(both, db, esi, None, Outcome.COMPLETED)
    years = open_next(both)
    sent = {"student_id": esi["id"], "class_id": science["id"], "start_date": "2027-09-02"}
    assert refused(jhs, "POST", "/enrollments", sent) == (403, "OUT_OF_SCOPE")
    assert refused(shs, "POST", "/enrollments", sent)[0] == 404
    both.post("/enrollments", sent)
    # The JHS head still reads the JHS years, and changes nothing.
    assert (numbers(jhs), numbers(jhs, moved_on=True), numbers(shs)) == ([], ["GH 001"], ["GH 001"])
    assert (numbers(both, moved_on=True), numbers(shs, moved_on=True)) == ([], [])
    path = f"/students/{esi['id']}"
    seen = jhs.get(path)
    assert [h["class_name"] for h in seen["enrollment_history"]] == ["JHS 1A"]
    assert seen["division"] == "SHS"
    assert len(shs.get(path)["enrollment_history"]) == 2
    assert jhs.get(f"{path}/academic-record", academic_year_id=years["2026/2027"])["terms"] == []
    assert jhs.raw("GET", f"{path}/academic-record", academic_year_id=years["2027/2028"]).status_code == 404
    assert refused(jhs, "PATCH", path, {"last_name": "X"}) == (403, "OUT_OF_SCOPE")
    assert refused(jhs, "PATCH", f"{path}/status", {"status": "INACTIVE"}) == (403, "OUT_OF_SCOPE")
    assert numbers(jhs, academic_year_id=years["2026/2027"]) == ["GH 001"]


def test_another_school_sees_and_changes_nothing(both, other, db, year, one_a):
    student = add(both, one_a, year)
    teacher = both.post("/teachers", TEACHER)["teacher"]
    for path in (f"/students/{student['id']}", f"/teachers/{teacher['id']}"):
        assert refused(other, "GET", path)[0] == 404
        assert refused(other, "PATCH", path, {"last_name": "X"})[0] == 404
        assert refused(other, "PATCH", f"{path}/status", {"status": "INACTIVE"})[0] == 404
        assert refused(other, "POST", f"{path}/reset-password", {})[0] == 404
    assert other.get("/students") == other.get("/teachers") == []
    assert refused(other, "GET", f"/classes/{one_a['id']}/students")[0] == 404
    their_class = other.post("/classes", {"name": "JHS 1A", "level": "JHS 1"})
    other.post(f"/academic-years/{other.post('/academic-years', YEAR)['id']}/open")
    sent = {"student_id": student["id"], "class_id": their_class["id"], "start_date": "2026-09-08"}
    assert refused(other, "POST", "/enrollments", sent)[0] == 404
    assert db.get(User, db.query(Student).one().user_id).last_name == "Boateng"


def test_other_roles(app, both, db, school, year, one_a):
    student, teacher = add(both, one_a, year), both.post("/teachers", TEACHER)["teacher"]
    add_user(db, Role.TEACHER, school, "t@example.com")
    add_user(db, Role.STUDENT, school, "s@example.com", username="akc.s1")
    add_user(db, Role.SUPER_ADMIN, None, "root@example.com")
    reads = {f"/students/{student['id']}", f"/classes/{one_a['id']}/students"}  # for a teacher, only their own (§7.6)
    for email in ("t@example.com", "s@example.com", "root@example.com"):
        api = Api(app, email)
        for method, path, sent in (
            ("GET", "/students", None),
            ("GET", f"/students/{student['id']}", None),
            ("GET", "/students/summary", None),
            ("GET", "/students/export", None),
            ("POST", "/students", body(one_a, year, admission_number="Q1")),
            ("POST", f"/students/{student['id']}/reset-password", {}),
            ("POST", "/enrollments", {}),
            ("GET", f"/classes/{one_a['id']}/students", None),
            ("GET", "/teachers", None),
            ("GET", f"/teachers/{teacher['id']}", None),
            ("POST", "/teachers", TEACHER),
            ("PATCH", f"/teachers/{teacher['id']}/status", {"status": "INACTIVE"}),
        ):
            expected = 404 if email == "t@example.com" and path in reads and method == "GET" else 403
            assert api.raw(method, path, sent).status_code == expected, (email, path)
    assert new_client(app).get("/api/v1/students").status_code == 401


# ---------- teachers ----------


def test_add_and_change_a_teacher(app, both, jhs, db, year):
    made = both.post("/teachers", TEACHER | {"email": "Kofi@Example.com"})
    teacher, account = made["teacher"], made["account"]
    assert account["username"] == "kofi@example.com"
    assert {k: teacher[k] for k in ("display_name", "staff_number", "level", "subjects", "classes", "assignments")} == {
        "display_name": "Kofi Owusu",
        "staff_number": "T-01",
        "level": None,
        "subjects": [],
        "classes": [],
        "assignments": [],
    }
    path = f"/teachers/{teacher['id']}"
    assert both.get(path) == teacher
    # Nobody teaches yet, so every admin of the school may read and change the teacher (§7.5).
    assert jhs.patch(path, {"phone": "+233200000003"})["phone"] == "+233200000003"
    client = new_client(app)
    sign_in(client, account["username"], account["temporary_password"])
    assert client.get(ME).json()["data"]["must_change_password"] is True
    assert both.patch(path, {"email": "new@example.com"})["email"] == "new@example.com"
    assert both.patch(f"{path}/status", {"status": "INACTIVE"})["status"] == "INACTIVE"
    assert client.get(ME).status_code == 401
    assert refused(both, "POST", f"{path}/reset-password", {})[0] == 409
    both.patch(f"{path}/status", {"status": "ACTIVE"})
    new = both.post(f"{path}/reset-password")["account"]
    assert new["username"] == "new@example.com"
    sign_in(new_client(app), new["username"], new["temporary_password"])
    actions = [e.action for e in log(db) if e.action.startswith("teacher.")]
    assert actions[0] == "teacher.create" and actions[-1] == "teacher.reset_password"


def test_teacher_lists_and_export(both, db):
    both.post("/teachers", TEACHER)
    both.post("/teachers", TEACHER | {"staff_number": "T-02", "last_name": "Adu", "email": "b@example.com"})
    assert [t["staff_number"] for t in both.get("/teachers")] == ["T-02", "T-01"]
    assert [t["staff_number"] for t in both.get("/teachers", search="t-01")] == ["T-01"]
    assert both.get("/teachers", level="JHS") == both.get("/teachers", subject_id=str(uuid4())) == []
    assert both.get("/teachers", status="INACTIVE") == []
    lines = both.raw("GET", "/teachers/export").content.decode("utf-8-sig").splitlines()
    assert lines[0] == "Staff No.,Name,Email,Phone,Level,Subjects,Classes,Status"
    assert lines[1].startswith("T-02,Kofi Adu,b@example.com,")
    assert log(db)[-1].action == "teacher.export"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"email": "KOFI@example.com"}, (409, "email", "DUPLICATE")),
        ({"staff_number": "t-01"}, (409, "staff_number", "DUPLICATE")),
        ({"phone": "1"}, (422, "phone", None)),
        ({"email": None}, (422, "email", None)),
        ({"staff_number": " "}, (422, "staff_number", None)),
    ],
)
def test_wrong_teachers(both, db, change, expected):
    both.post("/teachers", TEACHER)
    got = field(both.raw("POST", "/teachers", TEACHER | {"email": "x@example.com", "staff_number": "T-9"} | change))
    assert got[:2] == expected[:2]
    assert expected[2] in (None, got[2])
    assert db.query(User).filter_by(role=Role.TEACHER).count() == 1


def test_a_repeated_teacher_request(both, db):
    key = str(uuid4())
    first, second = (both.raw("POST", "/teachers", TEACHER, key).json()["data"] for _ in range(2))
    assert first["teacher"]["id"] == second["teacher"]["id"]
    assert first["account"]["temporary_password"] != second["account"]["temporary_password"]
    assert db.query(SchoolClass).count() == 0 and db.query(User).filter_by(role=Role.TEACHER).count() == 1
