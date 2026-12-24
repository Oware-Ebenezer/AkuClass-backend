import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import select, text

from app.models import AuditLog, RefreshSession, Role, School, SchoolStatus, SignInAttempt, UserStatus
from app.repositories import users
from app.services.auth import FAILURES_PER_ADDRESS, issue_temporary_password
from tests.conftest import KEY, PASSWORD, add_user, new_client, sign_in

LOGIN, REFRESH, LOGOUT, ME, CHANGE = (
    f"/api/v1/auth/{p}" for p in ("login", "refresh", "logout", "me", "change-password")
)
COOKIE = "akuclass_refresh"


def code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def log(db):
    db.rollback()
    return list(db.scalars(select(AuditLog).order_by(AuditLog.created_at)))


def age(db, model, **shift):
    """Makes rows older, instead of waiting."""
    columns = [c.name for c in model.__table__.columns if c.name.endswith("_at")]
    minutes = timedelta(**shift).total_seconds()
    sets = ", ".join(f"{c} = {c} - interval '{minutes} seconds'" for c in columns)
    db.execute(text(f"UPDATE {model.__tablename__} SET {sets}"))
    db.commit()


# ---------- signing in ----------


def test_sign_in_returns_a_token_and_sets_the_cookie(client, db, admin):
    answer = sign_in(client, "  AMA@Example.com ")
    data = answer.json()["data"]
    assert data.keys() == {"access_token", "token_type", "expires_in"}
    assert (data["token_type"], data["expires_in"]) == ("bearer", 900)
    cookie = answer.headers["set-cookie"]
    assert all(part in cookie for part in ("HttpOnly", "Secure", "SameSite=strict", "Path=/api/v1/auth", "Max-Age=28"))
    assert answer.headers["cache-control"] == "no-store"
    token = client.cookies[COOKIE]
    assert token not in answer.text
    assert db.scalar(select(RefreshSession)).token_hash != token
    db.refresh(admin)
    assert datetime.now(UTC) - admin.last_login_at < timedelta(seconds=10)


def test_me_describes_the_admin_and_the_school(client, admin, school):
    sign_in(client)
    assert client.get(ME).json()["data"] == {
        "id": str(admin.id),
        "display_name": "Ama Mensah",
        "role": "SCHOOL_ADMIN",
        "status": "ACTIVE",
        "must_change_password": False,
        "administrative_scope": "BOTH",
        "school": {
            "id": str(school.id),
            "name": "Sample School",
            "code": "SAMPLE1",
            "school_type": "JHS_SHS",
            "logo_url": None,
        },
        "academic_context": {"academic_year": None, "terms": []},
    }


def test_super_admin_and_student_can_sign_in(client, db, school):
    add_user(db, Role.SUPER_ADMIN, email="root@example.com")
    add_user(db, Role.STUDENT, school, username="sample1.akc-1")
    sign_in(client, "root@example.com")
    me = client.get(ME).json()["data"]
    assert (me["school"], me["academic_context"], me["administrative_scope"]) == (None, None, None)
    sign_in(client, "SAMPLE1.AKC-1")
    assert client.get(ME).json()["data"]["role"] == "STUDENT"


def test_wrong_password_and_unknown_login_look_the_same(client, db, admin):
    wrong = client.post(LOGIN, json={"login": "ama@example.com", "password": "nope"})
    unknown = client.post(LOGIN, json={"login": "nobody@example.com", "password": "nope"})
    assert code(wrong) == (401, "INVALID_CREDENTIALS")
    assert wrong.json() == unknown.json()
    entries = log(db)  # only the attempt on a real account is recorded
    assert [(e.action, e.outcome, e.error_code, e.entity_id, e.actor_user_id) for e in entries] == [
        ("auth.login", "REFUSED", "INVALID_CREDENTIALS", admin.id, None)
    ]


def test_success_is_recorded_without_values(client, db, admin):
    answer = sign_in(client)
    (entry,) = log(db)
    assert (entry.outcome, entry.actor_user_id, entry.school_id) == ("SUCCESS", admin.id, admin.school_id)
    assert (entry.details, entry.ip_address) == ({"fields": ["login", "password"]}, "203.0.113.7")
    assert str(entry.request_id) == answer.headers["x-request-id"]


@pytest.mark.parametrize("which", ["user", "school"])
def test_inactive_account_is_told_only_with_the_right_password(client, db, admin, school, which):
    if which == "user":
        admin.status = UserStatus.SUSPENDED
    else:
        db.get(School, school.id).status = SchoolStatus.SUSPENDED
    db.commit()
    assert code(client.post(LOGIN, json={"login": admin.email, "password": PASSWORD})) == (403, "ACCOUNT_INACTIVE")
    assert code(client.post(LOGIN, json={"login": admin.email, "password": "no"})) == (401, "INVALID_CREDENTIALS")


