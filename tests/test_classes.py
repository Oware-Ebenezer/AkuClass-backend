"""Classes, subjects, and the subjects a class takes (contract §9.7, §9.9, §9.10, §10.4, §10.5, §10.16)."""

from uuid import uuid4

import pytest

from app.models import Role, SchoolType
from tests.conftest import add_user
from tests.helpers import Api, add_admin, code, field, log, new_school

MATHS = {"name": "Mathematics", "code": "MAT", "level": "JHS", "category": "CORE", "description": None}
YEAR = {"name": "2026/2027", "start_date": "2026-09-01", "end_date": "2027-07-31"}


@pytest.fixture
def both(app, admin) -> Api:
    return Api(app, admin.email)


@pytest.fixture
def jhs(app, db, school) -> Api:
    add_admin(db, school, "jhs@example.com", "JHS")
    return Api(app, "jhs@example.com")


@pytest.fixture
def other(app, db) -> Api:
    """The admin of another school."""
    add_admin(db, new_school(db), "other@example.com")
    return Api(app, "other@example.com")


@pytest.fixture
def year(both):
    year = both.post("/academic-years", YEAR)
    return both.post(f"/academic-years/{year['id']}/open")


def add_class(api, name, level=None, **more):
    return api.post("/classes", {"name": name, "level": level or name[:5]} | more)


def names(api, path, **query):
    return [x["name"] for x in api.get(path, **query)]


def refused(api, method, path, body=None):
    return code(api.raw(method, path, body))


def link(school_class, subject, year):
    return {"class_id": school_class["id"], "subject_id": subject["id"], "academic_year_id": year["id"]}


# ---------- classes ----------


def test_create_and_change_a_class(both, db, year):
    made = both.post("/classes", {"name": " JHS 1A ", "level": "JHS 1", "section": "A"})
    assert made == {
        "id": made["id"],
        "name": "JHS 1A",
        "division": "JHS",
        "level": "JHS 1",
        "section": "A",
        "student_count": 0,
        "class_teacher": None,
        "academic_year": "2026/2027",
        "status": "ACTIVE",
    }
    path = f"/classes/{made['id']}"
    assert both.get(path) == made
    changed = both.patch(path, {"name": "JHS 1 Gold", "section": " ", "status": "INACTIVE", "level": "SHS 3"})
    assert changed == made | {"name": "JHS 1 Gold", "section": None, "status": "INACTIVE"}  # the level is fixed
    assert [e.action for e in log(db)][-2:] == ["class.create", "class.update"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"name": "jhs 1a"}, (409, "name", "DUPLICATE")),
        ({"name": " "}, (422, "name", "REQUIRED")),
        ({"name": None}, (422, "name", "INVALID")),
        ({"section": "x" * 41}, (422, "section", "TOO_LONG")),
    ],
)
def test_wrong_classes(both, change, expected):
    add_class(both, "JHS 1A")
    second = add_class(both, "JHS 1B")
    assert field(both.raw("POST", "/classes", {"name": "JHS 1C", "level": "JHS 1"} | change)) == expected
    assert field(both.raw("PATCH", f"/classes/{second['id']}", change)) == expected


def test_list_classes(both, year):
    for name in ("SHS 1 Science", "JHS 2A", "JHS 1B", "JHS 1a"):
        add_class(both, name)
    both.patch(f"/classes/{both.get('/classes', search='2A')[0]['id']}", {"status": "INACTIVE"})
    assert names(both, "/classes") == ["JHS 1a", "JHS 1B", "JHS 2A", "SHS 1 Science"]
    assert names(both, "/classes", division="SHS") == ["SHS 1 Science"]
    assert names(both, "/classes", status="ACTIVE", search="jhs") == ["JHS 1a", "JHS 1B"]
    assert names(both, "/classes", page=2, page_size=3) == ["SHS 1 Science"]
    assert both.raw("GET", "/classes", page_size=3).json()["pagination"]["total"] == 4
    assert {c["academic_year"] for c in both.get("/classes", academic_year_id=year["id"])} == {"2026/2027"}
    assert both.raw("GET", "/classes", academic_year_id=str(uuid4())).status_code == 404


def test_classes_of_one_division(both, jhs, db):
    mine, theirs = add_class(both, "JHS 1A"), add_class(both, "SHS 1A")
    assert names(jhs, "/classes") == ["JHS 1A"]
    assert names(jhs, "/classes", division="SHS") == []
    assert refused(jhs, "POST", "/classes", {"name": "SHS 1B", "level": "SHS 1"}) == (403, "OUT_OF_SCOPE")
    for method, path in (("GET", ""), ("PATCH", ""), ("GET", "/subjects")):
        assert refused(jhs, method, f"/classes/{theirs['id']}{path}", {}) == (404, "RESOURCE_NOT_FOUND")
    assert log(db)[-1].outcome == "REFUSED"
    assert jhs.patch(f"/classes/{mine['id']}", {"section": "A"})["section"] == "A"


