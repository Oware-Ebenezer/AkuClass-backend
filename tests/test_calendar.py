"""Academic years and terms (contract §9.5, §9.6, §10.17)."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models import AcademicYear, Role, SchoolType, Term
from tests.conftest import add_user
from tests.helpers import ME, Api, add_admin, code, field, log, new_school

YEAR = {"name": "2026/2027", "start_date": "2026-09-01", "end_date": "2027-07-31"}
NEXT = {"name": "2027/2028", "start_date": "2027-09-01", "end_date": "2028-07-31"}
TERM = {"division": "JHS", "name": "Term 1", "sequence": 1, "start_date": "2026-09-08", "end_date": "2026-12-17"}
TERM_2 = TERM | {"name": "Term 2", "sequence": 2, "start_date": "2027-01-05", "end_date": "2027-03-25"}
SEMESTER = TERM | {"division": "SHS", "name": "Semester 1", "end_date": "2027-01-29"}


@pytest.fixture
def both(app, admin) -> Api:
    return Api(app, admin.email)


@pytest.fixture
def jhs(app, db, school) -> Api:
    add_admin(db, school, "jhs@example.com", "JHS")
    return Api(app, "jhs@example.com")


@pytest.fixture
def year(both):
    return both.post("/academic-years", YEAR)


def years(api):
    return [(y["name"], y["status"], [t["name"] for t in y["terms"]]) for y in api.get("/academic-years")]


def terms_of(api, year, *bodies):
    return [api.post(f"/academic-years/{year['id']}/terms", b) for b in bodies]


def refused(api, method, path, body=None):
    return code(api.raw(method, path, body))


# ---------- creating and changing ----------


def test_a_schools_first_year(both, db, admin):
    assert both.get("/academic-years") == []
    year = both.post("/academic-years", YEAR | {"name": " 2026/2027 "})
    assert year == YEAR | {"id": year["id"], "status": "PLANNED", "terms": []}
    first, second = terms_of(both, year, SEMESTER, TERM)
    assert first == SEMESTER | {"id": first["id"], "status": "PLANNED"}
    both.post("/academic-years", NEXT)
    assert years(both) == [("2027/2028", "PLANNED", []), ("2026/2027", "PLANNED", ["Term 1", "Semester 1"])]
    assert len(both.get("/academic-years", status="PLANNED")) == 2
    assert both.get("/academic-years", status="ACTIVE") == []

    context = both.get("/auth/me")["academic_context"]
    assert context == {"academic_year": None, "terms": []}
    assert both.post(f"/academic-years/{year['id']}/open")["status"] == "ACTIVE"
    assert both.post(f"/terms/{second['id']}/open")["status"] == "ACTIVE"
    assert both.get("/auth/me")["academic_context"] == {
        "academic_year": {"id": year["id"], "name": "2026/2027"},
        "terms": [{"id": second["id"], "name": "Term 1", "division": "JHS"}],
    }
    actions = [(e.action, str(e.entity_id)) for e in log(db) if e.actor_user_id == admin.id][1:]
    assert actions[0] == ("academic_year.create", year["id"])
    assert actions[-2:] == [("academic_year.open", year["id"]), ("term.open", second["id"])]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"name": "2026/2027"}, (409, "name", "DUPLICATE")),
        ({"name": ""}, (422, "name", "REQUIRED")),
        ({"end_date": "2027-09-01"}, (422, "end_date", "INVALID")),
        ({"start_date": "2027-07-31"}, (422, "start_date", "INVALID")),  # the last day of the other year
        ({"start_date": "soon"}, (422, "start_date", "INVALID")),
        ({"start_date": None}, (422, "start_date", "INVALID")),
    ],
)
def test_wrong_years(both, year, change, expected):
    assert field(both.raw("POST", "/academic-years", NEXT | change)) == expected
    other = both.post("/academic-years", NEXT)
    assert field(both.raw("PATCH", f"/academic-years/{other['id']}", change)) == expected


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"start_date": "2026-12-17"}, "start_date"),
        ({"start_date": "2026-08-30", "end_date": "2026-09-05"}, "start_date"),
        ({"end_date": "2027-08-01"}, "end_date"),
        ({"end_date": "2026-01-01"}, "end_date"),
    ],
)
def test_wrong_terms(both, year, change, expected):
    terms_of(both, year, TERM, SEMESTER)  # different divisions may overlap
    path = f"/academic-years/{year['id']}/terms"
    assert field(both.raw("POST", path, TERM_2 | change)) == (422, expected, "INVALID")
    second = both.post(path, TERM_2)
    assert field(both.raw("PATCH", f"/terms/{second['id']}", change)) == (422, expected, "INVALID")
    assert field(both.raw("POST", path, TERM_2 | {"start_date": "2027-04-20", "end_date": "2027-07-22"})) == (
        409,
        "sequence",
        "DUPLICATE",
    )


def test_changing_dates(both, year):
    term, _ = terms_of(both, year, TERM, SEMESTER)
    path = f"/academic-years/{year['id']}"
    assert both.patch(path, {"end_date": "2027-08-31"})["end_date"] == "2027-08-31"
    assert field(both.raw("PATCH", path, {"start_date": "2026-09-10"})) == (422, "start_date", "INVALID")
    assert field(both.raw("PATCH", path, {"end_date": "2027-01-01"})) == (422, "end_date", "INVALID")
    changed = both.patch(f"/terms/{term['id']}", {"name": "First term", "division": "SHS", "sequence": 3})
    assert (changed["name"], changed["division"], changed["sequence"]) == ("First term", "JHS", 1)


# ---------- opening and closing ----------


def test_opening_and_closing(both, year):
    later = both.post("/academic-years", NEXT)
    one, two, semester = terms_of(both, year, TERM, TERM_2, SEMESTER)

    def do(what, thing):
        kind = "terms" if "division" in thing else "academic-years"
        return both.raw("POST", f"/{kind}/{thing['id']}/{what}", {}).status_code

    assert do("open", one) == 409  # the year is not open
    assert (do("open", year), do("open", year), do("open", later)) == (200, 409, 409)
    assert (do("open", one), do("open", two), do("open", semester)) == (200, 409, 200)
    refusal = both.raw("POST", f"/academic-years/{year['id']}/close", {})
    assert refusal.json()["error"]["message"] == "Close JHS Term 1 and SHS Semester 1 first."
    assert (do("close", one), do("close", one)) == (200, 409)
    assert (do("open", one), do("close", one)) == (200, 200)  # closed by mistake
    assert (do("open", two), do("close", two)) == (200, 200)
    assert do("open", one) == 409  # a later term has been opened
    assert (do("close", semester), do("close", year)) == (200, 200)
    assert do("open", semester) == 409

    path = f"/academic-years/{year['id']}"
    assert refused(both, "PATCH", path, {"name": "x"}) == (409, "CONFLICT")
    assert refused(both, "PATCH", f"/terms/{one['id']}", {"name": "x"}) == (409, "CONFLICT")
    third = TERM_2 | {"sequence": 3, "start_date": "2027-04-20", "end_date": "2027-07-22"}
    assert refused(both, "POST", f"{path}/terms", third) == (409, "CONFLICT")
    assert (do("open", year), do("close", year)) == (200, 200)
    assert (do("open", later), do("close", later)) == (200, 200)
    assert do("open", year) == 409  # a later year has been opened


def test_a_school_can_start_in_the_middle_of_a_year(both, year):
    _, two = terms_of(both, year, TERM, TERM_2)
    both.post(f"/academic-years/{year['id']}/open")
    assert both.post(f"/terms/{two['id']}/open")["status"] == "ACTIVE"


def test_the_same_opening_sent_twice(both, year):
    path = f"/academic-years/{year['id']}/open"
    first, second = (both.raw("POST", path, {}, key="k") for _ in range(2))
    assert (first.status_code, first.json()) == (second.status_code, second.json())
    assert second.status_code == 200


def test_opening_two_at_the_same_moment(both, db, year):
    ids = [year["id"], both.post("/academic-years", NEXT)["id"]]
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda i: both.raw("POST", f"/academic-years/{i}/open", {}).status_code, ids))
    assert sorted(codes) == [200, 409]


def test_overlapping_years_at_the_same_moment(both, db):
    bodies = [YEAR | {"name": f"Year {i}"} for i in range(4)]
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda b: both.raw("POST", "/academic-years", b).status_code, bodies))
    assert sorted(codes) == [201, 422, 422, 422]


# ---------- deleting ----------


def test_deleting(both, db, year):
    term, _ = terms_of(both, year, TERM, SEMESTER)
    both.ok("DELETE", f"/terms/{term['id']}")
    assert years(both) == [("2026/2027", "PLANNED", ["Semester 1"])]
    school_class = both.post("/classes", {"name": "JHS 1A", "level": "JHS 1"})
    subject = both.post("/subjects", {"name": "Maths", "code": "MAT", "level": "JHS", "category": "CORE"})
    link = {"class_id": school_class["id"], "subject_id": subject["id"], "academic_year_id": year["id"]}
    both.post("/class-subjects", link)
    assert refused(both, "DELETE", f"/academic-years/{year['id']}") == (409, "CONFLICT")
    empty = both.post("/academic-years", NEXT)
    moved = {"start_date": "2027-09-08", "end_date": "2027-12-17"}
    terms_of(both, empty, TERM | moved)
    both.ok("DELETE", f"/academic-years/{empty['id']}")
    assert len(years(both)) == 1
    assert db.scalar(select(func.count(Term.id))) == 1


# ---------- who may ----------


def test_the_head_of_one_division(both, jhs, year):
    term, semester = terms_of(both, year, TERM, SEMESTER)
    assert years(jhs) == [("2026/2027", "PLANNED", ["Term 1"])]
    path = f"/academic-years/{year['id']}"
    for method, address, body in (
        ("POST", "/academic-years", NEXT),
        ("PATCH", path, {"name": "x"}),
        ("POST", f"{path}/open", {}),
        ("POST", f"{path}/close", {}),
        ("DELETE", path, None),
        ("POST", f"{path}/terms", SEMESTER | {"sequence": 2}),
    ):
        assert refused(jhs, method, address, body) == (403, "OUT_OF_SCOPE")
    for method, suffix in (("PATCH", ""), ("DELETE", ""), ("POST", "/open"), ("POST", "/close")):
        assert refused(jhs, method, f"/terms/{semester['id']}{suffix}", {}) == (404, "RESOURCE_NOT_FOUND")
    for suffix in ("closing-check", "teaching"):
        assert jhs.raw("GET", f"/terms/{semester['id']}/{suffix}").status_code == 404
    both.post(f"{path}/open")
    both.post(f"/terms/{semester['id']}/open")
    jhs.post(f"/terms/{term['id']}/open")
    jhs.patch(f"/terms/{term['id']}", {"name": "First term"})
    assert [t["division"] for t in jhs.get("/auth/me")["academic_context"]["terms"]] == ["JHS"]
    assert [t["division"] for t in both.get("/auth/me")["academic_context"]["terms"]] == ["JHS", "SHS"]


def test_another_school_sees_and_changes_nothing(app, both, db, year):
    term = terms_of(both, year, TERM)[0]
    add_admin(db, new_school(db), "other@example.com")
    other = Api(app, "other@example.com")
    assert years(other) == []
    other.post("/academic-years", YEAR)  # the same name and dates are free here
    for method, path, body in (
        ("PATCH", f"/academic-years/{year['id']}", {"name": "x"}),
        ("POST", f"/academic-years/{year['id']}/open", {}),
        ("DELETE", f"/academic-years/{year['id']}", None),
        ("POST", f"/academic-years/{year['id']}/terms", TERM_2),
        ("PATCH", f"/terms/{term['id']}", {"name": "x"}),
        ("DELETE", f"/terms/{term['id']}", None),
        ("PATCH", f"/terms/{uuid4()}", {"name": "x"}),
    ):
        assert refused(other, method, path, body) == (404, "RESOURCE_NOT_FOUND")
    refusals = [e for e in log(db) if e.outcome == "REFUSED"]
    assert len(refusals) == 6  # all but the term that does not exist
    assert {str(e.school_id) for e in refusals} == {other.get("/auth/me")["school"]["id"]}


def test_other_roles(app, db, school, year):
    add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    add_user(db, Role.STUDENT, school, username="sample1.1")
    for login in ("root@example.com", "sample1.1"):
        someone = Api(app, login)
        assert refused(someone, "GET", "/academic-years") == (403, "FORBIDDEN")
        assert refused(someone, "POST", "/academic-years", NEXT) == (403, "FORBIDDEN")
    assert Api(app, "sample1.1").get("/auth/me")["academic_context"] == {"academic_year": None, "terms": []}


# ---------- a school with one division, and what the Super Admin sees ----------


def test_a_school_that_gives_up_a_division(app, both, db, school, admin, year):
    _, semester = terms_of(both, year, TERM, SEMESTER)
    both.post(f"/academic-years/{year['id']}/open")
    both.post(f"/terms/{semester['id']}/open")
    school.school_type = SchoolType.JHS
    admin.administrative_scope = "JHS"
    db.commit()
    assert years(both) == [("2026/2027", "ACTIVE", ["Term 1"])]
    bad = both.raw("POST", f"/academic-years/{year['id']}/terms", SEMESTER | {"sequence": 2})
    assert field(bad) == (422, "division", "INVALID")
    both.post(f"/academic-years/{year['id']}/close")  # the hidden semester does not stand in the way
    db.expire_all()
    assert set(db.scalars(select(Term.status))) == {"PLANNED", "CLOSED"}


def test_the_super_admin_sees_the_active_year(app, both, db, school, year):
    add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    root = Api(app, "root@example.com")

    def seen():
        attention = root.get("/dashboard/super-admin")["attention"]
        return root.get(f"/schools/{school.id}")["active_academic_year"], [a["reasons"] for a in attention]

    assert seen() == (None, [["NO_ACTIVE_YEAR"]])
    both.post(f"/academic-years/{year['id']}/open")
    assert seen() == ({"id": year["id"], "name": "2026/2027"}, [])


def test_the_database_allows_one_active_year(db, school):
    from sqlalchemy.exc import IntegrityError

    for start in (2026, 2027):
        dates = {"start_date": f"{start}-09-01", "end_date": f"{start + 1}-07-01"}
        db.add(AcademicYear(school_id=school.id, name=str(start), status="ACTIVE", **dates))
    with pytest.raises(IntegrityError, match="uq_academic_years_active"):
        db.commit()


def test_me_still_answers_during_a_password_change(both, admin, db):
    admin.must_change_password = True
    db.commit()
    assert both.client.get(ME).status_code == 200
    assert refused(both, "GET", "/academic-years") == (403, "PASSWORD_CHANGE_REQUIRED")