@pytest.mark.parametrize(
    "body", [{"login": "a\x00b", "password": "x"}, {"login": "ama@example.com"}, {"login": "", "password": "x"}, []]
)
def test_malformed_sign_in_is_a_form_error(client, db, body):
    assert code(client.post(LOGIN, json=body)) == (422, "VALIDATION_ERROR")
    assert log(db) == []


# ---------- too many attempts ----------


@pytest.mark.parametrize("login", ["ama@example.com", "nobody@example.com"])
def test_five_failures_block_the_login_name_for_a_while(client, db, admin, login):
    for _ in range(5):
        assert client.post(LOGIN, json={"login": login, "password": "nope"}).status_code == 401
    blocked = client.post(LOGIN, json={"login": login.upper(), "password": PASSWORD})
    assert code(blocked) == (429, "TOO_MANY_ATTEMPTS")
    assert 880 <= int(blocked.headers["retry-after"]) <= 900
    age(db, SignInAttempt, minutes=15)
    expected = 200 if login.startswith("ama") else 401
    assert client.post(LOGIN, json={"login": login, "password": PASSWORD}).status_code == expected


def test_a_correct_password_starts_the_count_again(client, db, admin):
    for _ in range(2):
        for _ in range(4):
            client.post(LOGIN, json={"login": admin.email, "password": "nope"})
        sign_in(client)


def test_many_guesses_at_once_do_not_get_around_the_limit(app, db, admin):
    def guess(_):
        return new_client(app).post(LOGIN, json={"login": admin.email, "password": "nope"}).status_code

    with ThreadPoolExecutor(12) as pool:
        answers = list(pool.map(guess, range(12)))
    assert sorted(answers) == [401] * 5 + [429] * 7


def test_one_address_cannot_try_many_accounts(app, db, admin):
    db.add_all(SignInAttempt(login_hash=str(i), ip_address="203.0.113.7") for i in range(FAILURES_PER_ADDRESS))
    db.commit()
    body = {"login": admin.email, "password": PASSWORD}
    assert code(new_client(app).post(LOGIN, json=body)) == (429, "TOO_MANY_ATTEMPTS")
    assert new_client(app, "198.51.100.1").post(LOGIN, json=body).status_code == 200


def test_attempts_do_not_store_what_was_typed(client, db):
    client.post(LOGIN, json={"login": "my-secret-password", "password": "x"})
    assert "my-secret-password" not in str(db.execute(text("SELECT * FROM sign_in_attempts")).all())


# ---------- access token ----------


def test_missing_forged_and_expired_tokens(client, admin):
    assert code(client.get(ME)) == (401, "UNAUTHENTICATED")
    token = sign_in(client).json()["data"]["access_token"]
    claims = jwt.decode(token, KEY, algorithms=["HS256"])
    past = datetime.now(UTC) - timedelta(seconds=1)
    attempts = {
        "garbage": "UNAUTHENTICATED",
        jwt.encode(claims, "another-key-another-key-another-key-1", algorithm="HS256"): "UNAUTHENTICATED",
        jwt.encode(claims, None, algorithm="none"): "UNAUTHENTICATED",
        jwt.encode(claims | {"sub": "1"}, KEY, algorithm="HS256"): "UNAUTHENTICATED",
        jwt.encode({k: claims[k] for k in ("sub", "sid")}, KEY, algorithm="HS256"): "UNAUTHENTICATED",
        jwt.encode(claims | {"exp": past}, KEY, algorithm="HS256"): "TOKEN_EXPIRED",
    }
    for forged, expected in attempts.items():
        assert code(client.get(ME, headers={"Authorization": f"Bearer {forged}"})) == (401, expected)


@pytest.mark.parametrize("which", ["user", "school"])
def test_a_token_stops_working_when_the_account_is_stopped(client, db, admin, school, which):
    sign_in(client)
    if which == "user":
        admin.status = UserStatus.INACTIVE
    else:
        db.get(School, school.id).status = SchoolStatus.SUSPENDED
    db.commit()
    assert code(client.get(ME)) == (401, "UNAUTHENTICATED")
    assert code(client.post(REFRESH)) == (401, "SESSION_EXPIRED")


# ---------- refresh and sign-out ----------


def test_refresh_replaces_the_token(client, admin):
    sign_in(client)
    first = client.cookies[COOKIE]
    answer = client.post(REFRESH)
    assert answer.status_code == 200
    assert client.cookies[COOKIE] != first
    client.headers["Authorization"] = f"Bearer {answer.json()['data']['access_token']}"
    assert client.get(ME).status_code == 200


def test_two_tabs_may_refresh_at_the_same_moment(client, admin):
    sign_in(client)
    token = client.cookies[COOKIE]
    for _ in range(2):
        client.cookies.clear()
        assert client.post(REFRESH, headers={"Cookie": f"{COOKIE}={token}"}).status_code == 200


