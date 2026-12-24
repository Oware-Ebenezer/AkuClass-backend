"""What every module relies on: permissions, the audit log, repeated requests, and the server commands."""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy import func, select

from app import cleanup, super_admin
from app.core import permissions as p
from app.core.audit import CurrentTrail, audited
from app.core.database import Db
from app.core.errors import ApiError
from app.core.idempotency import SaveOnce
from app.models import AuditLog, IdempotencyKey, Role, School, SchoolType, Scope, User
from app.schemas.common import Text
from tests.conftest import add_user, new_client, sign_in
from tests.test_auth import age, code, log


class Note(BaseModel):
    name: Text


class Saved(BaseModel):
    id: str


@pytest.fixture(autouse=True)
def sample_routes(app, db):
    app.state.go_on = Event()
    app.state.started = Event()

    @app.post("/things", dependencies=[audited("thing.create")])
    def create(body: Note, user: p.SchoolAdmin, session: Db, once: SaveOnce, trail: CurrentTrail):
        def change():
            if body.name == "slow":
                app.state.started.set()
                app.state.go_on.wait(5)
            school = School(
                name=body.name, code=f"T{session.scalar(select(func.count(School.id)))}00", school_type="JHS"
            )
            session.add(school)
            session.flush()
            if body.name == "refuse":
                raise ApiError(409, "CONFLICT", "No.")
            if body.name == "break":
                raise RuntimeError("broken")
            trail.success(session)
            return Saved(id=str(school.id))

        return once.run(change)

    @app.get("/hidden/{kind}", dependencies=[audited("thing.export")])
    def hidden(kind: str, user: p.SchoolStaff):
        raise p.not_found("Not here.", outside_scope=kind == "outside")

    @app.get("/platform")
    def platform(user: p.SuperAdmin):
        return {}


def send(client, name="one", key="k1"):
    return client.post("/things", json={"name": name}, headers={"Idempotency-Key": key} if key else {})


def made(db):
    db.rollback()
    return db.scalar(select(func.count(School.id)).where(School.code.like("T%")))


# ---------- repeated requests ----------


def test_the_same_request_twice_is_saved_once(client, db, admin):
    sign_in(client)
    first, second = send(client), send(client)
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json() == second.json()
    assert made(db) == 1
    assert [e.action for e in log(db)].count("thing.create") == 1  # a repeat is not recorded again


def test_a_key_is_required_and_belongs_to_one_request_and_one_user(app, client, db, admin, school):
    sign_in(client)
    assert send(client, key=None).status_code == 400
    send(client)
    assert code(send(client, name="two")) == (422, "IDEMPOTENCY_KEY_REUSED")
    add_user(db, Role.SCHOOL_ADMIN, school, "yaw@example.com", administrative_scope=Scope.JHS)
    other = new_client(app)
    sign_in(other, "yaw@example.com")
    assert send(other).status_code == 201
    assert made(db) == 2


def test_a_refused_request_keeps_nothing(client, db, admin):
    sign_in(client)
    assert send(client, name="refuse").status_code == 409
    assert send(client, name="break").status_code == 500
    assert made(db) == 0
    assert db.scalar(select(func.count(IdempotencyKey.id))) == 0
    assert send(client).status_code == 201


def test_a_key_is_forgotten_after_a_day(client, db, admin):
    sign_in(client)
    first = send(client)
    age(db, IdempotencyKey, hours=24)
    second = send(client)
    assert second.status_code == 201
    assert first.json() != second.json()


def test_a_second_request_during_the_first_is_turned_away(app, client, db, admin):
    sign_in(client)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(send, client, "slow")
        assert app.state.started.wait(5)
        busy = send(client, "slow")
        app.state.go_on.set()
        assert code(busy) == (409, "REQUEST_IN_PROGRESS")
        assert first.result().status_code == 201
    assert send(client, "slow").json() == first.result().json()
    assert made(db) == 1


# ---------- audit log ----------


def test_refusals_and_failures_are_recorded(client, db, admin):
    sign_in(client)
    send(client, name="refuse")
    broken = send(client, name="break")
    client.post("/things", json={}, headers={"Idempotency-Key": "k"})  # a form mistake is not recorded
    client.get("/hidden/missing")
    client.get("/hidden/outside")
    entries = [e for e in log(db) if e.action != "auth.login"]
    assert [(e.action, e.outcome, e.error_code) for e in entries] == [
        ("thing.create", "REFUSED", "CONFLICT"),
        ("thing.create", "FAILED", "INTERNAL_ERROR"),
        ("thing.export", "REFUSED", "RESOURCE_NOT_FOUND"),
    ]
    assert all((e.actor_user_id, e.school_id) == (admin.id, admin.school_id) for e in entries)
    assert str(entries[1].request_id) == broken.headers["x-request-id"]
    assert client.get("/hidden/missing").json() == client.get("/hidden/outside").json()


