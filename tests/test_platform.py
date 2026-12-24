"""Schools, school admins, the Super Admin dashboard and the audit log (contract §10.12, §10.18–§10.20)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, IdempotencyKey, RefreshSession, Role, School, SchoolType, Scope, User, UserStatus
from tests.conftest import add_user, new_client, sign_in
from tests.test_auth import ME, code, log

API = "/api/v1"
NEW_SCHOOL = {"name": "Hillside School", "code": "hls04", "school_type": "JHS_SHS"}
NEW_ADMIN = {"first_name": "Efua", "last_name": "Nyarko", "email": "Efua@Example.com", "administrative_scope": "BOTH"}


@pytest.fixture
def root(client, db) -> User:
    user = add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    sign_in(client, "root@example.com")
    return user


def post(client, path, body, key=None):
    return client.post(API + path, json=body, headers={"Idempotency-Key": key or str(uuid4())})


def patch(client, path, body):
    return client.patch(API + path, json=body)


def get(client, path, **query):
    return client.get(API + path, params=query)


def field(answer):
    error = answer.json()["error"]
    return answer.status_code, error["details"][0]["field"], error["details"][0]["code"]


def names(answer):
    assert answer.status_code == 200, answer.text
    return [s["name"] for s in answer.json()["data"]]


def last(db):
    entry = log(db)[-1]
    return entry.action, entry.outcome, entry.error_code


# ---------- who may ----------


def test_only_a_super_admin(client, db, admin, school):
    sign_in(client)
    school_id = school.id
    answers = [
        get(client, "/schools"),
        get(client, f"/schools/{school_id}"),
        get(client, f"/schools/{school_id}/admins"),
        get(client, "/audit-logs"),
        get(client, "/dashboard/super-admin"),
        post(client, "/schools", NEW_SCHOOL),
        patch(client, f"/schools/{school_id}", {"name": "Mine"}),
        patch(client, f"/schools/{school_id}/status", {"status": "SUSPENDED"}),
        post(client, f"/schools/{school_id}/admins", NEW_ADMIN),
        patch(client, f"/school-admins/{admin.id}", {"administrative_scope": "JHS"}),
        patch(client, f"/school-admins/{admin.id}/status", {"status": "INACTIVE"}),
        client.post(f"{API}/school-admins/{admin.id}/reset-password"),
    ]
    assert {code(a) for a in answers} == {(403, "FORBIDDEN")}
    assert len([e for e in log(db) if e.outcome == "REFUSED"]) == 7  # every attempt to change something
    assert new_client(client.app).get(f"{API}/schools").status_code == 401


# ---------- schools ----------


def test_create_a_school(client, db, root):
    answer = post(client, "/schools", NEW_SCHOOL | {"name": "  Hillside School ", "address": " ", "email": "Of@Ex.com"})
    assert answer.status_code == 201
    data = answer.json()["data"]
    created = data.pop("created_at")
    assert created.endswith("Z")
    assert data == {
        "id": data["id"],
        "name": "Hillside School",
        "code": "HLS04",
        "school_type": "JHS_SHS",
        "status": "ACTIVE",
        "counts": {"students": 0, "teachers": 0, "active_admins": 0},
        "address": None,
        "phone": None,
        "email": "of@ex.com",
        "active_academic_year": None,
    }
    assert get(client, f"/schools/{data['id']}").json()["data"] == data | {"created_at": created}
    entry = log(db)[-1]
    assert (entry.action, entry.outcome, entry.actor_user_id) == ("school.create", "SUCCESS", root.id)
    assert str(entry.school_id) == str(entry.entity_id) == data["id"]


def test_the_same_school_is_not_made_twice(client, db, root):
    first, second = (post(client, "/schools", NEW_SCHOOL, key="k") for _ in range(2))
    assert first.json() == second.json()
    assert field(post(client, "/schools", NEW_SCHOOL)) == (409, "code", "DUPLICATE")
    assert last(db) == ("school.create", "REFUSED", "CONFLICT")
    assert db.scalar(select(func.count(School.id))) == 1


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"name": "  "}, ("name", "REQUIRED")),
        ({"name": "x" * 151}, ("name", "TOO_LONG")),
        ({"name": None}, ("name", "INVALID")),
        ({"name": "a\x00b"}, ("name", "INVALID")),
        ({"email": "a\x00b@example.com"}, ("email", "INVALID")),
        ({"code": "ab"}, ("code", "INVALID")),
        ({"code": "AB 12"}, ("code", "INVALID")),
        ({"code": "ÄBC12"}, ("code", "INVALID")),
        ({"school_type": "PRIMARY"}, ("school_type", "INVALID")),
        ({"phone": "0322000000"}, ("phone", "INVALID")),
        ({"email": "office"}, ("email", "INVALID")),
    ],
)
def test_wrong_school_details(client, db, root, school, change, expected):
    for answer in (post(client, "/schools", NEW_SCHOOL | change), patch(client, f"/schools/{school.id}", change)):
        assert field(answer) == (422, *expected)


def test_a_long_text_says_how_long_it_may_be(client, db, root):
    answer = post(client, "/schools", NEW_SCHOOL | {"address": "x" * 301})
    assert answer.json()["error"]["details"][0]["message"] == "Use at most 300 characters."


def test_change_only_what_was_sent(client, db, root, school):
    path = f"/schools/{school.id}"
    assert patch(client, path, {"phone": "+233322000000", "address": "Kumasi"}).status_code == 200
    data = patch(client, path, {"code": "new01", "address": None}).json()["data"]
    assert (data["name"], data["code"], data["phone"], data["address"]) == (
        "Sample School",
        "NEW01",
        "+233322000000",
        None,
    )
    assert log(db)[-1].details == {"fields": ["code", "address"]}


def test_a_code_is_fixed_once_there_is_a_student(client, db, root, school):
    student = add_user(db, Role.STUDENT, school, username="sample1.1")
    student.status = UserStatus.INACTIVE
    db.commit()
    path = f"/schools/{school.id}"
    assert field(patch(client, path, {"code": "OTHER"})) == (409, "code", "INVALID")
    assert last(db) == ("school.update", "REFUSED", "CONFLICT")
    assert log(db)[-1].school_id == school.id
    assert patch(client, path, {"code": "sample1", "name": "New name"}).status_code == 200


def test_divisions_in_use_are_not_removed(client, db, root, school, admin):
    path, admin_path = f"/schools/{school.id}", f"/school-admins/{admin.id}"
    for kind in ("JHS", "SHS"):
        assert field(patch(client, path, {"school_type": kind})) == (409, "school_type", "INVALID")
    assert patch(client, admin_path, {"administrative_scope": "SHS"}).status_code == 200
    assert patch(client, path, {"school_type": "JHS"}).status_code == 409
    assert patch(client, path, {"school_type": "SHS"}).status_code == 200
    assert patch(client, path, {"school_type": "JHS"}).status_code == 409
    assert patch(client, path, {"school_type": "JHS_SHS"}).status_code == 200  # adding is always allowed
    db.refresh(admin)
    assert admin.administrative_scope == Scope.SHS


def test_suspending_signs_everyone_in_the_school_out(app, client, db, root, school, admin):
    member = new_client(app)
    sign_in(member)
    path = f"/schools/{school.id}/status"
    assert patch(client, path, {"status": "SUSPENDED"}).json()["data"]["status"] == "SUSPENDED"
    assert member.get(ME).status_code == 401
    assert code(member.post(f"{API}/auth/login", json={"login": admin.email, "password": "sample-password"})) == (
        403,
        "ACCOUNT_INACTIVE",
    )
    assert client.get(ME).status_code == 200
    assert patch(client, path, {"status": "ACTIVE"}).status_code == 200
    assert member.get(ME).status_code == 401  # the old session stays ended
    sign_in(member)
    assert patch(client, path, {"status": "ACTIVE"}).status_code == 200
    assert member.get(ME).status_code == 200  # nothing changed, so nobody is signed out
    assert patch(client, path, {"status": "CLOSED"}).status_code == 422


def test_list_schools(client, db, root):
    for i, (name, kind) in enumerate([("beta", "JHS"), ("Alpha", "SHS"), ("Gamma 100%", "JHS"), ("delta", "JHS_SHS")]):
        db.add(School(name=name, code=f"SCH0{i}", school_type=kind, status="SUSPENDED" if i == 2 else "ACTIVE"))
    db.commit()
    assert names(get(client, "/schools")) == ["Alpha", "beta", "delta", "Gamma 100%"]
    page = get(client, "/schools", page=2, page_size=3)
    assert names(page) == ["Gamma 100%"]
    assert page.json()["pagination"] == {"page": 2, "page_size": 3, "total": 4, "total_pages": 2}
    assert names(get(client, "/schools", search="ALPH")) == ["Alpha"]
    assert names(get(client, "/schools", search="sch03")) == ["delta"]
    assert names(get(client, "/schools", search="%")) == ["Gamma 100%"]
    assert names(get(client, "/schools", status="ACTIVE", school_type="JHS")) == ["beta"]
    empty = get(client, "/schools", search="nothing").json()
    assert (empty["data"], empty["pagination"]["total_pages"]) == ([], 1)
    for wrong in ({"page": 0}, {"page_size": 101}, {"status": "X"}, {"page": 10**30}):
        assert get(client, "/schools", **wrong).status_code == 422


def test_counts_hold_only_active_people(client, db, root, school, admin):
    add_user(db, Role.STUDENT, school, username="a.1")
    add_user(db, Role.STUDENT, school, username="a.2", status=UserStatus.INACTIVE)
    add_user(db, Role.TEACHER, school, "t@example.com")
    add_user(db, Role.SCHOOL_ADMIN, school, "x@example.com", administrative_scope="JHS", status="SUSPENDED")
    expected = {"students": 1, "teachers": 1, "active_admins": 1}
    assert get(client, "/schools").json()["data"][0]["counts"] == expected
    assert get(client, f"/schools/{school.id}").json()["data"]["counts"] == expected


def test_what_does_not_exist(client, db, root, school):
    teacher = add_user(db, Role.TEACHER, school, "t@example.com")
    for path in ("/schools/nonsense", f"/schools/{uuid4()}", f"/schools/{uuid4()}/admins"):
        assert code(get(client, path)) == (404, "RESOURCE_NOT_FOUND")
    assert code(post(client, f"/schools/{uuid4()}/admins", NEW_ADMIN)) == (404, "RESOURCE_NOT_FOUND")
    for user_id in (uuid4(), teacher.id, root.id):  # only school admins are managed here
        assert patch(client, f"/school-admins/{user_id}", {"first_name": "X"}).status_code == 404
        assert patch(client, f"/school-admins/{user_id}/status", {"status": "INACTIVE"}).status_code == 404
        assert client.post(f"{API}/school-admins/{user_id}/reset-password").status_code == 404


# ---------- school admins ----------


def test_create_an_admin_who_then_signs_in(app, client, db, root, school):
    answer = post(client, f"/schools/{school.id}/admins", NEW_ADMIN | {"other_names": "Adwoa"})
    assert answer.status_code == 201
    admin, account = answer.json()["data"]["admin"], answer.json()["data"]["account"]
    assert admin == {
        "id": admin["id"],
        "school_id": str(school.id),
        "first_name": "Efua",
        "other_names": "Adwoa",
        "last_name": "Nyarko",
        "display_name": "Efua Adwoa Nyarko",
        "email": "efua@example.com",
        "administrative_scope": "BOTH",
        "status": "ACTIVE",
        "must_change_password": True,
        "last_login_at": None,
        "created_at": admin["created_at"],
    }
    assert get(client, f"/schools/{school.id}/admins").json() == {"success": True, "data": [admin]}

    member = new_client(app)
    sign_in(member, account["username"], account["temporary_password"])
    me = member.get(ME).json()["data"]
    assert (me["must_change_password"], me["school"]["code"]) == (True, "SAMPLE1")

    entry = log(db)[-2]
    assert (entry.action, entry.school_id, str(entry.entity_id)) == ("school_admin.create", school.id, admin["id"])
    kept = db.scalar(select(IdempotencyKey))
    assert account["temporary_password"] not in str(kept.response_body) + str([vars(e) for e in log(db)])


def test_a_repeated_create_gives_a_new_password_until_the_account_is_used(app, client, db, root, school):
    def send():
        return post(client, f"/schools/{school.id}/admins", NEW_ADMIN, key="k")

    first, second = send(), send()
    assert (first.status_code, second.status_code) == (201, 201)
    old, new = (a.json()["data"]["account"]["temporary_password"] for a in (first, second))
    assert old != new
    assert first.json()["data"]["admin"] == second.json()["data"]["admin"]
    assert last(db) == ("school_admin.reset_password", "SUCCESS", None)
    member = new_client(app)
    login = {"login": "efua@example.com", "password": old}
    assert member.post(f"{API}/auth/login", json=login).status_code == 401
    sign_in(member, "efua@example.com", new)
    db.scalar(select(User).where(User.email == "efua@example.com")).must_change_password = False
    db.commit()
    assert code(send()) == (409, "CONFLICT")
    assert member.get(ME).status_code == 200  # and their session goes on


def test_wrong_admin_details(client, db, root, school, admin):
    path = f"/schools/{school.id}/admins"
    assert field(post(client, path, NEW_ADMIN | {"email": "AMA@example.com"})) == (409, "email", "DUPLICATE")
    assert log(db)[-1].school_id == school.id
    assert field(post(client, path, NEW_ADMIN | {"first_name": ""})) == (422, "first_name", "REQUIRED")
    assert field(patch(client, f"/school-admins/{admin.id}", {"email": None})) == (422, "email", "INVALID")
    assert field(patch(client, f"/school-admins/{admin.id}", {"email": root.email})) == (409, "email", "DUPLICATE")


@pytest.mark.parametrize(("kind", "allowed"), [("JHS", {"JHS"}), ("SHS", {"SHS"}), ("JHS_SHS", {"JHS", "SHS", "BOTH"})])
def test_scope_must_fit_the_school(client, db, root, kind, allowed):
    school = School(name="S", code="SCH1", school_type=SchoolType(kind))
    db.add(school)
    db.commit()
    for scope in ("JHS", "SHS", "BOTH"):
        body = NEW_ADMIN | {"administrative_scope": scope, "email": f"{scope}@example.com"}
        answer = post(client, f"/schools/{school.id}/admins", body)
        if scope in allowed:
            assert answer.status_code == 201
        else:
            assert field(answer) == (422, "administrative_scope", "INVALID")
    someone = db.scalar(select(User).where(User.school_id == school.id))
    wrong = next(iter({"JHS", "SHS", "BOTH"} - allowed), None)
    if wrong:
        answer = patch(client, f"/school-admins/{someone.id}", {"administrative_scope": wrong})
        assert field(answer) == (422, "administrative_scope", "INVALID")


def test_changing_an_admin(app, client, db, root, admin):
    member = new_client(app)
    sign_in(member)
    path = f"/school-admins/{admin.id}"
    body = {"last_name": "Owusu", "email": "new@example.com", "administrative_scope": "BOTH"}
    data = patch(client, path, body).json()["data"]
    assert (data["display_name"], data["email"]) == ("Ama Owusu", "new@example.com")
    assert member.get(ME).status_code == 200  # the scope is the same, so the session goes on
    assert patch(client, path, {"administrative_scope": "JHS"}).status_code == 200
    assert member.get(ME).status_code == 401
    sign_in(member, "new@example.com")
    assert member.get(ME).json()["data"]["administrative_scope"] == "JHS"


@pytest.mark.parametrize("status", ["INACTIVE", "SUSPENDED"])
def test_closing_an_account(app, client, db, root, admin, status):
    member = new_client(app)
    sign_in(member)
    path = f"/school-admins/{admin.id}"
    assert patch(client, f"{path}/status", {"status": status}).json()["data"]["status"] == status
    assert member.get(ME).status_code == 401
    assert code(client.post(f"{API}{path}/reset-password")) == (409, "CONFLICT")
    assert last(db) == ("school_admin.reset_password", "REFUSED", "CONFLICT")
    assert patch(client, f"{path}/status", {"status": "ACTIVE"}).status_code == 200
    sign_in(member)


def test_reset_password(app, client, db, root, admin):
    member = new_client(app)
    sign_in(member)
    answer = client.post(f"{API}/school-admins/{admin.id}/reset-password", json={})  # needs no Idempotency-Key
    account = answer.json()["data"]["account"]
    assert answer.json()["data"].keys() == {"account"}
    assert member.get(ME).status_code == 401
    sign_in(member, account["username"], account["temporary_password"])
    assert member.get(ME).json()["data"]["must_change_password"] is True


def test_requests_at_the_same_moment(client, db, root, school):
    """The school's divisions and the admin's scope must still fit each other afterwards."""
    paths = f"/schools/{school.id}", f"/schools/{school.id}/admins"
    with ThreadPoolExecutor(8) as pool:
        admins = [pool.submit(post, client, paths[1], NEW_ADMIN) for _ in range(5)]
        change = pool.submit(patch, client, paths[0], {"school_type": "JHS"})
        codes = sorted(a.result().status_code for a in admins)
        changed = change.result().status_code
    db.expire_all()
    if changed == 200:
        assert set(codes) == {422}
    else:
        assert (changed, codes) == (409, [201, 409, 409, 409, 409])


# ---------- dashboard ----------


def test_dashboard(client, db, root, school, admin):
    other = School(name="A closed school", code="OLD01", school_type="JHS", status="SUSPENDED")
    empty = School(name="Empty school", code="NEW01", school_type="JHS_SHS")
    db.add_all([other, empty])
    db.commit()
    add_user(db, Role.STUDENT, other, username="old.1")
    add_user(db, Role.STUDENT, school, username="a.1")
    add_user(db, Role.TEACHER, school, "t@example.com")
    data = get(client, "/dashboard/super-admin").json()["data"]
    attention = data.pop("attention")
    assert data == {
        "schools": {"total": 3, "active": 2, "suspended": 1},
        "students": 1,
        "teachers": 1,
        "school_admins": 1,
    }
    assert [(a["school"]["name"], a["reasons"]) for a in attention] == [
        ("Empty school", ["NO_ACTIVE_ADMIN", "NO_ACTIVE_YEAR"]),
        ("Sample School", ["NO_ACTIVE_YEAR"]),
    ]
    patch(client, f"/school-admins/{admin.id}", {"administrative_scope": "JHS"})
    attention = get(client, "/dashboard/super-admin").json()["data"]["attention"]
    assert attention[1]["reasons"] == ["NO_ACTIVE_YEAR", "NO_COMBINED_ADMIN"]


# ---------- audit log ----------


def test_audit_log_entry(client, db, root, school):
    refused = post(client, f"/schools/{school.id}/admins", NEW_ADMIN | {"email": root.email})
    answer = get(client, "/audit-logs").json()
    assert answer["pagination"]["total"] == 2
    entry = answer["data"][0]
    assert entry == {
        "id": entry["id"],
        "created_at": entry["created_at"],
        "school": {"id": str(school.id), "name": "Sample School"},
        "actor": {"id": str(root.id), "display_name": "Ama Mensah", "role": "SUPER_ADMIN"},
        "action": "school_admin.create",
        "entity_type": "school_admin",
        "entity_id": None,
        "outcome": "REFUSED",
        "error_code": "CONFLICT",
        "fields": ["first_name", "last_name", "email", "administrative_scope"],
        "request_id": refused.headers["x-request-id"],
        "ip_address": "203.0.113.7",
    }
    assert answer["data"][1]["school"] is None  # the Super Admin's own sign-in


def test_audit_log_filters(client, db, root, school, admin):
    def add(day, **more):
        values = {"action": "thing.create", "entity_type": "thing", "outcome": "SUCCESS", "details": {}} | more
        db.add(AuditLog(created_at=datetime.fromisoformat(day).replace(tzinfo=UTC), **values))
        db.commit()

    def days(**query):
        answer = get(client, "/audit-logs", **query)
        assert answer.status_code == 200, answer.text
        return [e["created_at"][:10] for e in answer.json()["data"]]

    reference = uuid4()
    add("2026-01-01T00:00:00", school_id=school.id)
    add("2026-01-02T23:59:59.999999", actor_user_id=admin.id, outcome="FAILED")
    add("2026-01-03T00:00:00", request_id=reference, action="thing.update")
    window = {"to": "2026-06-01"}  # leaves out the sign-in of this test
    assert days(**window) == ["2026-01-03", "2026-01-02", "2026-01-01"]
    assert days(**{"from": "2026-01-01", "to": "2026-01-02"}) == ["2026-01-02", "2026-01-01"]
    assert days(**{"from": "2026-01-03", "to": "2026-01-03"}) == ["2026-01-03"]
    assert days(school_id=school.id) == ["2026-01-01"]
    assert days(actor_user_id=admin.id, outcome="FAILED") == ["2026-01-02"]
    assert days(action="thing.update") == days(request_id=f" {reference} ") == ["2026-01-03"]
    assert days(request_id="half a refer") == []
    assert days(**window, page=2, page_size=2) == ["2026-01-01"]
    assert days(to="9999-12-31")
    for wrong in ({"from": "yesterday"}, {"school_id": "x"}, {"outcome": "X"}):
        assert get(client, "/audit-logs", **wrong).status_code == 422


def test_audit_log_does_not_name_students(app, client, db, root, school):
    add_user(db, Role.STUDENT, school, username="sample1.1", first_name="Kwame", last_name="Owusu")
    sign_in(new_client(app), "sample1.1")
    answer = get(client, "/audit-logs")
    assert answer.json()["data"][0]["actor"]["display_name"] == "A student"
    assert "Kwame" not in answer.text and "Owusu" not in answer.text


def test_ending_a_school_session_keeps_others(app, client, db, root, school, admin):
    sign_in(new_client(app))
    patch(client, f"/schools/{school.id}/status", {"status": "SUSPENDED"})
    db.rollback()
    ended = {s.user_id: s.revoked_at is not None for s in db.scalars(select(RefreshSession))}
    assert ended == {admin.id: True, root.id: False}