def test_records_of_another_school(both, other, year):
    school_class, subject = add_class(both, "JHS 1A"), both.post("/subjects", MATHS)
    assert names(other, "/classes") == names(other, "/subjects") == []
    for method, path in (
        ("GET", f"/classes/{school_class['id']}"),
        ("PATCH", f"/classes/{school_class['id']}"),
        ("GET", f"/subjects/{subject['id']}"),
        ("PATCH", f"/subjects/{subject['id']}"),
    ):
        assert refused(other, method, path, {}) == (404, "RESOURCE_NOT_FOUND")
    own = add_class(other, "JHS 1A")  # names are free in another school
    assert refused(other, "POST", "/class-subjects", link(school_class, subject, year))[0] == 404
    assert refused(other, "POST", "/class-subjects", link(own, subject, year))[0] == 404  # not their year
    own_year = other.post("/academic-years", YEAR)
    assert field(other.raw("POST", "/class-subjects", link(own, subject, own_year))) == (422, "subject_id", "INVALID")


def test_only_admins(app, db, school, both):
    add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    root = Api(app, "root@example.com")
    for path in ("/classes", "/subjects", "/classes/export", "/subjects/export", f"/classes/{uuid4()}"):
        assert refused(root, "GET", path) == (403, "FORBIDDEN")
    assert refused(root, "POST", "/subjects", MATHS) == (403, "FORBIDDEN")


# ---------- subjects ----------


def test_create_and_change_a_subject(both):
    made = both.post("/subjects", MATHS | {"code": " mat ", "description": " "})
    assert made == MATHS | {"id": made["id"], "class_count": 0, "status": "ACTIVE"}
    path = f"/subjects/{made['id']}"
    assert both.get(path) == made | {"classes": [], "teachers": []}
    changed = both.patch(path, {"description": "Numbers", "category": "SCIENCE", "status": "INACTIVE", "level": "SHS"})
    assert changed == made | {
        "description": "Numbers",
        "category": "SCIENCE",
        "status": "INACTIVE",
        "level": "SHS",
    }


def test_the_code_is_optional(both):
    first = both.post("/subjects", {k: v for k, v in MATHS.items() if k != "code"})
    second = both.post("/subjects", MATHS | {"name": "English", "code": " "})
    assert (first["code"], second["code"]) == (None, None)
    assert names(both, "/subjects", search="eng") == ["English"]
    path = f"/subjects/{first['id']}"
    assert both.patch(path, {"code": "mat"})["code"] == "MAT"
    assert both.patch(path, {"code": None})["code"] is None
    assert both.raw("GET", "/subjects/export").text.splitlines()[1] == ",English,JHS,CORE,0,ACTIVE"


def test_the_same_subject_in_both_divisions(both, year):
    jhs = both.post("/subjects", MATHS)
    shs = both.post("/subjects", MATHS | {"level": "SHS"})  # the same name and code
    assert [s["level"] for s in both.get("/subjects")] == ["JHS", "SHS"]
    assert field(both.raw("PATCH", f"/subjects/{shs['id']}", {"level": "JHS"})) == (409, "name", "DUPLICATE")
    school_class = add_class(both, "SHS 1A")
    assert field(both.raw("POST", "/class-subjects", link(school_class, jhs, year))) == (422, "subject_id", "INVALID")
    both.post("/class-subjects", link(school_class, shs, year))


def test_elective_categories_are_only_for_shs(both):
    wrong = (422, "category", "INVALID")
    assert field(both.raw("POST", "/subjects", MATHS | {"category": "BUSINESS"})) == wrong
    core = both.post("/subjects", MATHS)
    assert field(both.raw("PATCH", f"/subjects/{core['id']}", {"category": "SCIENCE"})) == wrong
    elective = both.post("/subjects", MATHS | {"level": "SHS", "category": "SCIENCE"})
    path = f"/subjects/{elective['id']}"
    assert field(both.raw("PATCH", path, {"level": "JHS", "name": "Science"})) == wrong
    moved = both.patch(path, {"level": "JHS", "name": "Science", "code": "SCI", "category": "CORE"})
    assert (moved["level"], moved["category"]) == ("JHS", "CORE")


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"name": "MATHEMATICS"}, (409, "name", "DUPLICATE")),
        ({"code": "mat"}, (409, "code", "DUPLICATE")),
        ({"level": "BOTH"}, (422, "level", "INVALID")),
        ({"code": "x" * 13}, (422, "code", "TOO_LONG")),
        ({"category": "SPORT"}, (422, "category", "INVALID")),
    ],
)
def test_wrong_subjects(both, change, expected):
    both.post("/subjects", MATHS)
    physics = MATHS | {"name": "Physics", "code": "PHY"}
    assert field(both.raw("POST", "/subjects", physics | change)) == expected
    second = both.post("/subjects", physics)
    assert field(both.raw("PATCH", f"/subjects/{second['id']}", change)) == expected