def test_only_field_names_are_recorded(client, db, admin):
    sign_in(client)
    body = {"name": "refuse", "Kofi Mensah, 0241234567": 1}
    client.post("/things", json=body, headers={"Idempotency-Key": "k"})
    assert log(db)[-1].details == {"fields": ["name"]}


def test_every_route_that_changes_something_is_audited(app):
    def routes(router):
        for route in router.routes:
            if isinstance(route, APIRoute):
                yield route
            elif inner := getattr(route, "original_router", None):  # how FastAPI keeps an included router
                yield from routes(inner)

    def is_audited(dependant):
        return hasattr(dependant.call, "audit_action") or any(is_audited(d) for d in dependant.dependencies)

    changing = [r for r in routes(app) if r.methods - {"GET"}]
    documented = [m for path in app.openapi()["paths"].values() for m in path if m != "get"]
    assert len(changing) == len(documented) >= 5  # none was overlooked
    exempt = {"/auth/refresh", "/auth/logout"}
    assert [r.path for r in changing if r.path not in exempt and not is_audited(r.dependant)] == []


# ---------- roles and divisions ----------


def test_roles(client, db, admin, school):
    sign_in(client)
    assert code(client.get("/platform")) == (403, "FORBIDDEN")
    add_user(db, Role.STUDENT, school, username="sample1.1")
    sign_in(client, "sample1.1")
    assert code(send(client)) == (403, "FORBIDDEN")
    add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    sign_in(client, "root@example.com")
    assert client.get("/platform").status_code == 200
    assert code(send(client)) == (403, "FORBIDDEN")  # no access to what belongs to a school


def test_temporary_password_opens_nothing_else(client, db, admin):
    admin.must_change_password = True
    db.commit()
    sign_in(client)
    assert code(send(client)) == (403, "PASSWORD_CHANGE_REQUIRED")


@pytest.mark.parametrize(
    ("school_type", "scope", "divisions", "whole"),
    [
        (SchoolType.JHS, Scope.JHS, {"JHS"}, True),
        (SchoolType.SHS, Scope.SHS, {"SHS"}, True),
        (SchoolType.JHS_SHS, Scope.JHS, {"JHS"}, False),
        (SchoolType.JHS_SHS, Scope.SHS, {"SHS"}, False),
        (SchoolType.JHS_SHS, Scope.BOTH, {"JHS", "SHS"}, True),
        (SchoolType.JHS, Scope.SHS, set(), False),
    ],
)
def test_divisions_an_admin_manages(school_type, scope, divisions, whole):
    admin = User(role=Role.SCHOOL_ADMIN, administrative_scope=scope, school=School(school_type=school_type))
    assert p.managed_divisions(admin) == divisions
    for division in ("JHS", "SHS"):
        assert allowed(p.need_division, admin, division) == (division in divisions)
    assert allowed(p.need_whole_school, admin) == whole


def test_a_teacher_manages_no_division():
    teacher = User(role=Role.TEACHER, school=School(school_type=SchoolType.JHS))
    assert p.managed_divisions(teacher) == set()
    assert not allowed(p.need_whole_school, teacher)


def allowed(check, *args):
    try:
        check(*args)
    except ApiError as e:
        assert e.code == "OUT_OF_SCOPE"
        return False
    return True


# ---------- server commands ----------


def command(db, name, email="Root@Example.com", **more):
    return super_admin.run(db, Namespace(command=name, email=email, **more))


def test_super_admin_command(client, db, admin):
    names = {"first_name": "Yaa", "last_name": "Asante"}
    password = command(db, "create", **names).split("once: ")[1].split()[0]
    sign_in(client, "root@example.com", password)
    assert client.get("/api/v1/auth/me").json()["data"]["must_change_password"] is True
    with pytest.raises(SystemExit):
        command(db, "create", **names)
    with pytest.raises(SystemExit):
        command(db, "disable", admin.email)  # a school admin is not managed here

    command(db, "disable")
    assert client.get("/api/v1/auth/me").status_code == 401
    command(db, "enable")
    new = command(db, "reset-password").split("once: ")[1].split()[0]
    sign_in(client, "root@example.com", new)
    entries = log(db)
    assert password not in str([vars(e) for e in entries])
    assert [e.action for e in entries if e.action.startswith("super")] == [
        "super_admin.create", "super_admin.disable", "super_admin.enable", "super_admin.reset_password",
    ]  # fmt: skip


def test_cleanup_deletes_only_what_is_old(client, db, admin):
    sign_in(client)
    send(client)
    client.post("/api/v1/auth/login", json={"login": "x", "password": "x"})
    assert set(cleanup.clean(db).values()) == {0}
    for table in (IdempotencyKey, AuditLog):
        age(db, table, days=750)
    counts = cleanup.clean(db)
    assert (counts["idempotency_keys"], counts["audit_logs"]) == (1, 2)
    assert counts["refresh_sessions"] == counts["sign_in_attempts"] == 0
