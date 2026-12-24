"""Short ways to call the API and read its answers."""

from uuid import uuid4

from app.models import Role, School, SchoolType, Scope
from tests.conftest import add_user, new_client, sign_in
from tests.test_auth import ME, code, log

__all__ = ["ME", "Api", "add_admin", "code", "field", "log", "new_school"]


class Api:
    """Someone signed in. Answers must succeed, unless `raw` is used."""

    def __init__(self, app, login: str):
        self.client = new_client(app)
        sign_in(self.client, login)

    def raw(self, method, path, body=None, key=None, **query):
        headers = {"Idempotency-Key": key or str(uuid4())} if method == "POST" else {}
        return self.client.request(method, f"/api/v1{path}", json=body, params=query, headers=headers)

    def ok(self, method, path, body=None, **query):
        answer = self.raw(method, path, body, **query)
        assert answer.is_success, answer.text
        return answer.json()["data"] if answer.content else None

    def get(self, path, **query):
        return self.ok("GET", path, **query)

    def post(self, path, body=None):
        return self.ok("POST", path, body or {})

    def patch(self, path, body):
        return self.ok("PATCH", path, body)


def field(answer):
    problem = answer.json()["error"]["details"][0]
    return answer.status_code, problem["field"], problem["code"]


def new_school(db, kind="JHS_SHS", school_code="OTHER1") -> School:
    school = School(name=f"School {school_code}", code=school_code, school_type=SchoolType(kind))
    db.add(school)
    db.commit()
    return school


def add_admin(db, school, email, scope="BOTH"):
    return add_user(db, Role.SCHOOL_ADMIN, school, email, administrative_scope=Scope(scope))