def test_list_subjects(both, jhs):
    for name, short, level, category in (
        ("physics", "PHY", "SHS", "SCIENCE"),
        ("English", "ENG", "JHS", "CORE"),
        ("BDT", "BDT", "JHS", "CORE"),
    ):
        body = {"name": name, "code": short, "level": level, "category": category, "description": f"About {short}_"}
        both.post("/subjects", body)
    assert names(both, "/subjects") == ["BDT", "English", "physics"]
    assert names(both, "/subjects", level="JHS") == ["BDT", "English"]
    assert names(both, "/subjects", category="CORE", search="eng") == ["English"]
    assert names(both, "/subjects", search="phy_") == ["physics"]
    assert names(jhs, "/subjects") == ["BDT", "English"]
    assert names(jhs, "/subjects", level="SHS") == []


def test_subjects_of_one_division(both, jhs):
    physics = both.post("/subjects", MATHS | {"name": "Physics", "code": "PHY", "level": "SHS"})
    assert refused(jhs, "PATCH", f"/subjects/{physics['id']}", {"name": "x"}) == (404, "RESOURCE_NOT_FOUND")
    assert refused(jhs, "POST", "/subjects", MATHS | {"level": "SHS"}) == (403, "OUT_OF_SCOPE")
    own = jhs.post("/subjects", MATHS)
    assert refused(jhs, "PATCH", f"/subjects/{own['id']}", {"level": "SHS"}) == (403, "OUT_OF_SCOPE")
    assert jhs.patch(f"/subjects/{own['id']}", {"name": "Maths"})["name"] == "Maths"


def test_a_school_with_one_division(app, db):
    school = new_school(db, "JHS")
    add_admin(db, school, "one@example.com", "JHS")
    one = Api(app, "one@example.com")
    assert field(one.raw("POST", "/subjects", MATHS | {"level": "SHS"})) == (422, "level", "INVALID")
    assert field(one.raw("POST", "/classes", {"name": "x", "level": "SHS 1"})) == (422, "level", "INVALID")


def test_subjects_of_a_division_the_school_gave_up(both, db, school, admin):
    both.post("/subjects", MATHS)
    both.post("/subjects", MATHS | {"level": "SHS"})
    school.school_type, admin.administrative_scope = SchoolType.JHS, "JHS"
    db.commit()
    assert [s["level"] for s in both.get("/subjects")] == ["JHS"]
    assert both.get("/subjects", level="SHS") == []


# ---------- the subjects a class takes ----------


def test_a_class_takes_subjects(both, jhs, year):
    one, two = add_class(both, "JHS 1A"), add_class(both, "JHS 1B")
    maths = both.post("/subjects", MATHS)
    english = both.post("/subjects", MATHS | {"name": "English", "code": "ENG", "level": "JHS"})
    made = both.post("/class-subjects", link(one, maths, year))
    named = {"id": maths["id"], "name": "Mathematics"}
    assert made == {"id": made["id"], "subject": named, "teacher": None, "teacher_assignment_id": None}
    jhs.post("/class-subjects", link(one, english, year))
    both.post("/class-subjects", link(two, maths, year))
    path = f"/classes/{one['id']}/subjects"
    assert [s["subject"]["name"] for s in both.get(path, page_size=100)] == ["English", "Mathematics"]
    assert both.get(path, academic_year_id=year["id"]) == both.get(path)

    detail = both.get(f"/subjects/{maths['id']}")
    assert (detail["class_count"], [c["name"] for c in detail["classes"]]) == (2, ["JHS 1A", "JHS 1B"])
    assert jhs.get(f"/subjects/{maths['id']}") == detail
    assert field(both.raw("PATCH", f"/subjects/{maths['id']}", {"level": "SHS"})) == (409, "level", "INVALID")
    assert both.patch(f"/subjects/{maths['id']}", {"level": "JHS", "name": "Maths"})["name"] == "Maths"