def test_a_stolen_token_ends_the_whole_session(client, db, admin):
    sign_in(client)
    stolen = client.cookies[COOKIE]
    client.post(REFRESH)
    age(db, RefreshSession, seconds=31)
    current = client.cookies[COOKIE]
    client.cookies.clear()
    assert code(client.post(REFRESH, headers={"Cookie": f"{COOKIE}={stolen}"})) == (401, "SESSION_EXPIRED")
    assert code(client.post(REFRESH, headers={"Cookie": f"{COOKIE}={current}"})) == (401, "SESSION_EXPIRED")
    assert code(client.get(ME)) == (401, "UNAUTHENTICATED")


def test_session_ends_after_8_idle_hours_and_24_hours_in_all(client, db, admin):
    sign_in(client)
    age(db, RefreshSession, hours=7, minutes=59)
    assert client.post(REFRESH).status_code == 200
    age(db, RefreshSession, hours=8)
    assert code(client.post(REFRESH)) == (401, "SESSION_EXPIRED")

    sign_in(client)
    for _ in range(3):
        age(db, RefreshSession, hours=7)
        answer = client.post(REFRESH)
        assert answer.status_code == 200
    assert "Max-Age=10" in answer.headers["set-cookie"]  # 3 hours are left, not 8
    age(db, RefreshSession, hours=3)
    assert code(client.post(REFRESH)) == (401, "SESSION_EXPIRED")


def test_sign_out_ends_the_session_and_can_be_repeated(client, admin):
    sign_in(client)
    token = client.cookies[COOKIE]
    answer = client.post(LOGOUT)
    assert (answer.status_code, answer.content) == (204, b"")
    assert COOKIE not in client.cookies
    assert code(client.get(ME)) == (401, "UNAUTHENTICATED")
    assert client.post(LOGOUT).status_code == 204
    assert client.post(LOGOUT, headers={"Cookie": f"{COOKIE}={token}"}).status_code == 204
    assert code(client.post(REFRESH, headers={"Cookie": f"{COOKIE}={token}"})) == (401, "SESSION_EXPIRED")


@pytest.mark.parametrize("path", [REFRESH, LOGOUT])
@pytest.mark.parametrize("origin", ["https://elsewhere.example", "null", None])
def test_other_websites_cannot_use_the_cookie(client, admin, path, origin):
    sign_in(client)
    del client.headers["Origin"]
    headers = {"Origin": origin} if origin else {}
    assert code(client.post(path, headers=headers)) == (403, "FORBIDDEN")
    assert client.get(ME).status_code == 200


# ---------- passwords ----------


def test_change_password_ends_the_other_sessions_only(app, client, db, admin):
    other = new_client(app)
    sign_in(client)
    sign_in(other)
    body = {"current_password": PASSWORD, "new_password": "a-new-password"}
    assert client.post(CHANGE, json=body).status_code == 204
    assert client.get(ME).status_code == 200
    assert client.post(REFRESH).status_code == 200
    assert code(other.get(ME)) == (401, "UNAUTHENTICATED")
    assert code(other.post(REFRESH)) == (401, "SESSION_EXPIRED")
    assert client.post(LOGIN, json={"login": admin.email, "password": PASSWORD}).status_code == 401
    sign_in(client, password="a-new-password")
    assert ("auth.change_password", "SUCCESS") in [(e.action, e.outcome) for e in log(db)]


@pytest.mark.parametrize(
    ("current", "new", "field"),
    [
        ("wrong", "a-new-password", "current_password"),
        (PASSWORD, "short", "new_password"),
        (PASSWORD, PASSWORD, "new_password"),
    ],
)
def test_change_password_marks_the_field(client, admin, current, new, field):
    sign_in(client)
    answer = client.post(CHANGE, json={"current_password": current, "new_password": new})
    assert code(answer) == (422, "VALIDATION_ERROR")
    assert [d["field"] for d in answer.json()["error"]["details"]] == [field]
    sign_in(client)


def test_temporary_password_must_be_changed_first(app, client, db, admin):
    sign_in(client)
    password = issue_temporary_password(db, admin)
    db.commit()
    assert len(password) == 10
    assert not set(password) & set("0O1lI")
    assert code(client.get(ME)) == (401, "UNAUTHENTICATED")  # the reset ended the session
    sign_in(client, password=password)
    assert client.get(ME).json()["data"]["must_change_password"] is True
    assert client.post(CHANGE, json={"current_password": password, "new_password": "my-own-one"}).status_code == 204
    assert client.get(ME).json()["data"]["must_change_password"] is False


def test_refresh_waits_for_a_password_reset_and_then_fails(client, db, admin):
    sign_in(client)
    users.lock(db, admin.id)
    issue_temporary_password(db, admin)  # not committed yet
    answers = []
    thread = threading.Thread(target=lambda: answers.append(client.post(REFRESH)))
    thread.start()
    thread.join(0.5)
    assert not answers  # waiting
    db.commit()
    thread.join(5)
    assert code(answers[0]) == (401, "SESSION_EXPIRED")
    live = select(RefreshSession).where(RefreshSession.revoked_at.is_(None))
    assert db.scalars(live).all() == []