def test_subjects_a_class_cannot_take(both, year):
    school_class = add_class(both, "JHS 1A")
    maths = both.post("/subjects", MATHS)
    physics = both.post("/subjects", MATHS | {"name": "Physics", "code": "PHY", "level": "SHS"})
    old = both.post("/subjects", MATHS | {"name": "Latin", "code": "LAT"})
    both.patch(f"/subjects/{old['id']}", {"status": "INACTIVE"})

    def answer(subject, **more):
        return both.raw("POST", "/class-subjects", link(school_class, subject, year) | more)

    assert field(answer(physics)) == field(answer(old)) == (422, "subject_id", "INVALID")
    assert field(answer(maths, subject_id=str(uuid4()))) == (422, "subject_id", "INVALID")
    assert answer(maths).status_code == 201
    assert field(answer(maths)) == (409, "subject_id", "DUPLICATE")
    both.post(f"/academic-years/{year['id']}/close")
    assert both.get(f"/classes/{school_class['id']}/subjects") == []  # no year is open
    english = both.post("/subjects", MATHS | {"name": "English", "code": "ENG"})
    assert code(answer(english)) == (409, "CONFLICT")
    both.post(f"/academic-years/{year['id']}/open")
    both.patch(f"/classes/{school_class['id']}", {"status": "INACTIVE"})
    assert field(answer(english)) == (422, "class_id", "INVALID")


def test_who_teaches_what_in_a_term(both, year):
    dates = {"start_date": "2026-09-08", "end_date": "2026-12-17"}
    body = {"division": "JHS", "name": "Term 1", "sequence": 1} | dates
    term = both.post(f"/academic-years/{year['id']}/terms", body)
    one, _ = add_class(both, "JHS 1A"), add_class(both, "SHS 1A")
    empty = add_class(both, "JHS 2A")
    both.patch(f"/classes/{add_class(both, 'JHS 3A')['id']}", {"status": "INACTIVE"})
    maths = both.post("/subjects", MATHS)
    both.post("/class-subjects", link(one, maths, year))
    assert both.get(f"/terms/{term['id']}/teaching") == [
        {
            "class": {"id": one["id"], "name": "JHS 1A"},
            "class_teacher": None,
            "subjects": [{"subject": {"id": maths["id"], "name": "Mathematics"}, "teacher": None}],
        },
        {"class": {"id": empty["id"], "name": "JHS 2A"}, "class_teacher": None, "subjects": []},
    ]
    assert both.get(f"/terms/{term['id']}/closing-check") == {"missing_results": [], "not_released": []}


def test_a_division_with_active_classes_is_not_removed(app, both, jhs, db, school, admin):
    add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    root = Api(app, "root@example.com")
    admin.administrative_scope = "JHS"
    db.commit()
    shs = add_admin(db, school, "shs@example.com", "SHS")
    head = Api(app, "shs@example.com")
    school_class = add_class(head, "SHS 1A")
    shs.administrative_scope = "JHS"
    db.commit()
    answer = root.raw("PATCH", f"/schools/{school.id}", {"school_type": "JHS"})
    assert field(answer) == (409, "school_type", "INVALID")
    assert "active SHS classes" in answer.text
    shs.administrative_scope = "SHS"
    db.commit()
    head.patch(f"/classes/{school_class['id']}", {"status": "INACTIVE"})
    shs.administrative_scope = "JHS"
    db.commit()
    root.patch(f"/schools/{school.id}", {"school_type": "JHS"})


# ---------- exports ----------


def test_exports(both, jhs, db, year):
    add_class(both, "JHS 1A", section="=1+1")
    add_class(both, 'SHS 1 "Nkɛtia", B', "SHS 1")
    both.post("/subjects", MATHS | {"code": "-MAT"})
    answer = both.raw("GET", "/classes/export", format="csv", search="")
    assert answer.headers["content-type"].startswith("text/csv")
    assert answer.content.decode("utf-8") == (
        "\ufeffClass,Level,Section,Division,Class Teacher,Students,Academic Year,Status\r\n"
        "JHS 1A,JHS 1,'=1+1,JHS,,0,2026/2027,ACTIVE\r\n"
        '"SHS 1 ""Nkɛtia"", B",SHS 1,,SHS,,0,2026/2027,ACTIVE\r\n'
    )
    assert log(db)[-1].action == "class.export"
    assert "SHS" not in jhs.raw("GET", "/classes/export").text
    assert both.raw("GET", "/classes/export", format="pdf").status_code == 422
    subjects = both.raw("GET", "/subjects/export", category="CORE").text.splitlines()
    assert subjects[1] == "'-MAT,Mathematics,JHS,CORE,0,ACTIVE"
